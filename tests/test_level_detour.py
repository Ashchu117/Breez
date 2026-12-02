from datetime import datetime, timedelta, timezone
from math import ceil
from unittest import TestCase
from unittest.mock import patch

from app.level_detour import find_level_detour
from app.mission_contracts import Coordinates
from app.route_altitude import altitude_review


class LevelDetourTests(TestCase):
    start = datetime(2026, 12, 2, 2, 13, tzinfo=timezone.utc)
    points = [Coordinates(lat=28.1477054, lon=-81.8487852), Coordinates(lat=28.387403, lon=-81.49897)]

    def test_disney_detour_keeps_the_endpoints_and_has_a_tested_level(self):
        weather = {"samples": []}
        end = self.start + timedelta(minutes=41)
        self.assertIsNone(altitude_review(self.points, self.start, end, weather)["selected_agl_ft"])
        detour = find_level_detour(self.points, self.start, end)
        self.assertIsNotNone(detour)
        self.assertEqual([detour.points[0], detour.points[-1]], self.points)
        self.assertGreater(len(detour.points), 2)
        self.assertFalse(detour.findings)
        finish = self.start + timedelta(minutes=ceil(detour.eta_minutes))
        self.assertIsNotNone(altitude_review(detour.points, self.start, finish, weather)["selected_agl_ft"])

    def test_detour_uses_selected_drone_speed(self):
        detour = find_level_detour(
            self.points, self.start, self.start + timedelta(minutes=25), drone_model="hawk",
        )
        self.assertIsNotNone(detour)
        self.assertEqual(detour.assumed_speed_mph, 65)
        self.assertAlmostEqual(detour.eta_minutes, detour.distance_miles / 65 * 60)

    def test_no_suitable_path_returns_no_detour(self):
        with patch("app.level_detour.find_detour", return_value=None):
            self.assertIsNone(find_level_detour(self.points, self.start, self.start + timedelta(minutes=41)))
