"""Local-first Florida place and category endpoints."""

import sqlite3
from threading import BoundedSemaphore

from fastapi import APIRouter, HTTPException, Response
from pydantic import Field

from app.local_places import search_category, search_index
from app.mission_contracts import Contract, Coordinates, Place, TripCategory
from app.place_text import place_words

router = APIRouter(prefix="/api")
slots = BoundedSemaphore(4)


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
    if not slots.acquire(blocking=False):
        raise HTTPException(503, "Place search is busy. Try again.")
    try:
        return search_index(payload.category, payload.keyword, lat, lon, payload.city)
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
