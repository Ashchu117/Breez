"""NWS gridded forecasts at points and times along a simulated route."""

import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from functools import lru_cache
from math import isfinite
from time import time
from urllib.request import Request, urlopen

NWS = "https://api.weather.gov"
GRID = re.compile(r"^[A-Z]{3}/\d{1,3},\d{1,3}$")
DURATION = re.compile(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?")
FIELDS = ("windSpeed", "windGust", "windDirection", "visibility",
          "probabilityOfPrecipitation", "probabilityOfThunder", "weather", "skyCover")
workers = ThreadPoolExecutor(max_workers=6, thread_name_prefix="breez-weather")


def fetch_json(url, *, limit=4_000_000, timeout=4):
    request = Request(url, headers={"Accept": "application/geo+json, application/json",
                                    "User-Agent": "Breez/1.0 (+https://breez.skysoft.us/)"})
    with urlopen(request, timeout=timeout) as response:
        content = response.read(limit + 1)
    if len(content) > limit:
        raise ValueError("Upstream response exceeds size limit")
    return json.loads(content)


@lru_cache(maxsize=256)
def weather_grid(lat, lon, bucket):
    point = fetch_json(f"{NWS}/points/{lat:.2f},{lon:.2f}")["properties"]
    grid = f"{point['gridId']}/{point['gridX']},{point['gridY']}"
    if not GRID.fullmatch(grid):
        raise ValueError("Invalid NWS grid")
    return grid


@lru_cache(maxsize=96)
def grid_forecast(grid, bucket):
    fields = fetch_json(f"{NWS}/gridpoints/{grid}")["properties"]
    return {key: fields.get(key) for key in (*FIELDS, "updateTime", "elevation")}


def value_at(field, instant):
    for item in (field or {}).get("values", []):
        timestamp, separator, duration = item["validTime"].partition("/")
        period = DURATION.fullmatch(duration)
        if not separator or not period:
            continue
        start = datetime.fromisoformat(timestamp)
        days, hours, minutes, seconds = (int(part or 0) for part in period.groups())
        if start <= instant < start + timedelta(days=days, hours=hours, minutes=minutes, seconds=seconds):
            return item["value"]
    return None


def quantity(value, unit, factors):
    if type(value) not in (int, float) or not isfinite(value) or unit not in factors:
        return None
    return round(value * factors[unit], 1)


def forecast_sample(fraction, point, instant):
    report = {"fraction": fraction, "at": instant.isoformat(), "ground_ft": None}
    try:
        grid = weather_grid(round(point.lat, 2), round(point.lon, 2), int(time() // 86_400))
        forecast = grid_forecast(grid, int(time() // 1200))
        elevation = forecast.get("elevation") or {}
        report["ground_ft"] = quantity(elevation.get("value"), elevation.get("unitCode"), {"wmoUnit:m": 3.28084})
        report["issued_at"] = forecast["updateTime"]
        values = {key: value_at(forecast.get(key), instant) for key in FIELDS}
        kinds = values["weather"]
        weather_kinds = {item.get("weather") for item in kinds} if isinstance(kinds, list) else set()
        report.update({
            "wind_mph": quantity(values["windSpeed"], (forecast["windSpeed"] or {}).get("uom"),
                                 {"wmoUnit:km_h-1": .621371, "wmoUnit:m_s-1": 2.23694}),
            "gust_mph": quantity(values["windGust"], (forecast["windGust"] or {}).get("uom"),
                                 {"wmoUnit:km_h-1": .621371, "wmoUnit:m_s-1": 2.23694}),
            "wind_degrees": values["windDirection"],
            "visibility_mi": quantity(values["visibility"], (forecast["visibility"] or {}).get("uom"),
                                      {"wmoUnit:m": .000621371, "wmoUnit:km": .621371}),
            "precipitation_pct": values["probabilityOfPrecipitation"],
            "thunder_pct": values["probabilityOfThunder"],
            "thunder_mentioned": any(item.get("weather") == "thunderstorms" for item in kinds)
            if isinstance(kinds, list) else None,
        })
        report["condition"] = condition(report, values["skyCover"], weather_kinds)
        report["available"] = any(report[key] is not None for key in
                                  ("wind_mph", "visibility_mi", "precipitation_pct", "thunder_mentioned"))
        return report
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
        return {**report, "available": False, "condition": "unknown"}


def condition(sample, sky_cover, weather_kinds):
    if sample["thunder_mentioned"] or (sample["thunder_pct"] or 0) >= 20:
        return "thunder"
    if weather_kinds.intersection({"rain", "rain_showers", "drizzle"}) or (sample["precipitation_pct"] or 0) >= 30:
        return "rain"
    if sample["visibility_mi"] is not None and sample["visibility_mi"] < 3:
        return "low_visibility"
    if sky_cover is not None:
        return "cloudy" if sky_cover >= 55 else "clear"
    return "dry" if sample["precipitation_pct"] is not None else "unknown"


def weather_overview(samples):
    conditions = [sample.get("condition", "unknown") for sample in samples]
    known = [kind for kind in conditions if kind != "unknown"]
    if not known:
        return "A forecast is unavailable for this route and time."
    wet = {"rain", "thunder"}
    wet_indices = [i for i, kind in enumerate(conditions) if kind in wet]
    if not wet_indices:
        description = "The forecast looks mostly dry."
    elif len(wet_indices) == len(conditions):
        description = "Wet weather is possible throughout the trip."
    else:
        first = wet_indices[0]
        where = "near the start" if first == 0 else "near the end" if first >= len(conditions) - 2 else "partway through the trip"
        description = f"Rain is possible {where}."
        if conditions[-1] in {"clear", "cloudy", "dry"}:
            description += " It looks drier toward the end."
    if "thunder" in known:
        description += " Watch for thunderstorms."
    if "low_visibility" in known:
        description += " Visibility may drop in some areas."
    if len(known) < len(conditions):
        description += " Forecast coverage is incomplete."
    return description


def route_weather(samples, start, end):
    futures = [workers.submit(forecast_sample, fraction, point, start + (end - start) * fraction)
               for fraction, point in samples]
    data = [future.result() for future in futures]
    available = sum(sample["available"] for sample in data)
    return {"status": "complete" if available == len(data) else "partial" if available else "unavailable",
            "samples": data, "overview": weather_overview(data)}
