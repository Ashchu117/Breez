from contextlib import closing
from sqlite3 import connect
from unittest import TestCase

from fastapi import Response
from pydantic import ValidationError

from app.local_places import bundled_index, search_category, search_index
from app.trip_places import TripPlacesRequest, place_suggestions


DEERFIELD = (26.312, -80.093)
LAKELAND = (28.047, -81.95)
CATEGORIES = ("arcade", "beach", "movie theater", "coffee", "bowling", "park", "auto repair")


class TripPlaceTests(TestCase):
    def test_index_schema(self):
        _, path = bundled_index()
        with closing(connect(path)) as db:
            schema = dict(db.execute("SELECT name, sql FROM sqlite_master"))
            self.assertIn("unicode61 remove_diacritics 2", schema["places_fts"])
            self.assertIn("tokenize='trigram'", schema["places_trigram"])
            self.assertGreater(db.execute("SELECT count(*) FROM places").fetchone()[0], 500_000)

    def test_nearby_categories_use_both_origins(self):
        for origin in (DEERFIELD, LAKELAND):
            for category in CATEGORIES:
                with self.subTest(origin=origin, category=category):
                    self.assertTrue(search_index(None, category, *origin))
        closest = search_index("natural:beach", None, *DEERFIELD)[0]
        self.assertIn("Deerfield Beach", closest.address)
        self.assertLess(abs(closest.lon - DEERFIELD[1]), 0.025)

    def test_explicit_city_results_and_coverage_gaps(self):
        for category in CATEGORIES:
            for city, origin, empty in (
                ("Deerfield Beach", DEERFIELD, "bowling"),
                ("Lakeland", LAKELAND, "beach"),
            ):
                with self.subTest(city=city, category=category):
                    matches = search_index(None, category, *origin, city)
                    self.assertEqual(bool(matches), category != empty)
        self.assertEqual(search_index(None, "Universal Studios", *DEERFIELD, "Deerfield Beach"), [])

    def test_typos_and_partials(self):
        for typo, category in (("arcde", "arcade"), ("movi theater", "movie theater")):
            for origin in (DEERFIELD, LAKELAND):
                self.assertEqual(search_category(typo, fuzzy=True), category)
                self.assertEqual(search_index(None, typo, *origin), search_index(None, category, *origin))
        for origin in (DEERFIELD, LAKELAND):
            results = search_index(None, "dave and buster", *origin)
            self.assertTrue(results)
            self.assertTrue(all("buster" in place.name.lower() for place in results))
        self.assertEqual(search_index(None, "dave and buster", *LAKELAND, "Lakeland"), [])
        self.assertEqual(search_index(None, "Quie Waters Park", *DEERFIELD)[0].name, "Quiet Waters Park")

    def test_named_landmarks_and_city(self):
        for origin in (DEERFIELD, LAKELAND):
            with self.subTest(origin=origin):
                park = search_index(None, "Universal Studios", *origin)
                self.assertEqual([p.name for p in park], ["Universal Studios Florida"])
                self.assertIn("Orlando", park[0].address)
                self.assertEqual(search_index(None, "Quiet Waters Park", *origin)[0].name, "Quiet Waters Park")
                self.assertEqual(search_index(None, "Delray Beach", *origin)[0].name, "Delray Beach")
                i = search_index("movie_theater", "IMAX", *origin)
                self.assertTrue(i)
                self.assertTrue(all("imax" in p.name.lower() for p in i))

    def test_category_miss_disables_external_fallback(self):
        payload = TripPlacesRequest(keyword="beach in Lakeland", region={"lat": LAKELAND[0], "lon": LAKELAND[1]})
        result = place_suggestions(payload, Response())
        self.assertEqual(result.places, [])
        self.assertFalse(result.allow_fallback)

    def test_explicit_input_and_named_miss(self):
        payload = TripPlacesRequest(keyword="NobodyCanFindThisVenueZZZ",
                                   region={"lat": LAKELAND[0], "lon": LAKELAND[1]})
        result = place_suggestions(payload, Response())
        self.assertEqual(result.places, [])
        self.assertTrue(result.allow_fallback)
        with self.assertRaises(ValidationError):
            TripPlacesRequest(category="shop:video_games&include=airport", region={"lat": 28, "lon": -82})

    def test_lakeland_mini_golf_indexes_the_verified_venue_category(self):
        results = search_index(None, "mini golf", *LAKELAND, "Lakeland")
        self.assertEqual(results[0].name, "Family Fun Center")
