from itertools import pairwise
from math import cos, hypot, radians

from app.mission_contracts import Coordinates
from app.route_simulation import distance_miles


def route_samples(points, count):
    segments = [(start, end, distance_miles(start, end)) for start, end in pairwise(points)]
    length = sum(distance for _, _, distance in segments)
    index = 0
    travelled = 0
    for step in range(count):
        fraction = step / (count - 1)
        target = length * fraction
        while index < len(segments) - 1 and travelled + segments[index][2] < target:
            travelled += segments[index][2]
            index += 1
        start, end, distance = segments[index]
        share = (target - travelled) / distance if distance else 0
        yield fraction, Coordinates(lat=start.lat + (end.lat - start.lat) * share,
                                    lon=start.lon + (end.lon - start.lon) * share)


def corridor_distance_nm(lat, lon, points):
    nearest = float("inf")
    scale = cos(radians(lat)) * 60
    for start, end in pairwise(points):
        x, y = (start.lon - lon) * scale, (start.lat - lat) * 60
        dx, dy = (end.lon - start.lon) * scale, (end.lat - start.lat) * 60
        length_squared = dx * dx + dy * dy
        share = min(1, max(0, -(x * dx + y * dy) / length_squared)) if length_squared else 0
        nearest = min(nearest, hypot(x + dx * share, y + dy * share))
    return nearest
