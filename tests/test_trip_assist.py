from unittest import TestCase
from unittest.mock import patch

from fastapi import Response

from app.concierge import trip_assist
from app.mission_contracts import TripAssistRequest, TripAssistResult, TripIntent


class TripAssistTests(TestCase):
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

    def test_imax_query_searches_nearby_even_if_model_asks_for_city(self):
        result = TripAssistResult(destination=None, category="amenity:cinema", city=None,
                                  follow_up="Which Florida city should I search in?", reply_options=[], schedule=None)
        with patch("app.concierge.request_model", return_value=result):
            intent = trip_assist(TripAssistRequest(message="imax theater at 5pm"), Response())
        self.assertEqual(intent.destination, "IMAX")
        self.assertEqual(intent.category, "amenity:cinema")
        self.assertIsNone(intent.city)
        self.assertIsNone(intent.follow_up)

    def test_trip_keeps_schedule_for_imax(self):
        schedule = {"kind": "dropoff", "local_time": "2026-11-28T17:00"}
        result = TripAssistResult(destination=None, category="amenity:cinema", city=None,
                                  follow_up=None, reply_options=[], schedule=schedule)
        request = TripAssistRequest(message="imax theater at 5pm", local_now="2026-11-28T14:00")
        with patch("app.concierge.request_model", return_value=result) as model:
            intent = trip_assist(request, Response())

        self.assertEqual(intent.schedule.model_dump(), schedule)
        self.assertIn(b"2026-11-28T14:00", model.call_args.args[0])

    def test_property_search_offers_mapped_places_in_same_city(self):
        result = TripAssistResult(destination=None, category=None, city="Delray",
                                  follow_up=None, reply_options=[], schedule=None)
        with patch("app.concierge.request_model", return_value=result) as model:
            request = TripAssistRequest(message="Find beachfront properties for sale in Delray")
            intent = trip_assist(request, Response())
            self.assertIn("property listings", intent.follow_up)
            self.assertEqual(intent.reply_options, ["Find a hotel", "Find a public beach"])
            request = TripAssistRequest(message="Find a public beach", previous=intent)
            destination = trip_assist(request, Response())
            self.assertEqual(model.call_count, 1)
            self.assertLess(len(model.call_args.args[0]), model.call_args.kwargs["max_request_bytes"])
        self.assertIsNone(destination.follow_up)
        self.assertEqual(destination.city, "Delray Beach")
        self.assertEqual(destination.category, "natural:beach")
