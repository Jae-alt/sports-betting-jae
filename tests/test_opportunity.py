import unittest

from opportunity import OpportunityError, analyze_opportunities


class OpportunityTests(unittest.TestCase):
    def setUp(self):
        self.data = {
            "recent_fga": "20", "baseline_fga": "10",
            "projected_fga": "18", "recent_production": "40",
            "baseline_production": "20", "production_label": "points per game",
            "efficiency_basis": "fga", "recent_games": "5", "baseline_games": "20",
            "min_games": "5", "efficiency_threshold": "20",
        }

    def test_opportunity_supported_without_inventing_sustainability(self):
        result = analyze_opportunities(self.data)
        self.assertIn("Opportunity-supported", result["efficiency"]["assessment"])
        self.assertIn("not proven sustainable", result["efficiency"]["assessment"])
        self.assertEqual(result["efficiency"]["relative_change_pct"], 0)
        fga = next(row for row in result["metrics"] if row["key"] == "fga")
        self.assertEqual(fga["projected"], 18)
        self.assertIn("Projected is above baseline.", fga["comparisons"])

    def test_elevated_efficiency_at_threshold_and_insufficient_sample(self):
        data = {**self.data, "recent_production": "48"}
        result = analyze_opportunities(data)
        self.assertAlmostEqual(result["efficiency"]["relative_change_pct"], 20)
        self.assertIn("Unusually efficient", result["efficiency"]["assessment"])
        result = analyze_opportunities({**data, "min_games": "6"})
        self.assertIn("Insufficient sample", result["efficiency"]["assessment"])

    def test_elevated_opportunities_not_automatically_sustainable(self):
        result = analyze_opportunities({**self.data, "recent_production": "10"})
        self.assertIn("No opportunity-supported classification", result["efficiency"]["assessment"])

    def test_missing_values_and_zero_denominators(self):
        result = analyze_opportunities({"projected_minutes": "0", "role": "Starter",
                                        "role_confirmed": "unconfirmed"})
        self.assertEqual(result["metrics"][0]["projected"], 0)
        self.assertIsNone(result["metrics"][0]["baseline"])
        self.assertEqual(result["role_confirmed"], "unconfirmed")
        self.assertIn("Unavailable", result["efficiency"]["assessment"])
        data = {**self.data, "baseline_fga": "0"}
        self.assertIn("greater than zero", analyze_opportunities(data)["efficiency"]["assessment"])
        data = {**self.data, "baseline_production": "0"}
        self.assertIn("undefined", analyze_opportunities(data)["efficiency"]["assessment"])
        data = {**self.data}
        del data["min_games"]
        self.assertIn("supply both sample sizes", analyze_opportunities(data)["efficiency"]["assessment"])

    def test_invalid_inputs_are_reported(self):
        for data in (
            {"projected_usage": "101"}, {"recent_fga": "-1"}, {"projected_touches": "NaN"},
            {"recent_games": "1.5"}, {"min_games": "0"}, {"efficiency_threshold": "0"},
            {"efficiency_basis": "usage"}, {"recent_production": "5"},
            {"role": "Starter"}, {"role_confirmed": "confirmed"},
            {"source_updated_at": "2026-01-01"}, {"unknown": "1"}, {"recent_fga": 3},
            {**self.data, "recent_fga": "1e-320"},
        ):
            with self.subTest(data=data), self.assertRaises(OpportunityError):
                analyze_opportunities(data)


if __name__ == "__main__":
    unittest.main()
