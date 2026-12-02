"""Repeatable synthetic traffic for the Breez demonstration."""

from functools import cache
from random import Random

from fastapi import APIRouter

from app.faa_airspace import bounds, overlaps
from app.florida import is_in_florida
from app.mission_contracts import Coordinates

router = APIRouter(prefix="/api")
LANES_FT_AGL = (150, 225, 300, 375)
DRONE_MARGIN_NM = .15
HUBS = (
    (30.42, -87.22), (30.46, -86.61), (30.19, -85.66), (30.45, -84.28),
    (30.29, -82.99), (30.33, -81.66), (29.65, -82.32), (29.19, -82.14),
    (29.20, -81.05), (28.54, -81.38), (28.08, -80.62), (28.04, -81.95),
    (27.95, -82.48), (27.34, -82.50), (27.43, -80.35), (26.64, -81.85),
    (26.71, -80.07), (26.15, -80.20), (25.78, -80.26), (24.56, -81.77),
)


def drone_tracks():
    rng = Random(2026)
    reserved = {lane: [] for lane in LANES_FT_AGL}
    for index, (lat, lon) in enumerate(HUBS):
        made = 0
        for _ in range(300):
            origin = Coordinates(lat=lat + rng.uniform(-.07, .07), lon=lon + rng.uniform(-.08, .08))
            destination = Coordinates(lat=origin.lat + rng.uniform(-.035, .035),
                                      lon=origin.lon + rng.uniform(-.035, .035))
            middle = Coordinates(lat=(origin.lat + destination.lat) / 2,
                                 lon=(origin.lon + destination.lon) / 2)
            if origin == destination or not all(is_in_florida(point) for point in (origin, middle, destination)):
                continue
            lane = LANES_FT_AGL[made % len(LANES_FT_AGL)]
            west, south, east, north = bounds(((origin.lon, origin.lat), (destination.lon, destination.lat)))
            padded = west - .004, south - .004, east + .004, north + .004
            if any(overlaps(padded, existing) for existing in reserved[lane]):
                continue
            reserved[lane].append((west, south, east, north))
            period = rng.randrange(360, 1201)
            yield {
                "id": f"SIM-{index * 8 + made + 1:03d}",
                "altitude_agl_ft": lane,
                "start": origin.model_dump(), "end": destination.model_dump(),
                "period_seconds": period, "phase_seconds": rng.randrange(period),
            }
            made += 1
            if made == 8:
                break


@cache
def fleet():
    return tuple(drone_tracks())


def drone_position(drone, timestamp):
    fraction = ((timestamp + drone["phase_seconds"]) % drone["period_seconds"]) / drone["period_seconds"]
    progress = 1 - abs(2 * fraction - 1)
    return Coordinates(**{
        key: drone["start"][key] + (drone["end"][key] - drone["start"][key]) * progress
        for key in ("lat", "lon")
    })


@router.get("/simulated-drones")
def simulated_drones():
    return {"simulated": True, "drones": fleet()}
