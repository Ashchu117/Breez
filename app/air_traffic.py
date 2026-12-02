import json
import logging
from dataclasses import dataclass, field
from hashlib import blake2s
from math import isfinite
from threading import BoundedSemaphore, Lock
from time import monotonic, time
from typing import Annotated
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from fastapi import APIRouter, Header, HTTPException, Response

router = APIRouter(prefix="/api")
logger = logging.getLogger(__name__)

FEED_POINT_URL = "https://api.adsb.lol/v2/point"
RADIUS_NM = 250
FLORIDA_SECTORS = ((30.2, -86.0), (27.25, -81.5))
FLORIDA_EXTENT = (24.2, -87.8, 31.1, -79.7)
# Two calls per refresh stay below the shared daily budget for one worker.
REFRESH_SECONDS = 420
RETRY_SECONDS = 30
MAX_SNAPSHOT_AGE_SECONDS = 15 * 60
MAX_POSITION_AGE_SECONDS = 90
MAX_FEED_BYTES = 4 * 1024 * 1024
# Leave headroom under the unauthenticated 500 requests per IP per UTC day.
REQUESTS_PER_DAY = 450
cache_lock = Lock()
upstream_slots = BoundedSemaphore(4)
budget_day = -1
requests_used = 0
blocked_until = 0.0


@dataclass
class CachedRegion:
    lock: Lock = field(default_factory=Lock)
    snapshot: dict | None = None
    refresh_at: float = 0.0
    delayed: bool = False


regions = {center: CachedRegion() for center in FLORIDA_SECTORS}


def valid_number(value) -> bool:
    return type(value) in (float, int) and isfinite(value)


def read_snapshot(lat: float, lon: float) -> dict:
    url = f"{FEED_POINT_URL}/{lat}/{lon}/{RADIUS_NM}"
    request = Request(url, headers={"User-Agent": "Breez/1.0", "Accept": "application/json"})
    with urlopen(request, timeout=5) as response:
        content = response.read(MAX_FEED_BYTES + 1)
    if len(content) > MAX_FEED_BYTES:
        raise ValueError("Aircraft feed exceeded the response size limit")

    payload = json.loads(content)
    observed_at = payload.get("now")
    records = payload.get("ac")
    if not valid_number(observed_at) or abs(time() - observed_at / 1000) > 120:
        raise ValueError("Aircraft feed timestamp is outside the freshness window")
    if records is None and payload.get("total") == 0:
        records = []
    if not isinstance(records, list):
        raise ValueError("Aircraft feed is missing its aircraft list")

    aircraft = []
    for record in records:
        if not isinstance(record, dict):
            continue
        latitude, longitude, age = (record.get(key) for key in ("lat", "lon", "seen_pos"))
        if not all(valid_number(value) for value in (latitude, longitude, age)):
            continue
        if not (-90 <= latitude <= 90 and -180 <= longitude <= 180 and 0 <= age <= MAX_POSITION_AGE_SECONDS):
            continue

        south, west, north, east = FLORIDA_EXTENT
        if not (south <= latitude <= north and west <= longitude <= east):
            continue
        identifier = record.get("hex")
        if not isinstance(identifier, str) or len(identifier) > 12 or not identifier:
            continue
        heading = record.get("track")
        aircraft.append({
            "id": identifier,
            "position_at": observed_at - age * 1000,
            "altitude_ft": record["alt_baro"] if valid_number(record.get("alt_baro")) else None,
            "on_ground": record.get("alt_baro") == "ground",
            "latitude": latitude,
            "longitude": longitude,
            "heading": heading % 360 if valid_number(heading) else None,
        })

    return {
        "observed_at": observed_at,
        "aircraft": aircraft,
        "source": url,
        "region": {"lat": lat, "lon": lon},
    }


def reserve_request() -> bool:
    global budget_day, requests_used

    with cache_lock:
        today = int(time() // 86_400)
        if today != budget_day:
            budget_day = today
            requests_used = 0
        if requests_used >= REQUESTS_PER_DAY or monotonic() < blocked_until:
            return False
        requests_used += 1
        return True


def refresh_region(cached: CachedRegion, lat: float, lon: float) -> None:
    global blocked_until

    cached.delayed = True
    cached.refresh_at = monotonic() + RETRY_SECONDS
    if not upstream_slots.acquire(blocking=False):
        return
    try:
        if not reserve_request():
            return
        cached.snapshot = read_snapshot(lat, lon)
        cached.delayed = False
        cached.refresh_at = monotonic() + REFRESH_SECONDS
    except (OSError, ValueError, AttributeError) as error:
        if isinstance(error, HTTPError) and error.code == 429:
            retry_after = error.headers.get("Retry-After", "")
            backoff = int(retry_after) if retry_after.isdecimal() else 900
            with cache_lock:
                blocked_until = max(blocked_until, monotonic() + backoff)
        logger.warning("Aircraft feed unavailable: %s", error)
    finally:
        upstream_slots.release()


def florida_traffic() -> dict:
    sectors = []
    positions = {}
    for center, cached in regions.items():
        with cached.lock:
            if monotonic() >= cached.refresh_at:
                refresh_region(cached, *center)
            snapshot = cached.snapshot
            if snapshot and time() - snapshot["observed_at"] / 1000 > MAX_SNAPSHOT_AGE_SECONDS:
                snapshot = None
            sectors.append({
                "center": {"lat": center[0], "lon": center[1]},
                "radius_nm": RADIUS_NM,
                "observed_at": snapshot["observed_at"] if snapshot else None,
                "delayed": cached.delayed or snapshot is None,
            })
            if snapshot:
                for aircraft in snapshot["aircraft"]:
                    existing = positions.get(aircraft["id"])
                    if existing is None or aircraft["position_at"] > existing["position_at"]:
                        positions[aircraft["id"]] = aircraft
    observed = [sector["observed_at"] for sector in sectors if sector["observed_at"] is not None]
    return {
        "aircraft": list(positions.values()),
        "scope": "florida",
        "observed_at": min(observed, default=None),
        "delayed": any(sector["delayed"] for sector in sectors),
        "sectors": sectors,
    }


@router.get("/air-traffic", response_model=None)
def air_traffic(response: Response, if_none_match: Annotated[str | None, Header()] = None) -> dict | Response:
    response.headers["Cache-Control"] = "private, no-cache"
    result = florida_traffic()
    if result["observed_at"] is None:
        raise HTTPException(
            status_code=503, detail="Florida aircraft data is temporarily unavailable",
            headers={"Cache-Control": "no-store"},
        )
    version = [(sector["observed_at"], sector["delayed"]) for sector in result["sectors"]]
    tag = '"' + blake2s(repr(version).encode(), digest_size=8).hexdigest() + '"'
    response.headers["ETag"] = tag
    client_tags = {candidate.strip().removeprefix("W/") for candidate in (if_none_match or "").split(",")}
    if tag in client_tags or "*" in client_tags:
        return Response(status_code=304, headers=response.headers)
    return result
