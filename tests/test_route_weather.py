from datetime import datetime, timezone
from unittest import TestCase
from unittest.mock import patch

from app.mission_contracts import Coordinates
from app.route_weather import FIELDS, forecast_sample, value_at, weather_overview


class RouteWeatherTests(TestCase):
    def test_overview_uses_sequence_of_conditions_and_marks_forecast_gaps(self):
        result = weather_overview([{"condition": kind} for kind in ("clear", "unknown", "rain", "cloudy", "clear")])
        self.assertIn("partway through", result)
        self.assertIn("drier toward the end", result)
        self.assertIn("coverage is incomplete", result)

    def test_sample_uses_forecast_period_and_preserves_missing_metrics(self):
        valid = "2026-12-01T17:00:00+00:00/PT2H"
        fields = dict.fromkeys(FIELDS) | {"elevation": {"unitCode": "wmoUnit:m", "value": 30},
                                         "updateTime": "2026-12-01T16:00:00+00:00"}
        for field, units, value in (
            ("windSpeed", "wmoUnit:km_h-1", 16.09344),
            ("visibility", "wmoUnit:m", 8046.72),
            ("probabilityOfPrecipitation", "wmoUnit:percent", 40),
            ("weather", None, [{"weather": "thunderstorms"}]),
        ):
            fields[field] = {"uom": units, "values": [{"validTime": valid, "value": value}]}
        with (patch("app.route_weather.weather_grid", return_value="TBW/90,104"),
              patch("app.route_weather.grid_forecast", return_value=fields)):
            point = Coordinates(lat=28.05, lon=-81.95)
            at = datetime(2026, 12, 1, 18, tzinfo=timezone.utc)
            result = forecast_sample(.5, point, at)
            self.assertTrue(result["available"])
            self.assertEqual(result["wind_mph"], 10.0)
            self.assertEqual(result["visibility_mi"], 5.0)
            self.assertEqual(result["precipitation_pct"], 40)
            self.assertIsNone(result["gust_mph"])
            self.assertTrue(result["thunder_mentioned"])
            self.assertIsNone(value_at(fields["windSpeed"], at.replace(hour=19)))
