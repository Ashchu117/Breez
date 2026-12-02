from unittest import TestCase
from unittest.mock import patch
from urllib.error import URLError

from fastapi import HTTPException, Response

from app import air_traffic
from app.florida import florida_polygons
from app.mission_contracts import Coordinates
from app.route_simulation import distance_miles


class AircraftFeedTests(TestCase):
    def setUp(self):
        sectors = patch.object(air_traffic, "regions", {
            center: air_traffic.CachedRegion() for center in air_traffic.FLORIDA_SECTORS
        })
        sectors.start()
        self.addCleanup(sectors.stop)
        self.wall = self.enterContext(patch.object(air_traffic, "time", return_value=1000))
        self.clock = self.enterContext(patch.object(air_traffic, "monotonic", return_value=100))
        self.enterContext(patch.object(air_traffic, "reserve_request", return_value=True))

    def tick(self, seconds):
        self.wall.return_value = 1000 + seconds
        self.clock.return_value = 100 + seconds

    def test_sector_circles_cover_the_bundled_florida_boundary(self):
        centers = [Coordinates(lat=lat, lon=lon) for lat, lon in air_traffic.FLORIDA_SECTORS]
        for polygon in florida_polygons():
            for ring in polygon:
                for lon, lat in ring:
                    point = Coordinates(lat=lat, lon=lon)
                    self.assertLess(min(distance_miles(point, center) for center in centers),
                                    air_traffic.RADIUS_NM * 1.15078)

    def test_merge_keeps_newer_position_from_overlapping_sectors(self):
        records = [
            {"observed_at": 999_000, "aircraft": [{"id": "abc", "position_at": 998_000}]},
            {"observed_at": 1_000_000, "aircraft": [
                {"id": "abc", "position_at": 999_000}, {"id": "def", "position_at": 998_000},
            ]},
        ]
        with patch.object(air_traffic, "read_snapshot", side_effect=records) as fetch:
            response = Response()
            result = air_traffic.air_traffic(response)
            self.assertEqual(result["scope"], "florida")
            self.assertEqual(result["observed_at"], 999_000)
            self.assertFalse(result["delayed"])
            self.assertEqual(result["aircraft"], records[1]["aircraft"])
            self.assertEqual(fetch.call_count, 2)
            self.assertEqual(air_traffic.air_traffic(Response()), result)
            unchanged = air_traffic.air_traffic(Response(), response.headers["etag"])
            self.assertEqual(unchanged.status_code, 304)
            self.assertEqual(unchanged.body, b"")
            weak = air_traffic.air_traffic(Response(), '"other", W/' + response.headers["etag"])
            self.assertEqual(weak.status_code, 304)
            self.assertEqual(fetch.call_count, 2)

    def test_partial_coverage_is_visible_and_expired_snapshot_is_removed(self):
        healthy = {"observed_at": 1_000_000, "aircraft": []}
        with patch.object(air_traffic, "read_snapshot", side_effect=[
            healthy, URLError("temporary outage"), URLError("still offline"),
            URLError("still offline"), URLError("still offline"), URLError("still offline"),
        ]) as fetch:
            result = air_traffic.air_traffic(Response())
            self.assertEqual(len(result["sectors"]), 2)
            self.assertTrue(result["delayed"])
            self.assertIsNone(result["sectors"][1]["observed_at"])
            self.tick(10)
            air_traffic.air_traffic(Response())
            self.assertEqual(fetch.call_count, 2)
            self.tick(421)
            result = air_traffic.air_traffic(Response())
            self.assertEqual(result["sectors"][0]["observed_at"], 1_000_000)
            self.assertTrue(result["sectors"][0]["delayed"])
            self.tick(901)
            with self.assertRaises(HTTPException) as expired:
                air_traffic.air_traffic(Response())
            self.assertEqual(expired.exception.status_code, 503)
