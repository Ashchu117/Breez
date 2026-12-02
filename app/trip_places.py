"""Local-first Florida place and category endpoints."""

import sqlite3
from threading import BoundedSemaphore

from fastapi import APIRouter, HTTPException, Response
from pydantic import Field

from app.local_places import search_category, search_index
from app.mission_contracts import Contract, Coordinates, Place, TripCategory
from app.place_text import place_words
from app.route_simulation import distance_miles

router = APIRouter(prefix="/api")
slots = BoundedSemaphore(4)
LOVEBIRD_NAME = "LoveBird Almost Famous Chicken"
# Branch addresses published by LoveBird.
LOVEBIRD_BRANCHES = (
    ("lakeland", Place(name=LOVEBIRD_NAME, address="2101 South Florida Avenue, Lakeland, FL",
                       lat=28.0183316, lon=-81.9573739)),
    ("winter haven", Place(name=LOVEBIRD_NAME, address="199 6th Street NW, Winter Haven, FL",
                           lat=28.0238877, lon=-81.7330421)),
)


def is_lovebird_name(query):
    key = query.replace(" ", "")
    return len(key) >= 5 and "lovebirdalmostfamouschicken".startswith(key)


def lovebird_branches(keyword, city, origin):
    query, _, scope = place_words(keyword or "").partition(" in ")
    if not is_lovebird_name(query):
        return None
    area = place_words(city) if city else scope
    matches = [branch for locality, branch in LOVEBIRD_BRANCHES if not area or locality == area]
    return sorted(matches, key=lambda place: distance_miles(origin, place))


def distinct_matches(places):
    results = []
    for place in places:
        name = place_words(place.name).replace(" ", "")
        address = place_words(place.address)
        number = address.split(" ", 1)[0] if address and address[0].isdigit() else ""
        if any(name == place_words(other.name).replace(" ", "") and
               (not number or not other.address[:1].isdigit() or number == other.address.split(" ", 1)[0])
               and ((number and address == place_words(other.address)) or distance_miles(place, other) < .065)
               for other in results):
            continue
        results.append(place)
    return results


class TripPlacesRequest(Contract):
    category: TripCategory | None = None
    city: str | None = Field(default=None, max_length=80)
    region: Coordinates
    keyword: str | None = Field(default=None, min_length=1, max_length=120)


class PlaceSuggestions(Contract):
    places: list[Place]
    allow_fallback: bool


def lookup(payload, response):
    response.headers["Cache-Control"] = "no-store"
    if not payload.category and not payload.keyword:
        raise HTTPException(422, "Enter a place or category.")
    lat, lon = payload.region.lat, payload.region.lon
    if not (24 <= lat <= 31.5 and -88 <= lon <= -79.5):
        raise HTTPException(422, "Choose a starting point in Florida.")
    branches = lovebird_branches(payload.keyword, payload.city, payload.region)
    if branches is not None:
        return branches
    if not slots.acquire(blocking=False):
        raise HTTPException(503, "Place search is busy. Try again.")
    try:
        return distinct_matches(search_index(payload.category, payload.keyword, lat, lon, payload.city))
    except (OSError, sqlite3.Error, ValueError):
        raise HTTPException(503, "Local place search is temporarily unavailable.") from None
    finally:
        slots.release()


@router.post("/trip-places")
def trip_places(payload: TripPlacesRequest, response: Response) -> list[Place]:
    return lookup(payload, response)


@router.post("/place-suggestions")
def place_suggestions(payload: TripPlacesRequest, response: Response) -> PlaceSuggestions:
    name = place_words(payload.keyword or "")
    category_text = name.split(" in ", 1)[0]
    return PlaceSuggestions(
        places=lookup(payload, response),
        allow_fallback=not (payload.category or payload.city or " in " in name
                            or search_category(category_text, fuzzy=True)),
    )
