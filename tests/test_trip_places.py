from unittest import TestCase
from unittest.mock import patch

from fastapi import Response
from pydantic import ValidationError

from app.local_places import search_index
from app.trip_places import TripPlacesRequest, trip_places


class TripCategoryTests(TestCase):
    def test_nearby_location_uses_the_selected_start_without_a_half_degree_rounding(self):
        payload = TripPlacesRequest(category="beach", city=None, region={"lat": 26.312, "lon": -80.093})
        with patch("app.trip_places.search_index", return_value=[]) as lookup:
            trip_places(payload, Response())
        lookup.assert_called_once_with("beach", None, 26.312, -80.093, [])

    def test_filter_syntax_rejects_extra_parameters(self):
        with self.assertRaises(ValidationError):
            TripPlacesRequest(category="shop:video_games&include=airport", city=None,
                              region={"lat": 28, "lon": -82})

    def test_imax_qualifier_preserves_exact_matches(self):
        results = search_index("amenity:cinema", "IMAX", 26.15, -80.14, [])
        self.assertTrue(any("autonation" in place.name.casefold() for place in results))
        self.assertTrue(all("imax" in place.name.casefold().split() for place in results))

    def test_nearby_beach_access_works_outside_delray(self):
        second = search_index("natural:beach", None, 26.312, -80.093, [])
        self.assertIn("Deerfield Beach", second[0].address)
        self.assertLess(abs(second[0].lon + 80.093), 0.025)

    def test_explicit_city_uses_polygons(self):
        polygon = [[[-80.1, 26.4], [-80.05, 26.4], [-80.05, 26.5], [-80.1, 26.5], [-80.1, 26.4]]]
        with patch("app.trip_places.city_polygons", return_value=[polygon]) as cities:
            results = trip_places(
                TripPlacesRequest(category="natural:beach", city="Delray", region={"lat": 26.31, "lon": -80.1}),
                Response(),
            )
        self.assertEqual(cities.call_args.args[0], "Delray Beach")
        self.assertTrue(any("Atlantic Dunes" in place.name for place in results))

    def test_unverified_amusement_park_is_not_a_named_fallback(self):
        results = search_index(None, "Universal Studios and Islands of Adventure", 26.35, -80.1, [])
        self.assertEqual(results, [])
