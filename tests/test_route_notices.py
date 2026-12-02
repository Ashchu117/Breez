from datetime import datetime, timedelta, timezone
from unittest import TestCase
from unittest.mock import patch

from app.mission_contracts import Coordinates
from app.route_notices import notices_review, parse_feed, parse_notice_window, timed_applicability


class RouteNoticeTests(TestCase):
    def test_parses_local_dates_and_keeps_separate_schedules_unverified(self):
        xml = b"""<XNOTAM-Update><Group><Add><Not>
          <dateEffective>2026-12-03T08:00:00</dateEffective><codeTimeZone>EST</codeTimeZone>
          <dateExpire>2026-12-03T11:00:00</dateExpire><codeExpirationTimeZone>EST</codeExpirationTimeZone>
          <codeDailyOper>false</codeDailyOper>
        </Not></Add></Group></XNOTAM-Update>"""
        window = parse_notice_window(xml)
        start = datetime(2026, 12, 3, 13, tzinfo=timezone.utc)
        self.assertEqual(window, (start, start + timedelta(hours=3), False))
        self.assertEqual(timed_applicability(window, start, start), "window_overlap")
        self.assertEqual(timed_applicability(window, start - timedelta(hours=2), start - timedelta(hours=1)),
                         "outside_window")
        self.assertEqual(timed_applicability(parse_notice_window(xml.replace(b"false", b"true")), start, start),
                         "time_unverified")

    def test_join_checks_only_notices_with_intersecting_geometry(self):
        rows = [{"notam_id": "6/0067", "state": "FL", "description": "Test"},
                {"notam_id": "6/0068", "state": "FL", "description": "Geometry missing"}]
        geojson = {"type": "FeatureCollection", "features": [
            {"properties": {"NOTAM_KEY": "6/0067-1-FDC-F"}, "geometry": {"type": "Polygon", "coordinates": [
                [[-82.1, 28], [-81.99, 28], [-81.99, 28.1], [-82.1, 28.1], [-82.1, 28]],
            ]}},
        ]}
        feed = parse_feed(rows, geojson)
        start = datetime(2026, 12, 3, 13, tzinfo=timezone.utc)
        end = start + timedelta(hours=1)
        points = [Coordinates(lat=28.05, lon=-82.2), Coordinates(lat=28.05, lon=-81.9)]
        with (patch("app.route_notices.current_notices", return_value=(start.isoformat(), feed)),
              patch("app.route_notices.notice_window", return_value=(start, end, False))):
            report = notices_review(points, start, end)
        self.assertEqual(report["status"], "partial")
        self.assertEqual(report["without_geometry"], 1)
        self.assertEqual([(item["id"], item["applicability"]) for item in report["matches"]],
                         [("6/0067", "window_overlap")])
