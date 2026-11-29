#!/usr/bin/env python3
"""Build Breez's Florida search index from Overture Places and Florida DEP."""

import argparse
import gzip
import json
import shutil
import sqlite3
import sys
from contextlib import closing
from itertools import groupby
from math import cos, radians
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from urllib.parse import urlencode
from urllib.request import urlopen

import duckdb

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.place_text import place_words
RELEASE = "2026-11-18.0"
COLLECTION = f"https://stac.overturemaps.org/{RELEASE}/places/place/collection.json"
BEACHES = "https://ca.dep.state.fl.us/arcgis/rest/services/External_Services/ORP_APP/MapServer/1/query"
WEST, SOUTH, EAST, NORTH = -87.7, 24.3, -79.8, 31.1
TARGET = ROOT / "app/data/florida-places.sqlite.gz"
CENSUS = "https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/Places_CouSub_ConCity_SubMCD/MapServer"

# Venue addresses: Universal Orlando park information and Broward County Parks.
# Pin locations: OpenStreetMap contributors, via Photon (ODbL).
LANDMARKS = (
    ("Universal Studios Florida", "6000 Universal Boulevard, Orlando, Florida 32819",
     28.4772482, -81.4697068, "amusement_park", "Orlando", "Universal Studios"),
    ("Universal Islands of Adventure", "6000 Universal Boulevard, Orlando, Florida 32819",
     28.471879, -81.4712106, "amusement_park", "Orlando", "Islands of Adventure"),
)



def read_json(url):
    with urlopen(url, timeout=30) as response:
        return json.load(response)


def overture_urls():
    urls = []
    for link in read_json(COLLECTION)["links"]:
        if link["rel"] != "item":
            continue
        item = read_json(link["href"])
        west, south, east, north = item["bbox"]
        if west <= EAST and east >= WEST and south <= NORTH and north >= SOUTH:
            urls.append(item["assets"]["azure"]["href"])
    if not urls:
        raise ValueError("The Overture catalog returned no Florida Places files.")
    return urls


OVERTURE_QUERY = """
    SELECT names.primary AS name, coalesce(addresses[1].freeform, '') AS street,
      coalesce(addresses[1].locality, '') AS city, coalesce(addresses[1].postcode, '') AS postal,
      round(bbox.ymin,6) AS lat, round(bbox.xmin,6) AS lon,
      array_to_string(list_distinct(list_concat(taxonomy.hierarchy,taxonomy.alternates,[basic_category])), ' ') AS tags,
      coalesce(brand.names.primary, '') AS brand,
      coalesce(array_to_string(map_values(names.common), '|'), '') AS alternate_names,
      confidence
    FROM read_parquet(?)
    WHERE bbox.xmin BETWEEN ? AND ? AND bbox.ymin BETWEEN ? AND ?
      AND nullif(names.primary,'') IS NOT NULL AND confidence >= 0.70
      AND coalesce(operating_status,'open') <> 'permanently_closed'
      AND (addresses[1].region IS NULL OR addresses[1].region IN ('US-FL','FL'))
"""


def overture_rows(connection, csv_path):
    boundary = (ROOT / "app/static/florida-boundary.json").read_text(encoding="utf-8")
    if csv_path:
        source = "SELECT * FROM read_csv(?, types={'postal': 'VARCHAR'})"
        params = [str(csv_path)]
    else:
        connection.execute("INSTALL httpfs; LOAD httpfs")
        source = OVERTURE_QUERY
        params = [overture_urls(), WEST, EAST, SOUTH, NORTH]
    return connection.execute(f"""
        SELECT left(name, 240), left(concat_ws(', ', nullif(street, ''), nullif(city, ''),
               concat_ws(' ', 'Florida', nullif(postal, ''))), 300), lat, lon, coalesce(tags, ''),
               coalesce(city,''), coalesce(brand,''), coalesce(alternate_names,''), confidence,
               coalesce(nullif(street,''), '') <> ''
        FROM ({source}) AS candidates
        WHERE ST_Covers(ST_GeomFromGeoJSON(?), ST_Point(lon, lat))
          AND (confidence >= 0.85 OR regexp_matches(coalesce(tags, ''),
               '(^| )(arcade|amusement_arcade|bowling_alley|miniature_golf_course|bubble_tea_shop|beach)( |$)'))
        """, [*params, boundary])


def beach_rows(beaches_path):
    params = urlencode({
        "where": "ACCESS_STATUS IN ('Full Access','Full Access With Parking')",
        "outFields": "ACCESS_NAME,BEACH_OR_CITY_NAME,LOCATION_ADDRESS,ACCESS_STATUS",
        "outSR": 4326,
        "f": "geojson",
    })
    payload = json.loads(beaches_path.read_text(encoding="utf-8")) if beaches_path else read_json(BEACHES + "?" + params)
    if payload.get("exceededTransferLimit") or not payload.get("features"):
        raise ValueError("Florida DEP returned an incomplete set of beach access sites.")
    for feature in payload["features"]:
        props = feature["properties"]
        geometry = feature.get("geometry")
        if not geometry or geometry["type"] != "Point":
            continue
        lon, lat = geometry["coordinates"][:2]
        name = (props.get("ACCESS_NAME") or props.get("BEACH_OR_CITY_NAME") or "Public beach").strip()
        if "beach" not in name.casefold():
            name += " Beach Access"
        address = ", ".join(filter(None, (props.get("LOCATION_ADDRESS"), props.get("BEACH_OR_CITY_NAME"), "Florida")))
        yield (name[:240], address[:300], lat, lon, "public_beach_access",
               props.get("BEACH_OR_CITY_NAME") or "", "", "", 1.0, bool(props.get("LOCATION_ADDRESS")))


def cities(cities_path):
    if cities_path:
        payloads = [json.loads(cities_path.read_text(encoding="utf-8"))]
    else:
        params = urlencode({"where": "STATE='12'", "outFields": "BASENAME,INTPTLAT,INTPTLON",
                            "outSR": 4326, "f": "geojson", "maxAllowableOffset": 0.0003})
        payloads = [read_json(f"{CENSUS}/{layer}/query?{params}") for layer in (4, 5)]
    for payload in payloads:
        if not payload.get("features") or payload.get("exceededTransferLimit"):
            raise ValueError("Census returned incomplete Florida place boundaries.")
        for feature in payload["features"]:
            props = feature["properties"]
            name = props["BASENAME"]
            yield (place_words(name), name, float(props["INTPTLAT"]), float(props["INTPTLON"]),
                   json.dumps(feature["geometry"], separators=(",", ":")))


def prepare(raw, trusted=False):
    name, address, lat, lon, tags, city, brand, alternates, confidence, street = raw
    normalized = place_words(name)
    if not normalized:
        return None
    # Suppress mislabeled copies of these parks outside the operator's verified campus.
    park_names = ("universal studios", "islands of adventure")
    if not trusted and (set(tags.split()) & {"amusement_park", "amusement_attraction"}
                        and any(park in normalized for park in park_names)
                        and not (28.45 <= lat <= 28.50 and -81.50 <= lon <= -81.44)):
        return None
    aliases = sorted({place_words(alias) for alias in [brand, *alternates.split("|")]} - {"", normalized})
    return (name, normalized, address, lat, lon, tags, place_words(city), "|".join(aliases),
            confidence, int(street), int(trusted))


def deduplicate(rows):
    for _, group in groupby(rows, key=lambda row: row[1]):
        cells = {}
        for row in group:
            name, key, address, lat, lon, tags, city, aliases, confidence, street, trusted = row
            y, x = int(lat * 800), int(lon * 800)
            scale = cos(radians(lat))
            nearby = next((candidate for dy in (-1, 0, 1) for dx in (-1, 0, 1)
                           for candidate in cells.get((y + dy, x + dx), ())
                           if ((lat - candidate[3]) ** 2 + ((lon - candidate[4]) * scale) ** 2)
                           <= (0.1 / 111.2) ** 2), None)
            if nearby is None:
                cells.setdefault((y, x), []).append(
                    [name, key, address, lat, lon, set(tags.split()), city,
                     set(aliases.split("|")) - {""}, confidence, street, trusted])
            else:
                nearby[5].update(tags.split())
                nearby[7].update(aliases.split("|"))
                nearby[8] = max(nearby[8], confidence)
                nearby[6] = nearby[6] or city
        for candidates in cells.values():
            for name, key, address, lat, lon, tags, city, aliases, confidence, street, trusted in candidates:
                yield (name, key, address, lat, lon, " | ".join(place_words(tag) for tag in sorted(tags)),
                       city, "|".join(sorted(aliases - {""})), confidence, street, trusted)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, help="Use an export of OVERTURE_QUERY.")
    parser.add_argument("--beaches", type=Path, help="Use a downloaded FDEP GeoJSON response.")
    parser.add_argument("--cities", type=Path, help="Use a merged Census GeoJSON response.")
    parser.add_argument("--extension-dir", type=Path)
    args = parser.parse_args()
    with TemporaryDirectory() as temp, duckdb.connect(config={"threads": 4, "memory_limit": "768MB"}) as source:
        if args.extension_dir:
            source.execute("SET extension_directory = ?", [str(args.extension_dir)])
        source.execute("INSTALL spatial; LOAD spatial")
        records = overture_rows(source, args.csv)
        index = Path(temp) / "places.sqlite"
        with closing(sqlite3.connect(index)) as db:
            db.executescript("""
                PRAGMA temp_store = FILE;
                PRAGMA cache_size = -32768;
                CREATE TABLE places(name TEXT, name_norm TEXT, address TEXT, lat REAL, lon REAL,
                    tags_norm TEXT, city_norm TEXT, aliases_norm TEXT, confidence REAL,
                    has_street INTEGER, trusted INTEGER);
                CREATE TABLE cities(city_norm TEXT PRIMARY KEY, name TEXT, lat REAL, lon REAL, geometry TEXT);
            """)
            with closing(sqlite3.connect(Path(temp) / "staging.sqlite")) as staged:
                staged.execute("""CREATE TABLE raw(name, norm, address, lat, lon, tags, city,
                    aliases, confidence, street, trusted)""")
                insert = "INSERT INTO raw VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
                while batch := records.fetchmany(20_000):
                    staged.executemany(insert, (row for raw in batch if (row := prepare(raw))))
                beaches = list(beach_rows(args.beaches))
                staged.executemany(insert, (row for raw in beaches if (row := prepare(raw, True))))
                staged.executemany(insert, (prepare((*row[:6], "", row[6], 1.0, True), True) for row in LANDMARKS))
                ordered = staged.execute("SELECT * FROM raw ORDER BY norm, trusted DESC, street DESC, confidence DESC, lat, lon")
                db.executemany("INSERT INTO places VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", deduplicate(ordered))
            db.executemany("INSERT OR IGNORE INTO cities VALUES (?, ?, ?, ?, ?)", cities(args.cities))
            db.executescript("""
                CREATE INDEX places_city ON places(city_norm);
                CREATE VIRTUAL TABLE places_fts USING fts5(name_norm, aliases_norm, tags_norm,
                    content='places', tokenize='unicode61 remove_diacritics 2', columnsize=0);
                CREATE VIRTUAL TABLE places_trigram USING fts5(name_norm, aliases_norm,
                    content='places', tokenize='trigram', detail=none, columnsize=0);
                INSERT INTO places_fts(places_fts) VALUES('rebuild');
                INSERT INTO places_trigram(places_trigram) VALUES('rebuild');
                INSERT INTO places_fts(places_fts) VALUES('optimize');
                INSERT INTO places_trigram(places_trigram) VALUES('optimize');
            """)
            counts = [db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] for table in ("places", "cities")]
            if counts[0] < 100_000 or counts[1] < 500 or len(beaches) < 1000:
                raise ValueError("Florida index data is incomplete.")
        with NamedTemporaryFile(dir=TARGET.parent, delete=False) as output:
            temp_path = Path(output.name)
            with index.open("rb") as original, gzip.GzipFile(
                filename="", mode="wb", fileobj=output, compresslevel=7, mtime=0,
            ) as compressed:
                shutil.copyfileobj(original, compressed)
        try:
            temp_path.replace(TARGET)
        finally:
            temp_path.unlink(missing_ok=True)
    print(f"Indexed {counts[0]:,} places, {len(beaches):,} beach access records and {counts[1]:,} localities.")


if __name__ == "__main__":
    main()
