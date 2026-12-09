import csv
import datetime
import io
import unittest

from grading import FACTORS, HEADER, GradeError, backtest, grade_prop
from test_prediction import history, inputs


NOW = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)
TARGET = NOW + datetime.timedelta(days=1)


def grade_history(invert_holdout=False, overlapping=False, emphasized=False, equal_holdout=False):
    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(HEADER)
    for group in range(40):
        game = NOW - datetime.timedelta(days=60 - group)
        settled = game + datetime.timedelta(hours=6)
        if overlapping and group == 19:
            settled = game + datetime.timedelta(days=3)
        for win in (0, 1):
            scores = [100 * (1 - win if invert_holdout and group >= 20 else win)] * len(FACTORS)
            if emphasized and not (equal_holdout and group >= 20):
                scores = [100 * win] + [35 if win else 65] * (len(FACTORS) - 1)
            writer.writerow([game.isoformat(), settled.isoformat(), f"{group}-{win}",
                             "win" if win else "loss", *scores])
    return output.getvalue()


def payload():
    stamp = (NOW - datetime.timedelta(minutes=1)).isoformat()
    provenance = {"source": "Analyst", "source_updated_at": stamp}
    statistics = {"source": "BALLDONTLIE", "source_updated_at": None, "retrieved_at": stamp,
                  "league": "NBA", "dataset": "Player statistics / historical game logs", "record_count": 1}
    props = {**statistics, "dataset": "Sportsbook player props"}
    return {
        "snapshots": {
            "data_stats": statistics, "data_props": props,
            "environment": {**provenance, "home_spread": "-3", "large_spread": "10"},
            "availability": {**provenance, "player": "Player A", "current": {
                name: {"value": value, "confirmed": True} for name, value in {
                    "injury": "None", "status": "Available", "lineup": "Starter",
                    "rotation": "Unchanged", "restriction": "None",
                }.items()}},
            "opportunity": {**provenance, "role": "Starter", "role_confirmed": "confirmed",
                            "projected_minutes": "30", "recent_minutes": "30", "baseline_minutes": "30",
                            "efficiency_basis": "fga", "projected_fga": "10", "recent_fga": "10",
                            "baseline_fga": "10", "recent_production": "10", "baseline_production": "10",
                            "production_label": "points", "recent_games": "10", "baseline_games": "20",
                            "min_games": "5", "efficiency_threshold": "20"},
            "opponent": {**provenance, "position": "Guard", "threshold": "10", "min_sample": "10",
                         "position_definition": "Points per game, season, games", "position_observed": "110",
                         "position_reference": "100", "position_observed_n": "10", "position_reference_n": "10",
                         "position_direction": "higher"},
            "prediction": inputs(history(40), **provenance, game_time=TARGET.isoformat(), line="10"),
        },
        "history_csv": grade_history(), "side": "over", "decimal_odds": "1.9", "market_source": "Book",
        "market_updated_at": stamp, "stats_updated_at": stamp, "max_age_hours": "24",
        "uncertainty_tolerance": "10", "matchup_factor": "position", "event": "Team A vs Team B",
        "active_confirmed": "yes", "identity_confirmed": "yes", "history_confirmed": "yes",
        "teammate_effects_confirmed": "yes",
    }


class GradingTests(unittest.TestCase):
    def test_validated_grade_probability_separation_and_push(self):
        result = grade_prop(payload())
        self.assertTrue(result["validation"]["validated"])
        self.assertGreater(datetime.datetime.fromisoformat(result["expires_at"]), NOW)
        self.assertEqual(result["validation"]["selected"], "equal")
        self.assertTrue(0 <= result["grade"] <= 100)
        self.assertAlmostEqual(result["grade"], sum(factor["contribution"] for factor in result["factors"].values()))
        self.assertEqual(result["estimated_probabilities"], {"over": 0, "under": 0, "push": 1})
        self.assertEqual(result["evidence"]["expected_return"], 0)
        self.assertEqual(result["factors"]["market_value"]["score"], 50)
        data = payload()
        data["snapshots"]["prediction"]["line"] = "9.5"
        result = grade_prop(data)
        self.assertAlmostEqual(result["evidence"]["expected_return"], 0.9)
        self.assertEqual(result["factors"]["market_value"]["score"], 100)
        data["snapshots"]["prediction"]["history_csv"] = history(40, actual_fn=lambda i: 9 + i % 3)
        data["snapshots"]["prediction"]["line"] = "10"
        result = grade_prop(data)
        probabilities = result["estimated_probabilities"]
        self.assertTrue(all(probabilities[side] > 0 for side in ("over", "under", "push")))
        self.assertAlmostEqual(result["evidence"]["expected_return"],
                               probabilities["over"] * 0.9 - probabilities["under"])

    def test_failed_holdout_and_no_holdout_leakage(self):
        good = backtest(grade_history(), TARGET, NOW)
        bad = backtest(grade_history(invert_holdout=True), TARGET, NOW)
        self.assertEqual(good["selection_auc"], bad["selection_auc"])
        self.assertEqual(good["selected"], bad["selected"])
        self.assertFalse(bad["validated"])
        data = payload()
        data["history_csv"] = grade_history(invert_holdout=True)
        result = grade_prop(data)
        self.assertIsNone(result["grade"])
        self.assertIn("holdout", result["reasons"][0])

    def test_temporal_grouping_and_settlement_leakage(self):
        with self.assertRaisesRegex(GradeError, "settled before the first holdout"):
            backtest(grade_history(overlapping=True), TARGET, NOW)
        rows = list(csv.reader(io.StringIO(grade_history())))
        rows[-1][1] = (NOW + datetime.timedelta(hours=1)).isoformat()
        output = io.StringIO(newline="")
        csv.writer(output).writerows(rows)
        with self.assertRaisesRegex(GradeError, "by now"):
            backtest(output.getvalue(), TARGET, NOW)
        rows = list(csv.reader(io.StringIO(grade_history())))
        rows[-1][2] = rows[1][2]
        output = io.StringIO(newline="")
        csv.writer(output).writerows(rows)
        with self.assertRaisesRegex(GradeError, "unique"):
            backtest(output.getvalue(), TARGET, NOW)

    def test_selected_non_equal_weights_must_beat_equal_weights_on_holdout(self):
        strong = backtest(grade_history(emphasized=True), TARGET, NOW)
        tied = backtest(grade_history(emphasized=True, equal_holdout=True), TARGET, NOW)
        self.assertEqual(strong["selected"], "emphasize_data_quality")
        self.assertTrue(strong["validated"])
        self.assertEqual(strong["selection_auc"], tied["selection_auc"])
        self.assertFalse(tied["validated"])
        self.assertEqual(tied["holdout_improvement_lower_95"], 0)

    def test_insufficient_evidence_and_unconfirmed_sources(self):
        data = payload()
        del data["snapshots"]["opponent"]
        self.assertIsNone(grade_prop(data)["grade"])
        data = payload()
        data["active_confirmed"] = "no"
        self.assertIsNone(grade_prop(data)["grade"])
        for mutation, error in (
            (lambda d: d["snapshots"]["availability"]["current"]["status"].update(confirmed=False), "confirmed"),
            (lambda d: d["snapshots"]["availability"]["current"]["status"].update(value="questionable"), "questionable"),
            (lambda d: d["snapshots"]["availability"].update(teammates=[{"name": "B", "status": "questionable", "confirmed": True}]), "uncertain statuses"),
            (lambda d: d["snapshots"]["opportunity"].update(projected_minutes="31"), "must match"),
            (lambda d: d.update(stats_updated_at=""), "timezone-qualified"),
            (lambda d: d["snapshots"]["environment"].update(source=""), "named input source"),
            (lambda d: d["snapshots"]["data_props"].update(league="NFL"), "same league"),
            (lambda d: d["snapshots"]["opponent"].update(position_observed_n="9"), "matchup"),
            (lambda d: d["snapshots"]["opportunity"].update(recent_games="4"), "five games"),
        ):
            data = payload()
            mutation(data)
            with self.subTest(error=error), self.assertRaisesRegex(GradeError, error):
                grade_prop(data)

    def test_under_direction_efficiency_and_spread_penalties(self):
        data = payload()
        data["side"] = "under"
        data["snapshots"]["environment"]["home_spread"] = "-10"
        data["snapshots"]["opportunity"]["recent_production"] = "15"
        result = grade_prop(data)
        self.assertEqual(result["factors"]["role_stability"]["score"], 75)
        self.assertEqual(result["factors"]["opportunity_consistency"]["score"], 85)
        self.assertAlmostEqual(result["factors"]["matchup_quality"]["score"], 25)


if __name__ == "__main__":
    unittest.main()
