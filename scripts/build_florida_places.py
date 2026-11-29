#!/usr/bin/env python3
"""Build Breez's Florida search index from Overture Places and Florida DEP."""

import argparse
import gzip
import json
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode
from urllib.request import urlopen

import duckdb

ROOT = Path(__file__).resolve().parents[1]
RELEASE = "2026-11-18.0"
COLLECTION = f"https://stac.overturemaps.org/{RELEASE}/places/place/collection.json"
BEACHES = "https://ca.dep.state.fl.us/arcgis/rest/services/External_Services/ORP_APP/MapServer/1/query"
WEST, SOUTH, EAST, NORTH = -87.7, 24.3, -79.8, 31.1
TARGET = ROOT / "app/data/florida-places.sqlite.gz"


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


def overture_rows(connection, csv_path):
    boundary = (ROOT / "app/static/florida-boundary.json").read_text(encoding="utf-8")
    if csv_path:
        source = "SELECT * FROM read_csv(?, types={'postal': 'VARCHAR'})"
        source_parameters = [str(csv_path)]
    else:
        connection.execute("INSTALL httpfs; LOAD httpfs")
        source = """
            SELECT names.primary AS name, coalesce(addresses[1].freeform, '') AS street,
                coalesce(addresses[1].locality, '') AS city, coalesce(addresses[1].postcode, '') AS postal,
                round(bbox.ymin, 6) AS lat, round(bbox.xmin, 6) AS lon,
                array_to_string(list_distinct(list_concat(taxonomy.hierarchy,
                    taxonomy.alternates, [basic_category])), ' ') AS tags
            FROM read_parquet(?)
            WHERE bbox.xmin BETWEEN ? AND ? AND bbox.ymin BETWEEN ? AND ?
                AND nullif(names.primary, '') IS NOT NULL AND confidence >= 0.55
                AND coalesce(operating_status, 'open') <> 'permanently_closed'
                AND (addresses[1].region IS NULL OR addresses[1].region IN ('US-FL', 'FL'))
        """
        source_parameters = [overture_urls(), WEST, EAST, SOUTH, NORTH]
    return connection.execute(f"""
        SELECT left(name, 240), left(concat_ws(', ', nullif(street, ''), nullif(city, ''),
               concat_ws(' ', 'Florida', nullif(postal, ''))), 300), lat, lon, coalesce(tags, '')
        FROM ({source}) AS candidates
        WHERE ST_Covers(ST_GeomFromGeoJSON(?), ST_Point(lon, lat))
        ORDER BY lat, lon, name
        """, [*source_parameters, boundary])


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
        yield name[:240], address[:300], lat, lon, "public_beach_access"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, help="Use a previously exported Overture CSV with the same columns.")
    parser.add_argument("--beaches", type=Path, help="Use a previously downloaded FDEP GeoJSON response.")
    parser.add_argument("--extension-dir", type=Path)
    args = parser.parse_args()
    with TemporaryDirectory() as temp, duckdb.connect() as source:
        if args.extension_dir:
            source.execute("SET extension_directory = ?", [str(args.extension_dir)])
        source.execute("INSTALL spatial; LOAD spatial")
        rows = overture_rows(source, args.csv)
        index = Path(temp) / "places.sqlite"
        with closing(sqlite3.connect(index)) as db:
            db.executescript("""
                CREATE TABLE places(name TEXT, address TEXT, lat REAL, lon REAL, tags TEXT);
                CREATE VIRTUAL TABLE places_fts USING fts5(
                    name, tags, content='places', columnsize=0, tokenize="unicode61 tokenchars '_'"
                );
            """)
            place_count = 0
            while batch := rows.fetchmany(25_000):
                db.executemany("INSERT INTO places VALUES (?, ?, ?, ?, ?)", batch)
                place_count += len(batch)
            beaches = list(beach_rows(args.beaches))
            if place_count < 100_000 or len(beaches) < 1000:
                raise ValueError("Florida data is incomplete.")
            db.executemany("INSERT INTO places VALUES (?, ?, ?, ?, ?)", beaches)
            db.execute("INSERT INTO places_fts(places_fts) VALUES ('rebuild')")
            db.execute("INSERT INTO places_fts(places_fts) VALUES ('optimize')")
            db.commit()
        with index.open("rb") as original, TARGET.open("wb") as target:
            with gzip.GzipFile(filename="", mode="wb", fileobj=target, compresslevel=6, mtime=0) as compressed:
                shutil.copyfileobj(original, compressed)
    print(f"Indexed {place_count:,} Overture places and {len(beaches):,} Florida DEP beach access sites.")


if __name__ == "__main__":
    main()
