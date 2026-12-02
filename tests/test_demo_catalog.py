import json
from unittest import TestCase

from app.concierge import FOOD_MENU, SYSTEM, ExtractedMission, provider_body
from app.faa_airspace import airspace_map


class DemoCatalogTests(TestCase):
    def test_shared_menu_has_three_distinct_named_items_per_chain(self):
        for chain, items in FOOD_MENU.items():
            with self.subTest(chain=chain):
                self.assertEqual(len(items), 3)
                self.assertEqual(len({item["name"] for item in items}), 3)
                for item in items:
                    self.assertIn(item["name"], SYSTEM)
                    self.assertTrue(item["description"])
                    self.assertTrue(item["options"])
        self.assertLess(len(provider_body("Two Baconators", ExtractedMission, SYSTEM, "breez_delivery")), 3400)

    def test_faa_map_keeps_the_statewide_snapshot_available(self):
        features = json.loads(airspace_map().body)["features"]
        longitudes = [lon for feature in features for polygon in feature["geometry"]["coordinates"]
                      for ring in polygon for lon, _ in ring]
        self.assertLess(min(longitudes), -86)
        self.assertGreater(max(longitudes), -81)
        self.assertGreater(len(features), 20)
