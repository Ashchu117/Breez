"""SQLite full-text search over Breez's Florida place index."""

import gzip
import re
import shutil
import sqlite3
from contextlib import closing
from functools import cache
from math import cos, radians
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock

from app.florida import inside_ring
from app.mission_contracts import Place

BUNDLE = Path(__file__).parent / "data" / "florida-places.sqlite.gz"
CATEGORY_ALIASES = {
    "car_repair": ("automotive_repair",),
    "cinema": ("movie_theater",),
    "games": ("board_game_store", "tabletop_game_store", "hobby_shop"),
    "stripclub": ("strip_club",),
    "supermarket": ("grocery_store", "supermarket"),
    "video_games": ("video_game_store",),
}
index_lock = Lock()
WORD = re.compile(r"[^\W_]+", re.UNICODE)


@cache
def bundled_index():
    directory = TemporaryDirectory(prefix="breez-places-")
    path = Path(directory.name) / "places.sqlite"
    with gzip.open(BUNDLE, "rb") as source, path.open("wb") as target:
        shutil.copyfileobj(source, target)
    return directory, path


def name_match(text, prefix=False):
    words = WORD.findall(text)
    if not words:
        return ""
    if not prefix:
        return 'name : "' + " ".join(words) + '"'
    return " AND ".join(f'name : "{word}"*' for word in words)


def category_matches(category):
    if not category:
        return [""]
    value = category.split(":")[-1]
    types = CATEGORY_ALIASES.get(value, (value,))
    terms = " OR ".join(f'tags : "{term}"' for term in types)
    if value == "beach":
        return ['tags : "public_beach_access"']
    return [f"({terms})", name_match(value.replace("_", " "), prefix=True)]


def distance_order(lat):
    scale = cos(radians(lat)) ** 2
    return "(p.lat - ?) * (p.lat - ?) + (p.lon - ?) * (p.lon - ?) * ?", scale


def query_places(db, expression, lat, lon, bounds, category, polygons):
    west, south, east, north = bounds
    order, scale = distance_order(lat)
    if not category:
        order = "bm25(places_fts), " + order
    # A nearby text match alone cannot establish the location of a theme park.
    named_quality = "" if category else """
        AND p.address GLOB '[0-9]*'
        AND (' ' || p.tags || ' ') NOT LIKE '% amusement_park %'
        AND (' ' || p.tags || ' ') NOT LIKE '% amusement_attraction %'
    """
    rows = db.execute(
        f"""
        SELECT p.name, p.address, p.lat, p.lon
        FROM places_fts JOIN places AS p ON p.rowid = places_fts.rowid
        WHERE places_fts MATCH ? AND p.lat BETWEEN ? AND ? AND p.lon BETWEEN ? AND ?
        {named_quality}
        ORDER BY {order}, p.name LIMIT 100
        """,
        (expression, south, north, west, east, lat, lat, lon, lon, scale),
    )
    places = []
    for name, address, latitude, longitude in rows:
        place = Place(name=name, address=address, lat=latitude, lon=longitude)
        if polygons and not any(inside_ring(place, outer) and not any(inside_ring(place, hole) for hole in holes)
                                for outer, *holes in polygons):
            continue
        places.append(place)
    return places


def search_index(category, keyword, lat, lon, polygons):
    with index_lock:
        _, path = bundled_index()
    keyword_query = name_match(keyword, prefix=category is None) if keyword else ""
    if keyword and not keyword_query:
        return []
    if polygons:
        lons, lats = zip(*(point for polygon in polygons for point in polygon[0]))
        boxes = [(min(lons), min(lats), max(lons), max(lats))]
    else:
        lon_scale = max(cos(radians(lat)), 0.8)
        boxes = [
            (lon - radius / lon_scale, lat - radius, lon + radius / lon_scale, lat + radius)
            for radius in (0.075, 0.3, 0.8)
        ]
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        for match in category_matches(category):
            expression = " AND ".join(part for part in (match, keyword_query) if part)
            if not expression:
                continue
            for box in boxes:
                results = query_places(db, expression, lat, lon, box, category, polygons)
                if len(results) >= 8:
                    return results
            if results:
                return results
    return []
