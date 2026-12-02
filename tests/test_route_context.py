from datetime import datetime, timedelta, timezone
from unittest import TestCase
from unittest.mock import patch

from app.mission_contracts import Coordinates
from app.route_context import RouteContextRequest, aircraft_review, route_samples


class RouteContextTests(TestCase):
    now = datetime(2026, 12, 1, 18, tzinfo=timezone.utc)
    points = [Coordinates(lat=28.05, lon=-82), Coordinates(lat=28.05, lon=-81.88)]

    def route(self, pickup=None):
        return RouteContextRequest(points=self.points, pickup=pickup,
                                   dropoff=pickup + timedelta(minutes=15) if pickup else None)

    def test_screen_reports_position_proximity_without_predicting_future_traffic(self):
        stamp = self.now.timestamp() * 1000
        plane = {"latitude": 28.05, "longitude": -81.93, "on_ground": False,
                 "position_at": stamp, "altitude_ft": 800}
        feed = {
            "observed_at": stamp, "aircraft": [plane, {**plane, "on_ground": True},
                {**plane, "latitude": 29}, {**plane, "position_at": stamp - 155_000}],
            "sectors": [{"observed_at": stamp, "center": {"lat": 28, "lon": -82}, "radius_nm": 250}],
        }
        with patch("app.route_context.florida_traffic", return_value=feed):
            result = aircraft_review(self.route(self.now), self.now)
            self.assertEqual(result["status"], "complete")
            self.assertEqual(result["contacts"], [{"distance_nm": 0.0, "altitude_ft": 800}])
            future = aircraft_review(self.route(self.now + timedelta(hours=2)), self.now)
            self.assertEqual(future["status"], "future_snapshot_only")
            self.assertEqual(future["contacts"], [])
            stale = aircraft_review(self.route(), self.now + timedelta(minutes=5))
            self.assertEqual(stale["status"], "stale")

    def test_route_sample_spans_bends_by_distance(self):
        points = [*self.points, Coordinates(lat=28.05, lon=-81.4)]
        samples = list(route_samples(points, 3))
        self.assertEqual(samples[0][1], points[0])
        self.assertAlmostEqual(samples[1][1].lon, -81.7)
        self.assertAlmostEqual(samples[-1][1].lon, points[-1].lon)
