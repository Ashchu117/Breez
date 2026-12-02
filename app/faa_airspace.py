"""Published FAA areas used for horizontal overlap screening."""

import gzip
import json
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, Response

from app.florida import inside_ring
from app.mission_contracts import AirspaceRestriction, Coordinates


SNAPSHOT = Path(__file__).parent / "data" / "faa-airspace.json.gz"
router = APIRouter(prefix="/api")


def bounds(points):
    lons, lats = zip(*points)
    return min(lons), min(lats), max(lons), max(lats)


def overlaps(first, second):
    return (
        first[0] <= second[2] and first[2] >= second[0]
        and first[1] <= second[3] and first[3] >= second[1]
    )


def load_airspace():
    return read_airspace(SNAPSHOT.stat().st_mtime_ns)


@lru_cache(maxsize=1)
def read_airspace(_snapshot_version):
    with gzip.open(SNAPSHOT, "rt", encoding="utf-8") as source:
        content = json.load(source)
    areas = []
    for item in content["areas"]:
        area = AirspaceRestriction.model_validate(item)
        extent = bounds(point for polygon in area.polygons for point in polygon[0])
        areas.append((extent, area))
    return content["retrieved_at"], areas


def segments_intersect(a, b, c, d):
    if not overlaps(bounds((a, b)), bounds((c, d))):
        return False

    def side(p, q, r):
        area = (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
        return 1 if area > 1e-12 else -1 if area < -1e-12 else 0

    return side(a, b, c) * side(a, b, d) <= 0 and side(c, d, a) * side(c, d, b) <= 0


def intersects_area(start: Coordinates, end: Coordinates, area: AirspaceRestriction) -> bool:
    a = (start.lon, start.lat)
    b = (end.lon, end.lat)
    for outer, *holes in area.polygons:
        for point in (start, end):
            if inside_ring(point, outer) and not any(inside_ring(point, hole) for hole in holes):
                return True
        for ring in (outer, *holes):
            if any(segments_intersect(a, b, c, d) for c, d in zip(ring, ring[1:])):
                return True
    return False


def nearby_airspace(points, margin=0.05):
    west, south, east, north = bounds((point.lon, point.lat) for point in points)
    return airspace_in_extent((west - margin, south - margin, east + margin, north + margin))


def airspace_in_extent(viewport):
    retrieved_at, areas = load_airspace()
    return retrieved_at, [area for extent, area in areas if overlaps(viewport, extent)]


def overview_ring(ring):
    points = [ring[0]]
    for point in ring[1:-1]:
        previous = points[-1]
        if abs(previous[0] - point[0]) + abs(previous[1] - point[1]) >= .003:
            points.append(point)
    return [*points, ring[-1]] if len(points) >= 3 else ring


@lru_cache(maxsize=1)
def overview_bytes(version):
    _, areas = read_airspace(version)
    return json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"name": area.name}, "geometry": {
            "type": "MultiPolygon", "coordinates": [
                [overview_ring(ring) for ring in polygon] for polygon in area.polygons
            ],
        }} for _, area in areas
    ]}, separators=(",", ":")).encode()


@router.get("/airspace-map")
def airspace_map():
    return Response(overview_bytes(SNAPSHOT.stat().st_mtime_ns), media_type="application/geo+json",
                    headers={"Cache-Control": "public, max-age=3600"})
