"""Additional evidence for a selected simulated route."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from itertools import pairwise
from threading import BoundedSemaphore

from fastapi import APIRouter, HTTPException, Response
from pydantic import AwareDatetime, Field, model_validator

from app.air_traffic import FLORIDA_EXTENT, florida_traffic
from app.drone_traffic import DRONE_MARGIN_NM, drone_position, fleet
from app.faa_airspace import segments_intersect
from app.mission_contracts import Contract, Coordinates
from app.route_altitude import altitude_review, interpolated
from app.route_geometry import corridor_distance_nm, route_samples
from app.route_notices import notices_review
from app.route_simulation import distance_miles
from app.route_weather import route_weather

router = APIRouter(prefix="/api")
AIRCRAFT_FRESH_SECONDS = 150
CORRIDOR_NM = 1
review_slots = BoundedSemaphore(3)
review_workers = ThreadPoolExecutor(max_workers=9, thread_name_prefix="breez-review")


class RouteContextRequest(Contract):
    points: list[Coordinates] = Field(min_length=2, max_length=512)
    pickup: AwareDatetime | None
    dropoff: AwareDatetime | None

    @model_validator(mode="after")
    def validate_route(self):
        south, west, north, east = FLORIDA_EXTENT
        if not all(south <= p.lat <= north and west <= p.lon <= east for p in self.points):
            raise ValueError("Route leaves the Florida review area")
        if self.pickup and self.dropoff:
            if not timedelta(0) < self.dropoff - self.pickup <= timedelta(hours=36):
                raise ValueError("The simulated flight window is invalid")
        return self


def simulated_traffic(points, now):
    nearby = 0
    paths = []
    segments = [((a.lon, a.lat), (b.lon, b.lat)) for a, b in pairwise(points)]
    for drone in fleet():
        position = drone_position(drone, now.timestamp())
        if corridor_distance_nm(position.lat, position.lon, points) <= CORRIDOR_NM:
            nearby += 1
        a, b = (Coordinates(**drone[key]) for key in ("start", "end"))
        if not any(segments_intersect((a.lon, a.lat), (b.lon, b.lat), start, end) for start, end in segments):
            continue
        # Keep only the sections of the intersecting track close to the preview path.
        run = []
        for index in range(41):
            point = interpolated(a, b, index / 40)
            if corridor_distance_nm(point.lat, point.lon, points) <= DRONE_MARGIN_NM:
                run.append([point.lon, point.lat])
            elif run:
                if len(run) >= 2:
                    paths.append(run)
                run = []
        if len(run) >= 2:
            paths.append(run)
    return {"nearby": nearby, "overlap_paths": paths}


def aircraft_review(route, now):
    feed = florida_traffic()
    now_ms = now.timestamp() * 1000
    fresh = [
        sector for sector in feed["sectors"]
        if sector["observed_at"] is not None and
        0 <= now_ms - sector["observed_at"] <= AIRCRAFT_FRESH_SECONDS * 1000
    ]
    report = {
        "observed_at": feed["observed_at"],
        "fresh_sectors": len(fresh), "total_sectors": len(feed["sectors"]),
        "contacts": [], "corridor_nm": CORRIDOR_NM,
    }
    planned = route.pickup or route.dropoff
    if planned and planned > now + timedelta(seconds=AIRCRAFT_FRESH_SECONDS):
        return {**report, "status": "future_snapshot_only"}
    if not fresh:
        return {**report, "status": "stale" if feed["observed_at"] else "unavailable"}
    covered = sum(
        any(distance_miles(point, Coordinates(**sector["center"])) <= sector["radius_nm"] * 1.15078
            for sector in fresh)
        for _, point in route_samples(route.points, 21)
    )
    if not covered:
        return {**report, "status": "unavailable"}
    contacts = []
    for aircraft in feed["aircraft"]:
        if aircraft["on_ground"] or not 0 <= now_ms - aircraft["position_at"] <= AIRCRAFT_FRESH_SECONDS * 1000:
            continue
        distance = corridor_distance_nm(aircraft["latitude"], aircraft["longitude"], route.points)
        if distance <= CORRIDOR_NM:
            contacts.append({"distance_nm": round(distance, 2), "altitude_ft": aircraft["altitude_ft"]})
    contacts.sort(key=lambda contact: contact["distance_nm"])
    return {**report, "status": "complete" if covered == 21 else "partial",
            "contacts": contacts[:8], "contact_count": len(contacts)}


@router.post("/route-context")
def route_context(route: RouteContextRequest, response: Response):
    response.headers["Cache-Control"] = "no-store"
    if not review_slots.acquire(blocking=False):
        raise HTTPException(503, "Route review is busy. Try again.")
    now = datetime.now(timezone.utc)
    start = route.pickup or route.dropoff or now
    end = route.dropoff if route.dropoff and route.dropoff >= start else start
    try:
        jobs = {
            "aircraft": review_workers.submit(aircraft_review, route, now),
            "weather": review_workers.submit(route_weather, list(route_samples(route.points, 5)), start, end),
            "notices": review_workers.submit(notices_review, route.points, start, end),
            "simulated": review_workers.submit(simulated_traffic, route.points, now),
        }
        weather = jobs["weather"].result()
        altitude = altitude_review(route.points, start, end, weather)
        return {**{name: job.result() for name, job in jobs.items()}, "altitude": altitude}
    finally:
        review_slots.release()
