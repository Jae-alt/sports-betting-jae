"""Descriptive opportunity and efficiency comparisons from user-provided data."""

import datetime
import math

from game_environment import AnalysisError, parse_number


class OpportunityError(ValueError):
    pass


METRICS = {
    "minutes": ("Minutes", "More playing time can create more opportunities; actual minutes may differ from projections."),
    "usage": ("Usage rate (%)", "Higher usage can indicate a larger offensive role, but is not a count of possessions."),
    "fga": ("Field goal attempts", "More attempts can support scoring volume without relying solely on shooting efficiency."),
    "touches": ("Touches", "More touches can create chances to shoot, pass or otherwise contribute."),
    "potential_assists": ("Potential assists", "Potential assists reflect chances created, not guaranteed assists."),
    "rebound_chances": ("Rebound chances", "More rebound chances can support rebounds; conversion varies."),
    "possessions": ("Player possession volume", "More player possessions can increase opportunities; definitions vary by provider."),
}
BASES = set(METRICS) - {"usage"}
FIELDS = ({f"{period}_{metric}" for period in ("projected", "recent", "baseline") for metric in METRICS}
          | {"recent_production", "baseline_production", "recent_games", "baseline_games",
             "min_games", "efficiency_threshold", "production_label", "efficiency_basis",
             "role", "role_confirmed", "source", "source_updated_at"})


def analyze_opportunities(inputs):
    if not isinstance(inputs, dict) or set(inputs) - FIELDS:
        raise OpportunityError("Invalid opportunity analysis fields.")
    if any(not isinstance(value, str) or len(value) > 200 for value in inputs.values()):
        raise OpportunityError("Inputs must be text of at most 200 characters.")
    values = {key: value.strip() for key, value in inputs.items()}
    numbers = {}
    numeric = {f"{period}_{metric}" for period in ("projected", "recent", "baseline") for metric in METRICS}
    numeric |= {"recent_production", "baseline_production", "recent_games", "baseline_games",
                "min_games", "efficiency_threshold"}
    for key in numeric:
        if values.get(key):
            try:
                number = parse_number(values[key], key, 0, key in {"recent_games", "baseline_games", "min_games"})
            except AnalysisError as error:
                raise OpportunityError(str(error)) from None
            if key.endswith("_usage") and number > 100:
                raise OpportunityError("Usage rate must be between 0 and 100 percent.")
            if key in {"recent_games", "baseline_games", "min_games", "efficiency_threshold"} and number <= 0:
                raise OpportunityError(f"{key} must be greater than zero.")
            numbers[key] = number
    label = values.get("production_label", "")
    if ("recent_production" in numbers or "baseline_production" in numbers) and not label:
        raise OpportunityError("Provide the production metric and unit.")
    basis = values.get("efficiency_basis", "")
    if basis and basis not in BASES:
        raise OpportunityError("Choose a supported opportunity basis.")
    role, role_confirmed = values.get("role", ""), values.get("role_confirmed", "")
    if role and role_confirmed not in ("confirmed", "unconfirmed"):
        raise OpportunityError("Specify whether the player role is confirmed or unconfirmed.")
    if not role and role_confirmed:
        raise OpportunityError("Provide a player role or clear its confirmation.")
    updated = values.get("source_updated_at", "")
    if updated:
        try:
            stamp = datetime.datetime.fromisoformat(updated.replace("Z", "+00:00"))
            if stamp.tzinfo is None or stamp.utcoffset() is None:
                raise ValueError
        except ValueError:
            raise OpportunityError("Source last-updated timestamp must be ISO 8601 with a timezone.") from None

    metrics = []
    for key, (name, explanation) in METRICS.items():
        projection = numbers.get(f"projected_{key}")
        recent = numbers.get(f"recent_{key}")
        baseline = numbers.get(f"baseline_{key}")
        comparisons = []
        for period, value in (("Projected", projection), ("Recent", recent)):
            if value is not None and baseline is not None:
                relation = "above" if value > baseline else "below" if value < baseline else "equal to"
                comparisons.append(f"{period} is {relation} baseline.")
        metrics.append({"key": key, "name": name, "projected": projection, "recent": recent,
                        "baseline": baseline, "comparisons": comparisons, "explanation": explanation})

    efficiency = {
        "basis": basis or None, "production_label": label or None,
        "recent_rate": None, "baseline_rate": None, "relative_change_pct": None,
        "assessment": "Unavailable: provide a basis, production and opportunity averages for both periods.",
    }
    if basis and all(key in numbers for key in (
        "recent_production", "baseline_production", f"recent_{basis}", f"baseline_{basis}"
    )):
        recent_opportunity, baseline_opportunity = numbers[f"recent_{basis}"], numbers[f"baseline_{basis}"]
        if recent_opportunity == 0 or baseline_opportunity == 0:
            efficiency["assessment"] = "Unavailable: opportunity averages must be greater than zero."
        else:
            recent_rate = numbers["recent_production"] / recent_opportunity
            baseline_rate = numbers["baseline_production"] / baseline_opportunity
            if not math.isfinite(recent_rate) or not math.isfinite(baseline_rate):
                raise OpportunityError("Efficiency values are outside the calculable range.")
            efficiency["recent_rate"] = recent_rate
            efficiency["baseline_rate"] = baseline_rate
            if baseline_rate == 0:
                efficiency["assessment"] = "Unavailable: baseline efficiency is zero; relative change is undefined."
            else:
                change = ((recent_rate / baseline_rate) - 1) * 100
                if not math.isfinite(change):
                    raise OpportunityError("Efficiency change is outside the calculable range.")
                efficiency["relative_change_pct"] = change
                required = ("recent_games", "baseline_games", "min_games", "efficiency_threshold")
                if any(key not in numbers for key in required):
                    efficiency["assessment"] = "Unavailable: supply both sample sizes, minimum games and efficiency threshold."
                elif numbers["recent_games"] < numbers["min_games"] or numbers["baseline_games"] < numbers["min_games"]:
                    efficiency["assessment"] = "Insufficient sample: at least one period is below your minimum game count."
                elif change >= numbers["efficiency_threshold"] or math.isclose(
                    change, numbers["efficiency_threshold"], rel_tol=1e-12, abs_tol=1e-12
                ):
                    efficiency["assessment"] = "Unusually efficient relative to your baseline and threshold; persistence is not established."
                elif (numbers["recent_production"] >= numbers["baseline_production"]
                      and recent_opportunity >= baseline_opportunity):
                    efficiency["assessment"] = "Opportunity-supported relative to your inputs, not proven sustainable."
                else:
                    efficiency["assessment"] = "No opportunity-supported classification: recent production or opportunities are below baseline."

    return {
        "source": values.get("source") or "User-supplied inputs", "source_updated_at": updated or None,
        "analyzed_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "role": role or None, "role_confirmed": role_confirmed or None,
        "metrics": metrics, "efficiency": efficiency,
        "samples": {"recent_games": numbers.get("recent_games"), "baseline_games": numbers.get("baseline_games"),
                    "min_games": numbers.get("min_games"), "efficiency_threshold": numbers.get("efficiency_threshold")},
    }
