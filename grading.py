"""Evidence-based prop research scores with chronological weight validation."""

import csv
import datetime
import io
import math
import random

from availability import AvailabilityError, analyze as analyze_availability
from game_environment import AnalysisError, analyze as analyze_environment
from opponent import OpponentError, analyze_opponent
from opportunity import OpportunityError, analyze_opportunities
from prediction import PredictionError, evaluate_prediction, number, parse_time


class GradeError(ValueError):
    pass


FACTORS = ("data_quality", "role_stability", "matchup_quality",
           "opportunity_consistency", "projection_uncertainty", "market_value")
HEADER = ("game_time", "settled_at", "prop_id", "result", *FACTORS)
CANDIDATES = {"equal": (1 / 6,) * 6}
for index, name in enumerate(FACTORS):
    CANDIDATES[f"emphasize_{name}"] = tuple(1 / 3 if i == index else 2 / 15 for i in range(6))
BOOTSTRAPS = 400


def auc(rows, weights):
    ordered = sorted((sum(score * weight for score, weight in zip(row["scores"], weights)), row["win"])
                     for row in rows)
    wins = sum(win for _, win in ordered)
    losses = len(ordered) - wins
    if not wins or not losses:
        return None
    rank_sum = 0.0
    i = 0
    while i < len(ordered):
        j = i + 1
        while j < len(ordered) and ordered[j][0] == ordered[i][0]:
            j += 1
        mean_rank = ((i + 1) + j) / 2
        rank_sum += mean_rank * sum(item[1] for item in ordered[i:j])
        i = j
    return (rank_sum - wins * (wins + 1) / 2) / (wins * losses)


def backtest(raw, target_time, as_of=None):
    if not isinstance(raw, str) or not raw.strip() or len(raw) > 500_000:
        raise GradeError("Provide backtest CSV of at most 500,000 characters.")
    rows = []
    seen = set()
    pushes = 0
    try:
        reader = csv.DictReader(io.StringIO(raw, newline=""), strict=True)
        if reader.fieldnames != list(HEADER):
            raise GradeError("CSV header must be exactly: " + ",".join(HEADER))
        previous = None
        for row in reader:
            if len(seen) >= 3000:
                raise GradeError("Backtest may contain at most 3,000 props.")
            if None in row or any(value is None for value in row.values()):
                raise GradeError("Each backtest row must contain all columns.")
            game = parse_time(row["game_time"], "Backtest game time")
            settled = parse_time(row["settled_at"], "Backtest settlement time")
            if previous is not None and game < previous:
                raise GradeError("Backtest games must be in chronological order.")
            previous = game
            if settled <= game or settled >= target_time or settled > (as_of or datetime.datetime.now(datetime.timezone.utc)):
                raise GradeError("Each historical outcome must be settled after its game starts, before the target game, and by now.")
            prop_id = row["prop_id"].strip()
            if not prop_id or len(prop_id) > 200 or prop_id in seen:
                raise GradeError("Every backtest prop must have a unique nonempty ID.")
            seen.add(prop_id)
            result = row["result"].strip().lower()
            if result not in ("win", "loss", "push"):
                raise GradeError("Backtest result must be win, loss, or push.")
            scores = [number(row[key], key) for key in FACTORS]
            if any(not 0 <= score <= 100 for score in scores):
                raise GradeError("Backtest factor scores must be between 0 and 100.")
            if result == "push":
                pushes += 1
            else:
                rows.append({"game": game, "settled": settled, "win": int(result == "win"), "scores": scores})
    except (csv.Error, PredictionError) as error:
        raise GradeError(str(error)) from None
    groups = sorted({row["game"] for row in rows})
    if len(groups) < 40:
        raise GradeError("Insufficient backtest: at least 40 distinct game-start groups are required.")
    holdout_groups = max(20, math.ceil(len(groups) * 0.2))
    if len(groups) - holdout_groups < 20:
        raise GradeError("Insufficient backtest: need at least 20 selection and 20 holdout game-start groups.")
    cutoff = groups[-holdout_groups]
    selection = [row for row in rows if row["game"] < cutoff]
    holdout = [row for row in rows if row["game"] >= cutoff]
    if any(row["settled"] >= cutoff for row in selection):
        raise GradeError("Selection outcomes must all be settled before the first holdout game.")
    for label, sample in (("Selection", selection), ("Holdout", holdout)):
        wins = sum(row["win"] for row in sample)
        if len(sample) < 40 or wins < 10 or len(sample) - wins < 10:
            raise GradeError(f"{label} needs at least 40 non-push props, including 10 wins and 10 losses.")
    selection_scores = {key: auc(selection, weights) for key, weights in CANDIDATES.items()}
    chosen = max(CANDIDATES, key=lambda key: selection_scores[key])
    heldout_auc = auc(holdout, CANDIDATES[chosen])
    baseline_auc = auc(holdout, CANDIDATES["equal"])
    clusters = [[row for row in holdout if row["game"] == group] for group in groups[-holdout_groups:]]
    rng = random.Random(0)
    bootstrap_auc, bootstrap_difference = [], []
    for _ in range(BOOTSTRAPS):
        sample = [row for _ in clusters for row in rng.choice(clusters)]
        selected_auc = auc(sample, CANDIDATES[chosen])
        equal_auc = auc(sample, CANDIDATES["equal"])
        if selected_auc is not None and equal_auc is not None:
            bootstrap_auc.append(selected_auc)
            bootstrap_difference.append(selected_auc - equal_auc)
    if len(bootstrap_auc) < int(BOOTSTRAPS * 0.8):
        raise GradeError("Insufficient holdout outcome diversity for bootstrap validation.")
    bootstrap_auc.sort()
    bootstrap_difference.sort()
    rank = max(0, math.ceil(len(bootstrap_auc) * 0.025) - 1)
    lower_auc = bootstrap_auc[rank]
    lower_difference = bootstrap_difference[rank]
    validated = lower_auc > 0.5 and (chosen == "equal" or lower_difference > 0)
    return {
        "selected": chosen, "weights": dict(zip(FACTORS, CANDIDATES[chosen])),
        "selection_auc": selection_scores, "selection_props": len(selection),
        "holdout_props": len(holdout), "selection_groups": len(groups) - holdout_groups,
        "holdout_groups": holdout_groups, "holdout_starts_at": cutoff.isoformat(),
        "selection_wins": sum(row["win"] for row in selection),
        "holdout_wins": sum(row["win"] for row in holdout),
        "holdout_auc": heldout_auc, "equal_holdout_auc": baseline_auc,
        "holdout_auc_lower_95": lower_auc, "holdout_improvement_lower_95": lower_difference,
        "bootstrap_replicates": len(bootstrap_auc), "pushes_excluded": pushes,
        "validated": validated,
    }


def clamp(score):
    return max(0.0, min(100.0, score))


def grade_prop(payload):
    allowed = {"snapshots", "history_csv", "side", "decimal_odds", "market_source",
               "market_updated_at", "stats_updated_at", "max_age_hours", "uncertainty_tolerance",
               "matchup_factor", "active_confirmed", "identity_confirmed", "history_confirmed",
               "teammate_effects_confirmed", "event"}
    if not isinstance(payload, dict) or set(payload) - allowed:
        raise GradeError("Invalid grade request.")
    snapshots = payload.get("snapshots")
    keys = ("data_stats", "data_props", "environment", "availability", "opportunity", "opponent", "prediction")
    missing = [key for key in keys if not isinstance(snapshots, dict) or not isinstance(snapshots.get(key), dict)]
    if missing:
        return {"grade": None, "reasons": ["Run the required modules: " + ", ".join(missing) + "."], "factors": {}}
    for field in ("active_confirmed", "identity_confirmed", "history_confirmed", "teammate_effects_confirmed"):
        if payload.get(field) != "yes":
            return {"grade": None, "reasons": [f"Explicit confirmation required: {field}."], "factors": {}}
    if payload.get("side") not in ("over", "under"):
        raise GradeError("Select over or under.")
    if payload.get("matchup_factor") not in ("position", "similar", "scheme"):
        raise GradeError("Select a player-relevant opponent matchup factor.")
    market_source = payload.get("market_source")
    if not isinstance(market_source, str) or not market_source.strip() or len(market_source) > 200:
        raise GradeError("Supply the sportsbook or market source.")
    event = payload.get("event")
    if not isinstance(event, str) or not event.strip() or len(event) > 200:
        raise GradeError("Supply the target event identifier.")
    for key in ("environment", "availability", "opportunity", "opponent", "prediction"):
        source = snapshots[key].get("source")
        if not isinstance(source, str) or not source.strip():
            raise GradeError(f"{key} needs a named input source.")
    try:
        odds = number(payload.get("decimal_odds", ""), "Decimal odds")
        max_age = number(payload.get("max_age_hours", ""), "Maximum source age")
        tolerance = number(payload.get("uncertainty_tolerance", ""), "Uncertainty tolerance")
        if odds <= 1 or max_age <= 0 or tolerance <= 0:
            raise GradeError("Decimal odds must exceed 1; source age and uncertainty tolerance must be positive.")
        environment = analyze_environment(snapshots["environment"])
        availability = analyze_availability(snapshots["availability"])
        opportunity = analyze_opportunities(snapshots["opportunity"])
        opponent = analyze_opponent(snapshots["opponent"])
        prediction = evaluate_prediction(snapshots["prediction"])
        target_time = parse_time(snapshots["prediction"].get("game_time", ""), "Target game time")
        now = datetime.datetime.now(datetime.timezone.utc)
        if target_time <= now:
            raise GradeError("The target game must be in the future.")
        freshness_times = []
        for key in ("data_stats", "data_props"):
            record = snapshots[key]
            if record.get("dataset") != ("Player statistics / historical game logs" if key == "data_stats" else "Sportsbook player props"):
                raise GradeError(f"{key} must come from the corresponding data category.")
            if not isinstance(record.get("source"), str) or not record["source"].strip():
                raise GradeError(f"{key} source is unavailable.")
            if not isinstance(record.get("league"), str) or not record["league"].strip():
                raise GradeError(f"{key} league is unavailable.")
            if not isinstance(record.get("record_count"), int) or isinstance(record["record_count"], bool) or record["record_count"] <= 0:
                raise GradeError(f"{key} returned no records.")
            filters = record.get("filters", {})
            if not isinstance(filters, dict) or len(filters) > 5 or any(
                not isinstance(k, str) or not isinstance(v, str) or len(k) > 40 or len(v) > 200
                for k, v in filters.items()
            ):
                raise GradeError(f"{key} search filters are invalid.")
            retrieved = parse_time(record.get("retrieved_at"), f"{key} retrieval time")
            if retrieved > now or (now - retrieved).total_seconds() > max_age * 3600:
                raise GradeError(f"{key} retrieval time is future or older than the maximum age.")
            freshness_times.append(retrieved)
        if snapshots["data_stats"]["league"] != snapshots["data_props"]["league"]:
            raise GradeError("Statistics and prop data must use the same league.")
        timestamps = {
            "statistics": payload.get("stats_updated_at"), "market": payload.get("market_updated_at"),
            "environment": environment["source_updated_at"], "availability": availability["source_updated_at"],
            "opportunity": opportunity["source_updated_at"], "opponent": opponent["source_updated_at"],
            "prediction": prediction["source_updated_at"],
        }
        for name, value in timestamps.items():
            timestamp = parse_time(value, f"{name} source update")
            if timestamp > now or (now - timestamp).total_seconds() > max_age * 3600:
                raise GradeError(f"{name} source timestamp is future or older than the maximum age.")
            freshness_times.append(timestamp)
        if prediction["probabilities"] is None or prediction["interval"] is None:
            raise GradeError("Prediction probabilities and uncertainty interval are unavailable.")
        if prediction["holdout"]["interval_games"] < 5:
            raise GradeError("At least five prediction holdout interval evaluations are required.")
        if prediction["holdout"]["interval_coverage"] < 0.6:
            raise GradeError("Prediction holdout interval coverage must be at least 60%; estimates are insufficiently supported.")
        if opportunity["role_confirmed"] != "confirmed":
            raise GradeError("The player role must be confirmed.")
        if any(entry["value"] is None or not entry["confirmed"] for entry in availability["current"]):
            raise GradeError("All five availability reports must be supplied and confirmed.")
        if snapshots["availability"]["current"]["status"]["value"].strip().casefold() not in ("available", "active"):
            raise GradeError("Availability status must explicitly say 'available' or 'active'; questionable or other statuses cannot be graded.")
        if any(not teammate["confirmed"] for teammate in availability["teammates"]):
            raise GradeError("Unconfirmed teammate reports prevent grading.")
        if any(teammate["status"].casefold() not in ("available", "active", "out", "unavailable", "inactive")
               for teammate in availability["teammates"]):
            raise GradeError("Each supplied teammate status must explicitly be available, active, out, unavailable, or inactive; uncertain statuses prevent grading.")
        if any(not entry["availability_confirmed"] or not entry["stats_confirmed"] or entry["availability"] == "unknown"
               for entry in availability["observations"]):
            raise GradeError("Unconfirmed historical teammate observations prevent grading.")
        env_inputs = snapshots["environment"]
        spread = number(env_inputs.get("home_spread", ""), "Home spread")
        spread_limit = number(env_inputs.get("large_spread", ""), "Large-spread threshold")
        if spread_limit <= 0:
            raise GradeError("Large-spread threshold must be positive.")
        minutes = next(item for item in opportunity["metrics"] if item["key"] == "minutes")
        if minutes["projected"] is None or not minutes["recent"] or not minutes["baseline"]:
            raise GradeError("Projected minutes and positive recent and baseline minutes are required.")
        if minutes["projected"] != number(snapshots["prediction"].get("projected_minutes", ""), "Prediction projected minutes"):
            raise GradeError("Opportunity and prediction projected minutes must match.")
        samples = opportunity["samples"]
        if any(samples[key] is None for key in ("recent_games", "baseline_games", "min_games")):
            raise GradeError("Opportunity sample sizes and minimum are required.")
        if samples["recent_games"] < max(5, samples["min_games"]) or samples["baseline_games"] < max(5, samples["min_games"]):
            raise GradeError("Opportunity samples must each meet the supplied minimum and contain at least five games.")
        basis = opportunity["efficiency"]["basis"]
        if not basis or basis == "minutes":
            raise GradeError("Select a non-minute opportunity basis for the opportunity comparison.")
        metric = next(item for item in opportunity["metrics"] if item["key"] == basis)
        if metric["projected"] is None or not metric["recent"] or not metric["baseline"]:
            raise GradeError("Projected opportunity and positive recent and baseline opportunity values are required.")
        efficiency = opportunity["efficiency"]
        if efficiency["relative_change_pct"] is None or samples["efficiency_threshold"] is None:
            raise GradeError("A complete recent-versus-baseline efficiency comparison and threshold are required.")
        change = efficiency["relative_change_pct"]
        efficiency_flag = change >= samples["efficiency_threshold"] or math.isclose(
            change, samples["efficiency_threshold"], rel_tol=1e-12, abs_tol=1e-12)
        matchup = next(item for item in opponent["factors"] if item["key"] == payload["matchup_factor"])
        if matchup["classification"] == "Unavailable" or matchup["relative_change_pct"] is None:
            raise GradeError("The selected player-relevant matchup lacks sufficient confirmed evidence.")
        if matchup["observed_n"] < 10 or matchup["reference_n"] < 10:
            raise GradeError("The selected matchup needs at least ten observations in each comparison group.")
        threshold = opponent["threshold"]
        signed_matchup = matchup["relative_change_pct"] * (1 if matchup["direction"] == "higher" else -1)
        if payload["side"] == "under":
            signed_matchup = -signed_matchup
        market_prob = prediction["probabilities"]
        win = market_prob[payload["side"]]
        loss = market_prob["under" if payload["side"] == "over" else "over"]
        expected_return = win * (odds - 1) - loss
        width = prediction["interval"]["upper"] - prediction["interval"]["lower"]
        factor_scores = {
            "data_quality": clamp(prediction["calibration_residuals"] * 2),
            "role_stability": clamp(100 * (1 - max(abs(minutes["recent"] - minutes["baseline"]) / minutes["baseline"],
                                                    abs(minutes["projected"] - minutes["recent"]) / minutes["recent"]))
                                    - (25 if abs(spread) >= spread_limit else 0)),
            "matchup_quality": clamp(50 + 25 * signed_matchup / threshold),
            "opportunity_consistency": clamp(100 * (1 - max(abs(metric["recent"] - metric["baseline"]) / metric["baseline"],
                                                            abs(metric["projected"] - metric["recent"]) / metric["recent"]))
                                             - (15 if efficiency_flag else 0)),
            "projection_uncertainty": clamp(100 * (1 - width / tolerance)),
            "market_value": clamp(50 + 100 * expected_return),
        }
        validation = backtest(payload.get("history_csv"), target_time)
    except (AnalysisError, AvailabilityError, OpportunityError, OpponentError, PredictionError) as error:
        raise GradeError(str(error)) from None
    grade = sum(factor_scores[name] * validation["weights"][name] for name in FACTORS) if validation["validated"] else None
    factors = {
        name: {"score": factor_scores[name], "weight": validation["weights"][name],
               "contribution": factor_scores[name] * validation["weights"][name]}
        for name in FACTORS
    }
    return {
        "grade": grade, "factors": factors, "validation": validation,
        "graded_at": now.isoformat(),
        "expires_at": min(target_time, *(timestamp + datetime.timedelta(hours=max_age) for timestamp in freshness_times)).isoformat(),
        "reasons": [] if grade is not None else ["Selected weights did not pass the independent holdout validation criteria."],
        "evidence": {
            "calibration_residuals": prediction["calibration_residuals"],
            "player": availability["player"], "event": event.strip(),
            "minutes_projected": minutes["projected"], "minutes_recent": minutes["recent"], "minutes_baseline": minutes["baseline"],
            "spread": spread, "spread_limit": spread_limit, "blowout_flag": abs(spread) >= spread_limit,
            "matchup_key": matchup["key"], "matchup_change_pct": signed_matchup, "matchup_threshold": threshold,
            "opportunity_basis": basis, "opportunity_projected": metric["projected"],
            "opportunity_recent": metric["recent"], "opportunity_baseline": metric["baseline"],
            "efficiency_assessment": efficiency["assessment"], "efficiency_flag": efficiency_flag,
            "efficiency_change_pct": efficiency["relative_change_pct"],
            "interval_width": width, "uncertainty_tolerance": tolerance,
            "expected_return": expected_return, "decimal_odds": odds, "side": payload["side"],
            "market_source": market_source.strip(), "market_updated_at": payload["market_updated_at"],
            "stats_source": snapshots["data_stats"]["source"], "stats_updated_at": payload["stats_updated_at"],
            "props_source": snapshots["data_props"]["source"],
            "data_retrieved_at": {name: snapshots[name]["retrieved_at"] for name in ("data_stats", "data_props")},
            "data_filters": {name: snapshots[name].get("filters", {}) for name in ("data_stats", "data_props")},
            "provider_updated_at": {name: snapshots[name].get("source_updated_at") for name in ("data_stats", "data_props")},
            "prediction_holdout_coverage": prediction["holdout"]["interval_coverage"],
            "prediction_holdout_interval_games": prediction["holdout"]["interval_games"],
            "prediction_warnings": prediction["warnings"], "availability_current": availability["current"],
            "teammates": availability["teammates"], "availability_comparisons": availability["comparisons"],
            "module_sources": {name: {"source": result["source"], "updated_at": result["source_updated_at"]}
                               for name, result in (("environment", environment), ("availability", availability),
                                                    ("opportunity", opportunity), ("opponent", opponent), ("prediction", prediction))},
        },
        "estimated_probabilities": prediction["probabilities"],
        "statistic": prediction["statistic"], "line": prediction["line"],
    }
