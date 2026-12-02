import json
from collections import OrderedDict
from math import ceil
from unittest import TestCase
from unittest.mock import patch

from fastapi import HTTPException, Response

from app.concierge import route_briefing
from app.mission_contracts import BriefingRequest, RouteBriefing
from app.route_context import RouteContextRequest, remember_briefing_facts
from app.route_simulation import alternative_route


class RouteBriefingTests(TestCase):
    def request(self, candidate, origin=(28.18, -81.82), destination=(26.32, -80.09)):
        return BriefingRequest(
            origin={"lat": origin[0], "lon": origin[1]},
            destination={"lat": destination[0], "lon": destination[1]},
            confirmed=True,
            candidate=candidate,
        )

    def test_briefing_sends_computed_facts_without_coordinates(self):
        with patch("app.concierge.request_model", return_value=RouteBriefing(explanation="The route overlaps listed airspace.")) as provider:
            for candidate, expected in (("direct", "blocked"), ("detour", "no_listed_overlap")):
                with self.subTest(candidate=candidate):
                    response = Response()
                    request = self.request(candidate).model_copy(update={"drone_model": "hawk"})
                    result = route_briefing(request, response)
                    self.assertTrue(result.explanation)
                    self.assertEqual(response.headers["Cache-Control"], "no-store")
                    prompt = json.loads(provider.call_args.args[0])["messages"][-1]["content"]
                    facts = json.loads(prompt)
                    self.assertEqual(facts["status"], expected)
                    self.assertEqual(facts["drone_model"], "Hawk")
                    self.assertEqual(facts["assumed_speed_mph"], 65)
                    self.assertNotIn("28.18", prompt)
                    self.assertNotIn("-80.09", prompt)
                    if candidate == "direct":
                        self.assertTrue(facts["overlapping_areas"])
                        self.assertIsNone(facts["eta_display"])
                    else:
                        self.assertEqual(facts["direct_status"], "blocked")
                        hours, minutes = divmod(ceil(alternative_route(request).distance_miles * 60 / 65), 60)
                        self.assertEqual(facts["eta_display"], f"{hours} hr" + (f" {minutes} min" if minutes else ""))

    def test_briefing_uses_the_computed_simulated_lane(self):
        from datetime import datetime, timezone

        request = self.request("direct", (28.1487, -81.848), (28.054, -81.96))
        request.pickup = datetime(2026, 12, 3, 9, tzinfo=timezone.utc)
        with (
            patch("app.concierge.altitude_review", return_value={"selected_agl_ft": 225, "lanes": [
                {"agl_ft": 150, "drone_encounters": 2}, {"agl_ft": 225, "drone_encounters": 0},
            ]}) as assessment,
            patch("app.concierge.request_model", return_value=RouteBriefing(explanation="A demo lane was selected.")) as provider,
        ):
            route_briefing(request, Response())
        assessment.assert_called_once()
        prompt = json.loads(provider.call_args.args[0])["messages"][-1]["content"]
        self.assertEqual(json.loads(prompt)["flight_level_feet_above_ground"], 225)
        self.assertTrue(json.loads(prompt)["other_levels_with_simulated_traffic"])

    def test_missing_detour_never_calls_provider(self):
        request = self.request("detour", (28.61222, -80.80755), (28.3186, -80.6094))
        with patch("app.concierge.request_model") as provider:
            with self.assertRaises(HTTPException) as error:
                route_briefing(request, Response())
        self.assertEqual(error.exception.status_code, 409)
        provider.assert_not_called()

    def test_briefing_explains_the_same_evidence_as_the_review_screen(self):
        request = BriefingRequest(
            origin={"lat": 28.1477054, "lon": -81.8487852}, destination={"lat": 28.387403, "lon": -81.49897},
            confirmed=True, candidate="direct", pickup="2026-12-02T02:13:00Z", dropoff="2026-12-02T02:54:00Z",
        )
        review = RouteContextRequest(points=[request.origin, request.destination], pickup=request.pickup, dropoff=request.dropoff)
        report = {
            "altitude": {"selected_agl_ft": None, "level_reason": "obstacle_above_tested_levels",
                         "highest_obstacle_ft": 400, "highest_obstacle_type": "balloon",
                         "obstacle_buffer_ft": 50, "lanes": []},
            "aircraft": {"status": "partial", "fresh_sectors": 1, "total_sectors": 2, "contact_count": 2},
            "simulated": {"nearby": 3, "overlap_paths": [[[-82, 28], [-81, 29]]]},
            "notices": {"status": "available", "matches": [{"applicability": "window_overlap"}]},
            "weather": {"overview": "Rain is possible partway through the trip."},
        }
        with (
            patch("app.route_context.briefing_cache", OrderedDict()),
            patch("app.concierge.altitude_review") as recheck,
            patch("app.concierge.request_model", return_value=RouteBriefing(explanation="A balloon is near the path.")) as provider,
        ):
            remember_briefing_facts(review, report)
            route_briefing(request, Response())
        recheck.assert_not_called()
        facts = json.loads(json.loads(provider.call_args.args[0])["messages"][-1]["content"])
        self.assertEqual(facts["highest_listed_obstacle_feet_above_ground"], 400)
        self.assertEqual(facts["real_aircraft_reports"]["coverage"], "partial")
        self.assertEqual(facts["simulated_path_crossings"], 1)
        self.assertEqual(facts["temporary_faa_notices"]["overlap_trip_window"], 1)
        self.assertIn("Rain", facts["forecast"])
