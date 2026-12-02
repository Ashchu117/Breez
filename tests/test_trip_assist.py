from unittest import TestCase
from unittest.mock import patch

from fastapi import Response

from app.concierge import trip_assist
from app.mission_contracts import TripAssistRequest, TripAssistResult, TripIntent
from app.trip_places import TripPlacesRequest, place_suggestions, trip_places


class TripAssistTests(TestCase):
    def test_lovebird_proximity_reply_keeps_destination_and_uses_florida_poly(self):
        region = {"lat": 28.1477, "lon": -81.8488}
        with patch("app.concierge.request_model") as model:
            brand = trip_assist(TripAssistRequest(message="lovebird"), Response())
            previous = brand.model_copy(update={"city": "Winter Haven", "follow_up": "Which city?"})
            for reply in ("closest to me", "near me", "the nearest one", "around me"):
                intent = trip_assist(TripAssistRequest(message=reply, previous=previous), Response())
                self.assertIsNone(intent.city)
                self.assertIsNone(intent.follow_up)
                self.assertEqual(intent.destination, brand.destination)
            model.assert_not_called()
        for keyword in ("Lovebird", "Lovebird Almost Famous Chicken"):
            search = TripPlacesRequest(keyword=keyword, region=region)
            manual = place_suggestions(search, Response()).places
            ai = trip_places(search, Response())
            self.assertEqual(manual, ai)
            self.assertEqual(len(ai), 2)
            self.assertIn("Winter Haven", ai[0].address)
            self.assertIn("Lakeland", ai[1].address)
        winter_haven = trip_places(TripPlacesRequest(keyword="LoveBird", city="Winter Haven", region=region), Response())
        self.assertEqual(len(winter_haven), 1)
        self.assertIn("Winter Haven", winter_haven[0].address)

    def mechanic(self, follow_up=None):
        return TripIntent(destination=None, category="car_repair", city="Lakeland", follow_up=follow_up)

    def test_generic_confirmation_keeps_resolved_category_and_city(self):
        previous = self.mechanic()
        with patch("app.concierge.request_model") as model:
            for message in ("help me find one", "Yes, search for me", "Sure"):
                with self.subTest(message=message):
                    request = TripAssistRequest(message=message, previous=previous)
                    self.assertEqual(trip_assist(request, Response()), previous)
            model.assert_not_called()

    def test_tag_in_destination_uses_category_search(self):
        result = TripAssistResult(destination="amenity:stripclub", category=None, city="Orlando",
                                  follow_up=None, reply_options=[], schedule=None)
        with patch("app.concierge.request_model", return_value=result):
            intent = trip_assist(TripAssistRequest(message="Find that category in Orlando"), Response())
        self.assertEqual(intent.category, "amenity:stripclub")
        self.assertIsNone(intent.destination)

    def test_change_or_unresolved_question_uses_conversation_model(self):
        previous = self.mechanic()
        with patch("app.concierge.request_model", return_value=previous) as model:
            trip_assist(TripAssistRequest(message="Yes, search 33606", previous=previous), Response())
            pending = self.mechanic("Would you like to see general auto repair shops?")
            trip_assist(TripAssistRequest(message="Yes, search for me", previous=pending), Response())
            self.assertEqual(model.call_count, 2)

    def test_named_destination_keeps_scheduled_time(self):
        schedule = {"kind": "pickup", "local_time": "2026-12-02T17:00"}
        result = TripAssistResult(destination="Lakeland Public Library", category=None, city=None,
                                  follow_up=None, reply_options=[], schedule=schedule)
        request = TripAssistRequest(message="Fly to Lakeland Public Library on December 2 at 5pm",
                                    local_now="2026-11-28T14:00")
        with patch("app.concierge.request_model", return_value=result):
            intent = trip_assist(request, Response())
        self.assertEqual(intent.destination, "Lakeland Public Library")
        self.assertEqual(intent.schedule.model_dump(), schedule)
