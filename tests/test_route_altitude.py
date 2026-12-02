from datetime import datetime, timedelta, timezone
from unittest import TestCase
from unittest.mock import patch

from app.drone_traffic import fleet
from app.mission_contracts import AirspaceRestriction, Coordinates
from app.route_altitude import altitude_review, close_pass, vertical_overlap


class RouteAltitudeTests(TestCase):
    def test_fleet_count_and_unique_ids(self):
        self.assertEqual(len(fleet()), 160)
        self.assertEqual(len({drone["id"] for drone in fleet()}), 160)

    def test_crossing_is_detected_between_endpoint_observations(self):
        start = Coordinates(lat=28, lon=-82.01)
        end = Coordinates(lat=28, lon=-81.99)
        drone = {"start": {"lat": 27.99, "lon": -82}, "end": {"lat": 28.01, "lon": -82},
                 "period_seconds": 200, "phase_seconds": 0}
        self.assertTrue(close_pass(start, end, 0, 100, drone))
        self.assertFalse(close_pass(start, end, 50, 150, drone))

    def test_lane_selection_skips_drone_conflicts_and_listed_buildings(self):
        now = datetime(2026, 12, 1, 18, tzinfo=timezone.utc)
        points = [Coordinates(lat=28, lon=-82), Coordinates(lat=28.01, lon=-82)]
        weather = {"samples": [{"fraction": 0, "ground_ft": 52}, {"fraction": 1, "ground_ft": None}]}
        with (patch("app.route_altitude.encounter_lanes", return_value={225: {"SIM-123"}}),
              patch("app.route_altitude.nearby_obstacles", return_value=("2026-11-29", [
                  (28, -82, 125, 177, "BLDG"),
              ])), patch("app.route_altitude.nearby_airspace", return_value=("", []))):
            result = altitude_review(points, now, now + timedelta(minutes=15), weather)
        self.assertEqual(result["selected_agl_ft"], 300)
        self.assertEqual(result["terrain"][0]["estimated_msl_ft"], 352)
        self.assertIsNone(result["terrain"][1]["estimated_msl_ft"])
        self.assertEqual(result["listed_buildings"], 1)

    def test_vertical_bounds_keep_different_datums_explicit(self):
        zone = AirspaceRestriction(id="test", name="Test", kind="restricted", lower="500 FT MSL",
                                   upper="1000 FT MSL", schedule="", polygons=[[[(-82, 28)]]])
        self.assertEqual(vertical_overlap(zone, 225, []), "unknown")
        self.assertEqual(vertical_overlap(zone, 225, [50, 80]), "outside_sampled_band")
        self.assertEqual(vertical_overlap(zone, 225, [350, 380]), "possible_overlap")
        zone.lower, zone.upper = "Surface", "400' AGL"
        self.assertEqual(vertical_overlap(zone, 225, []), "possible_overlap")

    def test_disney_route_reports_the_obstacle_instead_of_a_missing_level(self):
        start = datetime(2026, 12, 2, 2, 13, tzinfo=timezone.utc)
        points = [Coordinates(lat=28.1477054, lon=-81.8487852), Coordinates(lat=28.387403, lon=-81.49897)]
        report = altitude_review(points, start, start + timedelta(minutes=41), {"samples": []})
        self.assertIsNone(report["selected_agl_ft"])
        self.assertEqual(report["level_reason"], "obstacle_above_tested_levels")
        self.assertEqual(report["highest_obstacle_ft"], 400)
        self.assertEqual(report["highest_obstacle_type"], "balloon")
