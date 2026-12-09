import unittest

from opponent import OpponentError, analyze_opponent


def factor(result, key):
    return next(item for item in result["factors"] if item["key"] == key)


class OpponentTests(unittest.TestCase):
    def setUp(self):
        self.data = {
            "threshold": "10", "min_sample": "5",
            "defense_definition": "Points per 100 possessions, season, team games",
            "defense_observed": "110", "defense_reference": "100",
            "defense_observed_n": "5", "defense_reference_n": "20",
            "position": "Guard", "position_definition": "Points per player-game, season, player-games",
            "position_observed": "9", "position_reference": "10",
            "position_observed_n": "8", "position_reference_n": "30",
            "position_direction": "higher",
        }

    def test_comparisons_threshold_boundary_and_favorable_direction(self):
        result = analyze_opponent(self.data)
        defense = factor(result, "defense")
        self.assertAlmostEqual(defense["relative_change_pct"], 10)
        self.assertEqual(defense["classification"], "Favorable")
        self.assertEqual(factor(result, "position")["classification"], "Unfavorable")
        lower = analyze_opponent({**self.data, "position_direction": "lower"})
        self.assertEqual(factor(lower, "position")["classification"], "Favorable")
        neutral = analyze_opponent({**self.data, "defense_observed": "109"})
        self.assertEqual(factor(neutral, "defense")["classification"], "Within threshold")

    def test_unconfirmed_comparables_and_scheme_are_not_classified(self):
        data = {
            "threshold": "5", "min_sample": "5", "role": "Primary creator",
            "similar_criteria": "Starting guards with similar touches", "similar_confirmed": "unconfirmed",
            "scheme_description": "Zone", "scheme_confirmed": "unconfirmed",
        }
        for key in ("similar", "scheme"):
            data.update({
                f"{key}_definition": "Assists per player-game, season, player-games",
                f"{key}_observed": "12", f"{key}_reference": "10",
                f"{key}_observed_n": "10", f"{key}_reference_n": "30",
                f"{key}_direction": "higher",
            })
        result = analyze_opponent(data)
        for key in ("similar", "scheme"):
            self.assertEqual(factor(result, key)["classification"], "Unavailable")
            self.assertIn("unconfirmed", factor(result, key)["assessment"])
        result = analyze_opponent({**data, "similar_confirmed": "confirmed", "scheme_confirmed": "confirmed"})
        self.assertEqual(factor(result, "similar")["classification"], "Favorable")
        self.assertEqual(factor(result, "scheme")["classification"], "Favorable")

    def test_missing_values_and_small_samples_are_not_classified(self):
        result = analyze_opponent({})
        self.assertTrue(all(item["classification"] == "Unavailable" for item in result["factors"]))
        self.assertIsNone(result["source_updated_at"])
        result = analyze_opponent({**self.data, "defense_observed_n": "4"})
        self.assertIn("Insufficient sample", factor(result, "defense")["assessment"])
        self.assertAlmostEqual(factor(result, "defense")["relative_change_pct"], 10)
        result = analyze_opponent({**self.data, "defense_reference": "0"})
        self.assertIn("zero reference", factor(result, "defense")["assessment"])
        result = analyze_opponent({**self.data, "defense_observed": "0"})
        self.assertEqual(factor(result, "defense")["classification"], "Unfavorable")
        result = analyze_opponent({**self.data, "defense_observed": "100", "threshold": "1e-20"})
        self.assertEqual(factor(result, "defense")["classification"], "Within threshold")

    def test_invalid_inputs_are_explicit(self):
        cases = [
            {"threshold": "0"}, {"min_sample": "0"}, {"pace_observed": "-1"},
            {"defense_observed_n": "1.5"}, {"defense_observed": "nan"},
            {"defense_direction": "lower"}, {"position_direction": "unknown"},
            {"scheme_description": "Zone"}, {"similar_confirmed": "confirmed"},
            {"source_updated_at": "2026-01-01"}, {"unknown": "1"}, {"threshold": 10},
            {**self.data, "defense_reference": "1e-320"},
        ]
        for data in cases:
            with self.subTest(data=data), self.assertRaises(OpponentError):
                analyze_opponent(data)


if __name__ == "__main__":
    unittest.main()
