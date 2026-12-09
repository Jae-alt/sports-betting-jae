import csv
import datetime
import io
import unittest

from prediction import COLUMNS, PredictionError, evaluate_prediction


def history(count, actual_fn=lambda i: 10, minute_fn=lambda i: 30):
    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(COLUMNS)
    start = datetime.datetime(2025, 1, 1, tzinfo=datetime.timezone.utc)
    for i in range(count):
        game = start + datetime.timedelta(days=i)
        writer.writerow([game.isoformat(), (game - datetime.timedelta(hours=1)).isoformat(),
                         (game + datetime.timedelta(hours=3)).isoformat(), actual_fn(i),
                         minute_fn(i), 20, 5, 1, 100])
    return output.getvalue()


def inputs(csv_text, **overrides):
    return {
        "history_csv": csv_text, "game_time": "2027-01-01T12:00:00Z",
        "features_available_at": "2025-12-01T00:00:00Z",
        "line": "10", "statistic": "points", "nonnegative": "yes", "integer": "yes",
        "projected_minutes": "30", "usage_rate": "20", "opportunity": "5", "opponent": "1", "environment": "100",
        "opportunity_definition": "FGA projection", "opponent_definition": "defensive rating",
        "environment_definition": "projected possessions", **overrides,
    }


class PredictionTests(unittest.TestCase):
    def test_constant_data_push_and_empirical_interval(self):
        result = evaluate_prediction(inputs(history(40)))
        self.assertEqual(result["selected_model"], "historical_mean")
        self.assertEqual(result["projected"], 10)
        self.assertEqual(result["probabilities"], {"over": 0, "under": 0, "push": 1})
        self.assertEqual(result["interval"], {"level": 0.9, "lower": 10, "upper": 10})
        self.assertEqual(result["holdout"]["games"], 8)
        self.assertEqual(result["holdout"]["mae"], 0)
        self.assertEqual(result["holdout"]["interval_coverage"], 1)
        self.assertEqual(result["calibration_residuals"], 28)
        changed_line = evaluate_prediction(inputs(history(40), line="9.5"))
        self.assertEqual(changed_line["probabilities"]["over"], 1)

    def test_rolling_feature_model_selected_and_holdout_not_used_for_selection(self):
        first = history(50, actual_fn=lambda i: 5 + 2 * (i % 10), minute_fn=lambda i: 10 + i % 10)
        changed_holdout = history(50, actual_fn=lambda i: (5 + 2 * (i % 10)) if i < 40 else 99,
                                  minute_fn=lambda i: 10 + i % 10)
        a = evaluate_prediction(inputs(first))
        b = evaluate_prediction(inputs(changed_holdout))
        self.assertEqual(a["selected_model"], "ridge_features")
        self.assertEqual(a["selected_model"], b["selected_model"])
        self.assertEqual(a["validation"], b["validation"])
        self.assertNotEqual(a["holdout"]["mae"], b["holdout"]["mae"])
        self.assertTrue(any("projected_minutes" in warning for warning in a["warnings"]))
        self.assertAlmostEqual(sum(a["probabilities"].values()), 1)

    def test_probabilities_are_residual_scenarios_not_historical_hit_rates(self):
        csv_text = history(50, actual_fn=lambda i: 5 + 2 * (i % 10), minute_fn=lambda i: 10 + i % 10)
        result = evaluate_prediction(inputs(csv_text, projected_minutes="19", line="22.5"))
        historical_hit_rate = sum(5 + 2 * (i % 10) > 22.5 for i in range(50)) / 50
        self.assertEqual(result["selected_model"], "ridge_features")
        self.assertNotEqual(result["probabilities"]["over"], historical_hit_rate)

    def test_historical_mean_backtest_matches_reference(self):
        actuals = [float(i % 3 + 9) for i in range(40)]
        result = evaluate_prediction(inputs(history(40, actual_fn=lambda i: actuals[i]), integer="no"))
        expected_validation = sum(
            abs(actuals[i] - sum(actuals[:i]) / i) for i in range(12, 32)
        ) / 20
        expected_holdout = sum(
            abs(actuals[i] - sum(actuals[:i]) / i) for i in range(32, 40)
        ) / 8
        self.assertEqual(result["selected_model"], "historical_mean")
        self.assertAlmostEqual(result["validation"]["historical_mean"]["mae"], expected_validation)
        self.assertAlmostEqual(result["holdout"]["mae"], expected_holdout)
        self.assertAlmostEqual(result["projected"], sum(actuals) / len(actuals))

    def test_signed_continuous_target_and_insufficient_residuals(self):
        data = inputs(history(28, actual_fn=lambda i: -2.5), nonnegative="no", integer="no", line="-2.5")
        result = evaluate_prediction(data)
        self.assertEqual(result["projected"], -2.5)
        self.assertIsNone(result["probabilities"])
        self.assertIsNone(result["interval"])
        self.assertTrue(any("20 out-of-sample residuals" in warning for warning in result["warnings"]))
        result = evaluate_prediction({**data, "history_csv": history(40, actual_fn=lambda i: -2.5)})
        self.assertEqual(result["probabilities"]["push"], 1)

    def test_usage_may_be_omitted_but_not_partially_supplied(self):
        csv_text = history(40).replace(",30,20,5,1,100", ",30,,5,1,100")
        result = evaluate_prediction(inputs(csv_text, usage_rate=""))
        self.assertEqual(result["projected"], 10)
        with self.assertRaisesRegex(PredictionError, "all historical games"):
            evaluate_prediction(inputs(csv_text))
        partial = history(40).replace(",30,20,5,1,100", ",30,,5,1,100", 1)
        with self.assertRaisesRegex(PredictionError, "every historical game"):
            evaluate_prediction(inputs(partial))

    def test_invalid_missing_and_nonchronological_data_rejected(self):
        valid = history(40)
        lines = valid.splitlines()
        bad_order = "\n".join([lines[0], lines[2], lines[1], *lines[3:]])
        malformed = valid.replace("game_time,features_available_at", "date,features_available_at", 1)
        missing = valid.replace(",10,30,20,5,1,100", ",10,,20,5,1,100", 1)
        cases = [
            inputs(history(20)), inputs(bad_order), inputs(malformed), inputs(missing),
            inputs(valid, game_time="2024-01-01T00:00:00Z"),
            inputs(valid, line="nan"), inputs(valid, projected_minutes="-1"), inputs(valid, usage_rate="101"),
            inputs(valid, opportunity_definition=""), inputs(valid, integer=""),
            inputs(history(40, actual_fn=lambda i: -1)),
            inputs(history(40, actual_fn=lambda i: 1.5)),
            inputs(valid, source_updated_at="2025-01-01"),
            inputs(valid, features_available_at=""),
        ]
        for data in cases:
            with self.subTest(data={k: v for k, v in data.items() if k != "history_csv"}), self.assertRaises(PredictionError):
                evaluate_prediction(data)

    def test_feature_and_outcome_timing_prevents_lookahead(self):
        rows = list(csv.reader(io.StringIO(history(40))))

        def encoded(changed):
            output = io.StringIO(newline="")
            csv.writer(output).writerows(changed)
            return output.getvalue()

        changed = [row[:] for row in rows]
        changed[2][1] = changed[2][0]
        with self.assertRaisesRegex(PredictionError, "features must be available strictly before"):
            evaluate_prediction(inputs(encoded(changed)))
        changed = [row[:] for row in rows]
        changed[2][2] = changed[3][0]
        with self.assertRaisesRegex(PredictionError, "settle before the next game"):
            evaluate_prediction(inputs(encoded(changed)))
        changed = [row[:] for row in rows]
        future = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=1)
        changed[-1][0] = future.isoformat()
        changed[-1][1] = (future - datetime.timedelta(hours=1)).isoformat()
        changed[-1][2] = (future + datetime.timedelta(hours=3)).isoformat()
        with self.assertRaisesRegex(PredictionError, "no later than analysis time"):
            evaluate_prediction(inputs(encoded(changed), game_time=(future + datetime.timedelta(days=1)).isoformat()))
        with self.assertRaisesRegex(PredictionError, "Target features must be available"):
            evaluate_prediction(inputs(history(40), features_available_at="2027-01-01T12:00:00Z"))
        with self.assertRaisesRegex(PredictionError, "final historical outcome must settle"):
            evaluate_prediction(inputs(history(40), game_time=rows[-1][2], features_available_at="2025-01-01T00:00:00Z"))


if __name__ == "__main__":
    unittest.main()
