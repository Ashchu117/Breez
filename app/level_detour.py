"""Bounded detour search for a simulated route with no suitable flight level."""

from datetime import timedelta
from math import ceil, cos, floor, radians

from app.drone_traffic import LANES_FT_AGL, fleet
from app.faa_airspace import airspace_in_extent, intersects_area
from app.route_altitude import CELL, HEIGHT_BUFFER_FT, OBSTACLE_MARGIN_NM, altitude_review, obstacle_index
from app.route_grid import find_detour, route_grid_bounds
from app.route_simulation import distance_miles, screen_route


def obstacle_box(lat, lon):
    dy = OBSTACLE_MARGIN_NM / 60
    dx = dy / cos(radians(lat))
    return rectangle(lon - dx, lat - dy, lon + dx, lat + dy)


def rectangle(west, south, east, north):
    return [(west, south), (east, south), (east, north), (west, north), (west, south)]


def find_level_detour(points, start, end, *, drone_model="basic", arrive_by=False):
    if end <= start:
        return None
    origin, destination = points[0], points[-1]
    extent = route_grid_bounds(origin, destination)
    west, south, east, north = extent
    _, areas = airspace_in_extent(extent)
    _, cells = obstacle_index()
    obstacles = [
        (lat, lon, height) for y in range(floor((south - .003) * CELL), floor((north + .003) * CELL) + 1)
        for x in range(floor((west - .003) * CELL), floor((east + .003) * CELL) + 1)
        for lat, lon, height, _, _ in cells.get((y, x), ())
        if south - .003 <= lat <= north + .003 and west - .003 <= lon <= east + .003
    ]

    def search(level, avoid_drones=False):
        boxes = [obstacle_box(lat, lon) for lat, lon, height in obstacles if height + HEIGHT_BUFFER_FT >= level]
        if avoid_drones:
            for drone in fleet():
                if drone["altitude_agl_ft"] != level:
                    continue
                a, b = drone["start"], drone["end"]
                if not (west - .003 <= a["lon"] <= east + .003 and south - .003 <= a["lat"] <= north + .003):
                    continue
                boxes.append(rectangle(min(a["lon"], b["lon"]) - .003, min(a["lat"], b["lat"]) - .003,
                                       max(a["lon"], b["lon"]) + .003, max(a["lat"], b["lat"]) + .003))

        def can_connect(a, b):
            if any(intersects_area(a, b, area) for area in areas):
                return False
            # Keep endpoint connectors outside the same conservative boxes as the grid.
            return not any(any(ring[0][0] <= point.lon <= ring[2][0] and
                               ring[0][1] <= point.lat <= ring[2][1] for point in (a, b))
                           for ring in boxes)

        return find_detour(origin, destination, extent, areas, distance_miles, can_connect, obstacle_polygons=boxes)

    highest = max(LANES_FT_AGL)
    # Try the least restrictive obstacle mask first. If timing still rules out
    # every level, try keeping away from the simulated traffic on each level.
    for level, avoid_drones in [(highest, False), *((level, True) for level in reversed(LANES_FT_AGL))]:
        candidate = search(level, avoid_drones)
        if candidate is None or candidate == points:
            if candidate is None and not avoid_drones:
                return None
            continue
        result = screen_route(candidate, drone_model)
        if result.eta_minutes is None:
            continue
        duration = timedelta(minutes=ceil(result.eta_minutes))
        pickup, dropoff = (end - duration, end) if arrive_by else (start, start + duration)
        if altitude_review(result.points, pickup, dropoff, {"samples": []})["selected_agl_ft"] is not None:
            return result
    return None
