"""Read current FAA TFR notices and evaluate their published route/time footprint."""

import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from itertools import pairwise
from time import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from xml.etree import ElementTree

from app.faa_airspace import bounds, intersects_area, overlaps
from app.mission_contracts import AirspaceRestriction
from app.route_weather import fetch_json

FAA = "https://tfr.faa.gov"
NOTICE_ID = re.compile(r"^\d/\d{4}$")
TIMEZONES = {"UTC": 0, "Z": 0, "EST": -5, "EDT": -4, "CST": -6, "CDT": -5}
workers = ThreadPoolExecutor(max_workers=4, thread_name_prefix="breez-faa-notices")
WFS = f"{FAA}/geoserver/TFR/ows?" + urlencode({
    "service": "WFS", "version": "1.1.0", "request": "GetFeature", "typeName": "TFR:V_TFR_LOC",
    "outputFormat": "application/json", "srsname": "EPSG:4326",
    "CQL_FILTER": "STATE IN ('FL','AL','GA')",
})


def parse_feed(rows, shapes):
    if not isinstance(rows, list) or shapes.get("type") != "FeatureCollection":
        raise ValueError("Invalid FAA TFR feed")
    notices = {}
    for row in rows:
        identifier = row.get("notam_id", "")
        if NOTICE_ID.fullmatch(identifier) and row.get("state") in ("FL", "AL", "GA"):
            notices[identifier] = {"id": identifier, "state": row["state"],
                                   "title": str(row.get("description") or identifier)[:200], "polygons": []}
    for feature in shapes["features"]:
        identifier = feature["properties"]["NOTAM_KEY"].split("-")[0]
        if identifier not in notices:
            continue
        geometry = feature.get("geometry") or {}
        if geometry.get("type") not in ("Polygon", "MultiPolygon"):
            continue
        polygons = geometry["coordinates"] if geometry["type"] == "MultiPolygon" else [geometry["coordinates"]]
        for polygon in polygons:
            if polygon and all(len(ring) >= 4 and ring[0][:2] == ring[-1][:2] and
                               all(-90 <= point[0] <= -78 and 23 <= point[1] <= 36 for point in ring)
                               for ring in polygon):
                notices[identifier]["polygons"].append([[point[:2] for point in ring] for ring in polygon])
    return list(notices.values())


@lru_cache(maxsize=2)
def current_notices(_bucket):
    try:
        listing = workers.submit(fetch_json, f"{FAA}/tfrapi/getTfrList")
        geometry = workers.submit(fetch_json, WFS)
        return datetime.now(timezone.utc).isoformat(), parse_feed(listing.result(), geometry.result())
    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError):
        return None, []


def notice_time(value, zone):
    if not value:
        return None
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        offset = TIMEZONES.get(zone)
        if offset is None:
            return None
        parsed = parsed.replace(tzinfo=timezone(timedelta(hours=offset)))
    return parsed.astimezone(timezone.utc)


def parse_notice_window(data):
    root = ElementTree.fromstring(data)
    notam = root.find("./Group/Add/Not")
    if notam is None:
        raise ValueError("FAA detail is missing the NOTAM")
    local = notam.findtext("codeTimeZone")
    expire_zone = notam.findtext("codeExpirationTimeZone") or local
    start = notice_time(notam.findtext("dateEffective"), local)
    end = notice_time(notam.findtext("dateExpire"), expire_zone)
    if start and end and end <= start:
        raise ValueError("FAA notice dates are out of order")
    has_separate_times = any((tag.text or "").strip().lower() == "true" for tag in
                             (*notam.iter("codeDailyOper"), *notam.iter("isTimeSeparate"),
                              *notam.iter("isScheduledTfrArea")))
    return start, end, has_separate_times


@lru_cache(maxsize=128)
def notice_window(identifier, _bucket):
    if not NOTICE_ID.fullmatch(identifier):
        return None, None, True
    url = f"{FAA}/download/detail_{identifier.replace('/', '_')}.xml"
    try:
        request = Request(url, headers={"User-Agent": "Breez/1.0 (+https://breez.skysoft.us/)"})
        with urlopen(request, timeout=4) as response:
            content = response.read(600_001)
        if len(content) > 600_000 or b"<!DOCTYPE" in content.upper():
            raise ValueError("Unexpected FAA notice XML")
        return parse_notice_window(content)
    except (OSError, ValueError, ElementTree.ParseError):
        return None, None, True


def timed_applicability(window, start, end):
    effective, expires, separate_times = window
    if (effective and end < effective) or (expires and start >= expires):
        return "outside_window"
    if separate_times or effective is None or expires is None:
        return "time_unverified"
    return "window_overlap"


def notices_review(points, start, end):
    bucket = int(time() // 300)
    stamp, notices = current_notices(bucket)
    if not stamp:
        return {"status": "unavailable", "observed_at": None, "matches": []}
    box = bounds((point.lon, point.lat) for point in points)
    matches = []
    missing_geometry = 0
    for notice in notices:
        polygons = notice["polygons"]
        if not polygons:
            missing_geometry += notice["state"] == "FL"
            continue
        extent = bounds(point for polygon in polygons for point in polygon[0])
        if not overlaps(box, extent):
            continue
        area = AirspaceRestriction(id=notice["id"], name=notice["title"], kind="restricted",
                                   lower="", upper="", schedule="", polygons=polygons)
        if any(intersects_area(a, b, area) for a, b in pairwise(points)):
            matches.append(notice)
    limited = len(matches) > 6
    matches = matches[:6]
    futures = [workers.submit(notice_window, notice["id"], bucket) for notice in matches]
    output = []
    for notice, future in zip(matches, futures):
        window = future.result()
        output.append({key: notice[key] for key in ("id", "title")} | {
                       "applicability": timed_applicability(window, start, end),
                       "effective": window[0].isoformat() if window[0] else None,
                       "expires": window[1].isoformat() if window[1] else None,
        })
    partial = limited or missing_geometry or any(row["applicability"] == "time_unverified" for row in output)
    return {"status": "partial" if partial else "available", "observed_at": stamp,
            "matches": output, "without_geometry": missing_geometry, "limited": limited}
