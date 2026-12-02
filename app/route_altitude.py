"""Altitude lanes for synthetic traffic, using published obstacle and airspace data."""

import gzip
import json
import re
from collections import defaultdict
from functools import cache
from itertools import pairwise
from math import ceil, cos, floor, hypot, radians
from pathlib import Path

from app.drone_traffic import DRONE_MARGIN_NM, LANES_FT_AGL, drone_position, fleet
from app.faa_airspace import intersects_area, nearby_airspace
from app.mission_contracts import Coordinates
from app.route_geometry import corridor_distance_nm
from app.route_simulation import distance_miles

OBSTACLES = Path(__file__).with_name("data") / "florida-obstacles.json.gz"
OBSTACLE_MARGIN_NM = .12
HEIGHT_BUFFER_FT = 50
CELL = 10


@cache
def obstacle_index():
    with gzip.open(OBSTACLES, "rt", encoding="utf-8") as source:
        payload = json.load(source)
    cells = defaultdict(list)
    for lat, lon, height, top, kind in payload["obstacles"]:
        cells[floor(lat * CELL), floor(lon * CELL)].append((lat, lon, height, top, kind))
    return payload["source_date"], cells


def nearby_obstacles(points):
    stamp, cells = obstacle_index()
    matches = set()
    for a, b in pairwise(points):
        for y in range(floor((min(a.lat, b.lat) - .003) * CELL), floor((max(a.lat, b.lat) + .003) * CELL) + 1):
            for x in range(floor((min(a.lon, b.lon) - .003) * CELL), floor((max(a.lon, b.lon) + .003) * CELL) + 1):
                for record in cells.get((y, x), ()):
                    if corridor_distance_nm(*record[:2], [a, b]) <= OBSTACLE_MARGIN_NM:
                        matches.add(record)
    return stamp, matches


def interpolated(a, b, fraction):
    return Coordinates(lat=a.lat + (b.lat - a.lat) * fraction, lon=a.lon + (b.lon - a.lon) * fraction)


def close_pass(a, b, start, end, drone):
    p, q = drone["start"], drone["end"]
    if any(max(getattr(a, key), getattr(b, key)) + .004 < min(p[key], q[key]) or
           min(getattr(a, key), getattr(b, key)) - .004 > max(p[key], q[key])
           for key in ("lat", "lon")):
        return False
    half = drone["period_seconds"] / 2
    phase = drone["phase_seconds"]
    turns = [k * half - phase for k in range(floor((start + phase) / half) + 1,
                                             ceil((end + phase) / half))]
    scale = cos(radians(a.lat)) * 60
    for t0, t1 in pairwise([start, *turns, end]):
        offsets = []
        for t in (t0, t1):
            craft = interpolated(a, b, (t - start) / (end - start))
            other = drone_position(drone, t)
            offsets.append(((craft.lon - other.lon) * scale, (craft.lat - other.lat) * 60))
        (x, y), (u, v) = offsets
        dx, dy = u - x, v - y
        length = dx * dx + dy * dy
        fraction = min(1, max(0, -(x * dx + y * dy) / length)) if length else 0
        if hypot(x + dx * fraction, y + dy * fraction) <= DRONE_MARGIN_NM:
            return True
    return False


def encounter_lanes(points, start, end):
    segments = [(a, b, distance_miles(a, b)) for a, b in pairwise(points)]
    total = sum(distance for _, _, distance in segments)
    if start >= end or not total:
        return {}
    t = start
    conflicts = defaultdict(set)
    for a, b, distance in segments:
        if not distance:
            continue
        next_t = t + (end - start) * distance / total
        for drone in fleet():
            lane, identifier = drone["altitude_agl_ft"], drone["id"]
            if identifier not in conflicts[lane] and close_pass(a, b, t, next_t, drone):
                conflicts[lane].add(identifier)
        t = next_t
    return conflicts


def height_limit(label, ground):
    if label == "Surface":
        return ground
    if "UNLTD" in label:
        return float("inf")
    match = re.fullmatch(r"(\d+)\s*(?:FT|')?\s*(MSL|AGL|SFC|FL STD)", label)
    if not match:
        return None
    amount, reference = match.groups()
    value = int(amount)
    if reference == "MSL":
        return value
    if reference == "FL STD":
        return None
    return None if ground is None else ground + value


def vertical_overlap(zone, lane, grounds):
    # AGL entries can be compared directly. MSL entries need a sampled ground estimate.
    if not grounds:
        if all(label == "Surface" or "UNLTD" in label or label.endswith(("AGL", "SFC"))
               for label in (zone.lower, zone.upper)):
            grounds = [0]
        else:
            return "unknown"
    lows = [height_limit(zone.lower, ground) for ground in grounds]
    highs = [height_limit(zone.upper, ground) for ground in grounds]
    if None in lows or None in highs:
        return "unknown"
    overlap = min(lows) <= max(grounds) + lane and min(grounds) + lane <= max(highs)
    return "possible_overlap" if overlap else "outside_sampled_band"


def altitude_review(points, start, end, weather):
    terrain = [{"fraction": sample["fraction"], "ground_ft": sample["ground_ft"]} for sample in weather["samples"]]
    grounds = [sample["ground_ft"] for sample in terrain if sample["ground_ft"] is not None]
    try:
        stamp, obstacles = nearby_obstacles(points)
    except (OSError, ValueError, KeyError):
        stamp, obstacles = None, []
    encounters = encounter_lanes(points, start.timestamp(), end.timestamp())
    _, areas = nearby_airspace(points, margin=0)
    crossed = [zone for zone in areas if any(intersects_area(a, b, zone) for a, b in pairwise(points))]
    lanes = [{
        "agl_ft": lane,
        "drone_encounters": len(encounters.get(lane, ())) if end > start else None,
        "listed_obstacles": sum(height + HEIGHT_BUFFER_FT >= lane for _, _, height, _, _ in obstacles) if stamp else None,
        "published_airspace": [{
            "name": zone.name, "lower": zone.lower, "upper": zone.upper,
            "result": vertical_overlap(zone, lane, grounds),
        } for zone in crossed],
    } for lane in LANES_FT_AGL]
    selected = next((entry["agl_ft"] for entry in lanes if
                     entry["drone_encounters"] == 0 and entry["listed_obstacles"] == 0 and
                     not entry["published_airspace"]), None)
    highest = max(obstacles, key=lambda obstacle: (obstacle[2], obstacle[4]), default=None)
    reason = (
        "selected" if selected is not None else
        "published_airspace" if crossed else
        "no_flight_window" if end <= start else
        "obstacle_data_unavailable" if not stamp else
        "obstacle_above_tested_levels" if highest and highest[2] + HEIGHT_BUFFER_FT >= max(LANES_FT_AGL) else
        "tested_levels_in_use"
    )
    return {
        "selected_agl_ft": selected, "lanes": lanes, "obstacle_date": stamp,
        "level_reason": reason,
        "listed_obstacles": len(obstacles) if stamp else None,
        "highest_obstacle_ft": highest[2] if highest else None,
        "highest_obstacle_type": highest[4].lower() if highest else None,
        "obstacle_buffer_ft": HEIGHT_BUFFER_FT,
        "listed_buildings": sum(kind.startswith("BLDG") or "BUILD" in kind for *_, kind in obstacles) if stamp else None,
        "terrain": [{**sample, "estimated_msl_ft": None if selected is None or sample["ground_ft"] is None
                     else round(sample["ground_ft"] + selected)} for sample in terrain],
    }
