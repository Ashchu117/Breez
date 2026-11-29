"""Bounded, read-only search against the bundled Florida place database."""

import gzip
import json
import re
import shutil
import sqlite3
from contextlib import closing
from difflib import SequenceMatcher, get_close_matches
from functools import cache
from math import cos, hypot, radians
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from time import monotonic

from app.florida import inside_ring
from app.mission_contracts import Place
from app.place_text import place_words

BUNDLE = Path(__file__).with_name("data") / "florida-places.sqlite.gz"
FLORIDA = (-87.7, 24.3, -79.8, 31.1)
CATEGORY_ALIASES = {
    "arcade": ("arcade", "video arcade", "amusement arcade", "video game arcade"),
    "beach": ("public beach access", "beach", "beach access"),
    "movie theater": ("movie theater", "cinema", "movie theatre", "drive in theater"),
    "bowling": ("bowling", "bowling alley", "bowling center"),
    "mini golf": ("mini golf", "miniature golf", "miniature golf course"),
    "coffee": ("cafe", "coffee shop", "coffee and tea shop", "coffee"),
    "boba": ("bubble tea shop", "bubble tea", "boba", "boba tea"),
    "gym": ("gym", "fitness centre", "fitness center", "gym and fitness center"),
    "park": ("park", "public park", "state park", "recreation area"),
    "mall": ("shopping mall", "shopping center", "mall"),
    "game store": ("video game store", "video games", "video game shop", "game store"),
    "tabletop game store": ("board game store", "tabletop game store", "hobby shop", "games"),
    "auto repair": ("automotive repair", "car repair", "auto repair", "auto mechanic"),
    "grocery store": ("grocery store", "supermarket", "organic grocery store"),
    "hotel": ("hotel",),
}
KEYWORDS = {
    **{word: key for key, terms in CATEGORY_ALIASES.items() for word in (key, *terms)},
    "beaches": "beach", "public beaches": "beach", "mechanic": "auto repair",
    "mechanics": "auto repair", "auto repair shop": "auto repair", "coffee shops": "coffee",
    "movie theaters": "movie theater", "arcades": "arcade", "bowling alleys": "bowling",
    "miniature golfing": "mini golf", "gyms": "gym", "parks": "park", "malls": "mall",
    "game shops": "game store", "boba tea shop": "boba",
}
CATEGORY_NAMES = tuple(KEYWORDS)
CITY_ALIASES = {"delray": "delray beach"}
CATEGORY_EXCLUSIONS = {
    "movie theater": ("luau", "dinner theater"),
    "bowling": ("pro shop", "bowling supply", "bowlersmart"),
    "auto repair": ("tag agency", "title agency", "dmv"),
    "park": ("south florida usa", "preschool playground"),
}
# The venue confirms miniature golf, which is absent from its Overture classification.
# https://thefamilyfuncenter.com/attractions/adventure-golf/
VERIFIED_CATEGORY_TAGS = {("family fun center", "lakeland"): {"mini golf"}}
STOP_WORDS = {"a", "of", "the", "and"}
BROAD_QUERIES = {"the", "and", "a", "florida", "near", "me", "somewhere", "places", "unknown"}
index_lock = Lock()


@cache
def bundled_index():
    directory = TemporaryDirectory(prefix="breez-places-")
    path = Path(directory.name) / "places.sqlite"
    with gzip.open(BUNDLE, "rb") as source, path.open("wb") as target:
        shutil.copyfileobj(source, target)
    return directory, path


def search_category(text, *, fuzzy=False):
    key = place_words(text)
    if key in KEYWORDS:
        return KEYWORDS[key]
    if fuzzy and len(key) >= 4:
        matches = get_close_matches(key, CATEGORY_NAMES, n=1, cutoff=0.84)
        if matches:
            return KEYWORDS[matches[0]]
    return None


def quoted(term):
    return '"' + term.replace('"', '""') + '"'


def name_terms(name, prefix=True):
    return " AND ".join(
        "{name_norm aliases_norm} : " + quoted(word) + ("*" if prefix else "")
        for word in name.split()[:12]
    )


def local_bounds(lat, lon, miles):
    vertical = miles / 69.0
    horizontal = vertical / max(cos(radians(lat)), 0.8)
    return lon - horizontal, lat - vertical, lon + horizontal, lat + vertical


def city_record(db, city):
    key = place_words(city)
    key = CITY_ALIASES.get(key, re.sub(r"^ft ", "fort ", key))
    return db.execute("SELECT * FROM cities WHERE city_norm = ?", (key,)).fetchone()


def city_bounds(record):
    geometry = json.loads(record["geometry"])
    polygons = [geometry["coordinates"]] if geometry["type"] == "Polygon" else geometry["coordinates"]
    lons, lats = zip(*(point for polygon in polygons for point in polygon[0]))
    return polygons, (min(lons), min(lats), max(lons), max(lats))


def read_candidates(db, table, expression, lat, lon, bounds, name=""):
    west, south, east, north = bounds
    scale = cos(radians(lat)) ** 2
    return db.execute(f"""
        SELECT p.* FROM {table} JOIN places p ON p.rowid = {table}.rowid
        WHERE {table} MATCH ? AND p.lat BETWEEN ? AND ? AND p.lon BETWEEN ? AND ?
        ORDER BY (p.name_norm = ?) DESC, p.trusted DESC,
            (p.lat - ?) * (p.lat - ?) + (p.lon - ?) * (p.lon - ?) * ?
        LIMIT 180
        """, (expression, south, north, west, east, name, lat, lat, lon, lon, scale)).fetchall()


def name_relevance(name, names, *, fuzzy):
    if not name:
        return 0
    words = name.split()
    meaningful = [word for word in words if word not in STOP_WORDS]
    best = 0
    for candidate in names:
        if candidate == name:
            return 12
        if candidate.startswith(name):
            best = max(best, 9)
        elif all(any(token.startswith(word) for token in candidate.split()) for word in words):
            best = max(best, 7)
        elif fuzzy and meaningful:
            tokens = candidate.split()
            if len(name) >= 4 and name in candidate:
                best = max(best, 5.5)
            elif all(any(token.startswith(word) or (
                    len(word) >= 4 and len(token) >= 4
                    and SequenceMatcher(None, word, token).ratio() >= 0.75
                ) for token in tokens) for word in meaningful):
                best = max(best, 4.5 + SequenceMatcher(None, name, candidate).ratio())
    return best


def rank(rows, name, terms, lat, lon, polygons, *, city_key=None, category=None, fuzzy=False, minimum=0):
    ranked = {}
    scale = cos(radians(lat))
    for row in rows:
        position = Place(name=row['name'], address=row['address'], lat=row['lat'], lon=row['lon'])
        verified = VERIFIED_CATEGORY_TAGS.get((row["name_norm"], row["city_norm"]), set())
        if polygons and not (verified and row["city_norm"] == city_key) and not any(
                inside_ring(position, outer) and not any(inside_ring(position, hole) for hole in holes)
                for outer, *holes in polygons):
            continue
        types = set(row["tags_norm"].split(" | ")) | verified
        names = [row["name_norm"], *row["aliases_norm"].split("|")]
        relevance = name_relevance(name, names, fuzzy=fuzzy)
        if (name and relevance <= minimum) or (terms and not terms.intersection(types)):
            continue
        if any(excluded in row["name_norm"] for excluded in CATEGORY_EXCLUSIONS.get(category, ())):
            continue
        if name and not row["trusted"] and not row["has_street"] and relevance < 9 and not terms and not fuzzy:
            continue
        miles = 69.0 * hypot(position.lat - lat, (position.lon - lon) * scale)
        score = relevance + 4 * bool(terms) + 3 / (1 + miles / 10)
        score += 0.6 * row["has_street"] + 0.5 * row["confidence"] + 1.0 * row["trusted"]
        ranked[(position.name, position.lat, position.lon)] = (score, miles, position, bool(row["trusted"] and relevance == 12))
    return sorted(ranked.values(), key=lambda item: (-item[0], item[1], item[2].name))


def trigram_expression(name):
    # OR individual indexed grams to recall a misspelling, then score the full name.
    grams = list(dict.fromkeys(name[i:i+3] for i in range(len(name) - 2)
                             if name[i:i+3].isalnum()))
    return " OR ".join(map(quoted, grams[:14]))


def search_index(category, keyword, lat, lon, city=None):
    with index_lock:
        _, path = bundled_index()
    name = place_words(keyword or "")
    if not category and (len(name) < 3 or name in BROAD_QUERIES):
        return []
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA cache_size = -4096")
        db.execute("PRAGMA temp_store = FILE")
        deadline = monotonic() + 0.85
        db.set_progress_handler(lambda: int(monotonic() > deadline), 20_000)
        return search_connection(db, category, name, lat, lon, city)


def search_connection(db, category, name, lat, lon, city=None):
    if not city and not category and " in " in name:
        candidate, _, city_hint = name.rpartition(" in ")
        if city_record(db, city_hint):
            name, city = candidate, city_hint
    if not category and name:
        locality = city_record(db, name)
        if locality and city and locality["city_norm"] != place_words(city):
            return []
        if locality:
            return [Place(name=locality["name"], address="Florida", lat=locality["lat"], lon=locality["lon"])]

    parsed = search_category(category.split(":")[-1], fuzzy=False) if category else search_category(name, fuzzy=True)
    if category and not parsed:
        parsed = place_words(category.split(":")[-1])
    if not category and parsed:
        name = ""
    if parsed and name and search_category(name) == parsed:
        name = ""
    terms = set(CATEGORY_ALIASES.get(parsed, (parsed,))) if parsed else set()
    if parsed == "beach":
        terms = {"public beach access", "public beach"}

    polygons = []
    city_key = None
    if city:
        record = city_record(db, city)
        if record is None:
            return []
        polygons, scope = city_bounds(record)
        city_key = record["city_norm"]
        boxes = [scope]
        lat, lon = record["lat"], record["lon"]
    elif parsed:
        boxes = [local_bounds(lat, lon, miles) for miles in (4, 12, 28, 65)]
    else:
        boxes = [FLORIDA]

    expressions = []
    if terms:
        filters = ["tags_norm : " + quoted(term) for term in sorted(terms)]
        filters.extend("name_norm : " + quoted(venue) for (venue, _), verified in VERIFIED_CATEGORY_TAGS.items()
                       if terms & verified)
        tag_query = "(" + " OR ".join(filters) + ")"
        expressions.append((tag_query + (" AND " + name_terms(name, prefix=False) if name else ""), name, terms))
        if parsed != "beach":
            # Some venues use a category only in their name. Keep a requested brand mandatory.
            name_query = "(" + " OR ".join(name_terms(term) for term in sorted(terms)) + ")"
            expressions.append((name_query + (" AND " + name_terms(name, prefix=False) if name else ""), name, set()))
    elif name:
        expressions.append((name_terms(name), name, set()))

    best = []
    for expression, query_name, required in expressions:
        for box in boxes:
            rows = read_candidates(db, "places_fts", expression, lat, lon, box, query_name)
            ranked = rank(rows, query_name, required, lat, lon, polygons, city_key=city_key, category=parsed)
            if ranked:
                best = ranked
            if len(best) >= 8:
                break
        if best:
            break

    if not best and name and (expression := trigram_expression(name)):
        for box in boxes:
            rows = read_candidates(db, "places_trigram", expression, lat, lon, box, name)
            ranked = rank(rows, name, terms, lat, lon, polygons, city_key=city_key, category=parsed, fuzzy=True, minimum=4)
            if ranked:
                best = ranked
            if len(best) >= 8:
                break

    if not category and " and " in name and not any(score >= 12 for score, _, _, _ in best):
        parts = name.split(" and ")
        if (len(parts) == 2 and all(len(part.split()) >= 2 for part in parts)
                and not any(SequenceMatcher(None, name, place_words(p.name)).ratio() > 0.85
                            for _, _, p, _ in best)):
            separate = [search_connection(db, None, part, lat, lon, city) for part in parts]
            if all(separate) and separate[0][0] != separate[1][0]:
                return [matches[0] for matches in separate]
    verified = [place for _, _, place, trusted in best if trusted]
    if verified and not parsed:
        return verified[:8]
    return [place for _, _, place, _ in best[:8]]
