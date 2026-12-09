import unittest

from game_environment import AnalysisError, analyze


def factors(result):
    return {factor["name"]: factor for factor in result["factors"]}


class GameEnvironmentTests(unittest.TestCase):
    def test_comparisons_and_user_defined_risk_threshold(self):
        result = analyze({
            "pace": "100", "pace_baseline": "98", "total": "210",
            "total_baseline": "215", "home_spread": "-7",
            "large_spread": "7", "source": "Analyst",
            "source_updated_at": "2026-01-01T10:00:00Z",
        })
        data = factors(result)
        self.assertIn("above", data["Projected pace"]["assessment"])
        self.assertIn("below", data["Game total"]["assessment"])
        self.assertIn("home is the market favorite", data["Spread"]["assessment"])
        self.assertIn("Elevated", data["Blowout risk"]["assessment"])
        self.assertIn("Less competitive", data["Projected competitiveness"]["assessment"])
        self.assertIn("playing time", data["Blowout risk"]["explanation"])
        self.assertEqual(result["source"], "Analyst")
        self.assertEqual(result["source_updated_at"], "2026-01-01T10:00:00Z")
        data = factors(analyze({"home_spread": "2", "large_spread": "7"}))
        self.assertIn("away is the market favorite", data["Spread"]["assessment"])
        self.assertIn("Lower", data["Blowout risk"]["assessment"])
        self.assertIn("More competitive", data["Projected competitiveness"]["assessment"])
        self.assertIn("even", factors(analyze({"home_spread": "0"}))["Spread"]["assessment"])

    def test_records_and_rest_dates(self):
        data = factors(analyze({
            "home_wins": "3", "home_draws": "1", "home_losses": "2",
            "away_wins": "0", "away_draws": "0", "away_losses": "0",
            "game_date": "2026-01-01", "home_previous_date": "2025-12-31",
            "away_previous_date": "2025-12-29",
        }))
        self.assertIn("win rate 50.0%", data["Home performance"]["assessment"])
        self.assertIn("win rate unavailable", data["Away performance"]["assessment"])
        self.assertIn("0 calendar rest", data["Home rest days"]["assessment"])
        self.assertIn("Yes", data["Home back-to-back"]["assessment"])
        self.assertIn("2 calendar rest", data["Away rest days"]["assessment"])
        self.assertIn("No", data["Away back-to-back"]["assessment"])

    def test_missing_values_never_become_zero(self):
        result = analyze({"pace": "100", "home_spread": "0", "home_wins": "0"})
        data = factors(result)
        self.assertIn("no baseline", data["Projected pace"]["assessment"])
        self.assertIn("Unavailable", data["Game total"]["assessment"])
        self.assertIn("Unavailable", data["Blowout risk"]["assessment"])
        self.assertIn("Unavailable", data["Home performance"]["assessment"])
        self.assertIn("Unavailable", data["Home back-to-back"]["assessment"])
        self.assertIsNone(result["source_updated_at"])
        self.assertEqual(result["source"], "User-supplied inputs")

    def test_invalid_inputs_are_rejected(self):
        for inputs in (
            {"home_spread": "nan"}, {"pace": "-1"}, {"large_spread": "0"},
            {"home_wins": "1.5"}, {"home_draws": "-1"},
            {"game_date": "2026-02-29"},
            {"game_date": "2026-01-01", "home_previous_date": "2026-01-01"},
            {"game_date": "2026-01-01", "away_previous_date": "2026-01-02"},
            {"source_updated_at": "2026-01-01T10:00:00"},
            {"home_spread": 1}, {"unknown": "1"},
        ):
            with self.subTest(inputs=inputs), self.assertRaises(AnalysisError):
                analyze(inputs)


if __name__ == "__main__":
    unittest.main()
