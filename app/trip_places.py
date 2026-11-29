"""Resolve Florida trip searches against the local place index."""

import json
import re
import sqlite3
from functools import lru_cache
from threading import BoundedSemaphore
from time import monotonic
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from fastapi import APIRouter, HTTPException, Response
from pydantic import Field

from app.local_places import search_index
from app.mission_contracts import Contract, Coordinates, Place, TripCategory

router = APIRouter(prefix="/api")
CENSUS_PLACES = "https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/Places_CouSub_ConCity_SubMCD/MapServer"
LIMIT_BYTES = 512 * 1024
slots = BoundedSemaphore(2)


def normalize_city(city):
    if city and city.casefold() == "delray":
        return "Delray Beach"
    return re.sub(r"^ft\.?\s+", "Fort ", city, flags=re.IGNORECASE) if city else city


class TripPlacesRequest(Contract):
    category: TripCategory | None
    city: str | None
    region: Coordinates
    keyword: str | None = Field(default=None, min_length=1, max_length=120)


def read_json(url, timeout=6):
    request = Request(url, headers={
        "User-Agent": "Breez/1.0 (https://breez.skysoft.us/)",
        "Accept": "application/json",
    })
    with urlopen(request, timeout=timeout) as upstream:
        raw = upstream.read(LIMIT_BYTES + 1)
    if len(raw) > LIMIT_BYTES:
        raise ValueError("Map response too large")
    return json.loads(raw)


@lru_cache(maxsize=96)
def city_polygons(city, cache_window):
    params = urlencode({
        "f": "geojson", "outFields": "BASENAME", "outSR": "4326",
        "where": "STATE='12' AND UPPER(BASENAME)='" + city.upper().replace("'", "''") + "'",
        "maxAllowableOffset": "0.0002",
    })
    for layer in (4, 5):
        result = read_json(f"{CENSUS_PLACES}/{layer}/query?{params}")
        if "error" in result:
            raise ValueError("Census place search unavailable")
        for feature in result["features"]:
            geometry = feature.get("geometry") or {}
            if geometry.get("type") == "Polygon":
                return [geometry["coordinates"]]
            if geometry.get("type") == "MultiPolygon":
                return geometry["coordinates"]
    return []


@router.post("/trip-places")
def trip_places(payload: TripPlacesRequest, response: Response) -> list[Place]:
    response.headers["Cache-Control"] = "no-store"
    if not payload.category and not payload.keyword:
        raise HTTPException(422, "Enter a place or category.")
    city = payload.city
    if city and (len(city) > 80 or not re.fullmatch(r"[\w .'-]+", city)):
        raise HTTPException(422, "Use a Florida city name.")
    city = normalize_city(city)
    lat, lon = payload.region.lat, payload.region.lon
    if not (24 <= lat <= 31.5 and -88 <= lon <= -79.5):
        raise HTTPException(422, "Choose a starting point in Florida.")
    if not slots.acquire(blocking=False):
        raise HTTPException(503, "Place search is busy. Try again.")
    try:
        polygons = city_polygons(city, int(monotonic() // 300)) if city else []
        if city and not polygons:
            return []
        return search_index(payload.category, payload.keyword, lat, lon, polygons)
    except (OSError, ValueError, TypeError, AttributeError, KeyError, sqlite3.Error):
        raise HTTPException(503, "Florida place search is temporarily unavailable.") from None
    finally:
        slots.release()
