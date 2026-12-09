"""Opponent matchup signals based on explicitly supplied comparative evidence."""

import datetime
import math

from game_environment import AnalysisError, parse_number


class OpponentError(ValueError):
    pass


FACTORS = {
    "defense": ("Defensive efficiency allowed", "More scoring allowed per possession can indicate a weaker defense, but does not establish a player-specific matchup."),
    "pace": ("Opponent pace", "A faster opponent can create more possessions or plays, though actual game pace can differ."),
    "position": ("Positional matchup", "Position-level results can be affected by player roles, teammates and opponent quality."),
    "similar": ("Similar roles and playstyles", "Results for comparable players are descriptive; similarity and role consistency must be verified."),
    "scheme": ("Scheme-specific evidence", "Scheme tendencies and scheme-specific results may not predict how this opponent defends the player."),
}
FIELDS = ({f"{factor}_{suffix}" for factor in FACTORS
           for suffix in ("definition", "observed", "reference", "observed_n", "reference_n", "direction")}
          | {"threshold", "min_sample", "position", "role", "similar_criteria", "similar_confirmed",
             "scheme_description", "scheme_confirmed", "source", "source_updated_at"})


def analyze_opponent(inputs):
    if not isinstance(inputs, dict) or set(inputs) - FIELDS:
        raise OpponentError("Invalid opponent analysis fields.")
    if any(not isinstance(value, str) or len(value) > 200 for value in inputs.values()):
        raise OpponentError("Inputs must be text of at most 200 characters.")
    values = {key: value.strip() for key, value in inputs.items()}
    numbers = {}
    numeric = ({f"{factor}_{suffix}" for factor in FACTORS
                for suffix in ("observed", "reference", "observed_n", "reference_n")}
               | {"threshold", "min_sample"})
    for key in numeric:
        if values.get(key):
            integer = key.endswith("_n") or key == "min_sample"
            try:
                number = parse_number(values[key], key, 0, integer)
            except AnalysisError as error:
                raise OpponentError(str(error)) from None
            if (integer or key == "threshold") and number == 0:
                raise OpponentError(f"{key} must be greater than zero.")
            numbers[key] = number
    for factor in FACTORS:
        direction = values.get(f"{factor}_direction", "")
        if direction and direction not in ("higher", "lower"):
            raise OpponentError(f"{factor} direction must be higher or lower.")
        if factor in ("defense", "pace") and direction and direction != "higher":
            raise OpponentError(f"{factor} assumes a higher value is favorable.")
    for field, text_field in (("similar_confirmed", "similar_criteria"), ("scheme_confirmed", "scheme_description")):
        confirmation, description = values.get(field, ""), values.get(text_field, "")
        if confirmation and confirmation not in ("confirmed", "unconfirmed"):
            raise OpponentError(f"{field} must be confirmed or unconfirmed.")
        if description and not confirmation:
            raise OpponentError(f"Specify confirmation for {text_field}.")
        if confirmation and not description:
            raise OpponentError(f"Provide {text_field} or clear its confirmation.")
    updated = values.get("source_updated_at", "")
    if updated:
        try:
            timestamp = datetime.datetime.fromisoformat(updated.replace("Z", "+00:00"))
            if timestamp.tzinfo is None or timestamp.utcoffset() is None:
                raise ValueError
        except ValueError:
            raise OpponentError("Source last-updated timestamp must be ISO 8601 with a timezone.") from None

    results = []
    for key, (title, explanation) in FACTORS.items():
        observed = numbers.get(f"{key}_observed")
        reference = numbers.get(f"{key}_reference")
        observed_n = numbers.get(f"{key}_observed_n")
        reference_n = numbers.get(f"{key}_reference_n")
        direction = "higher" if key in ("defense", "pace") else values.get(f"{key}_direction", "")
        definition = values.get(f"{key}_definition", "")
        result = {
            "key": key, "name": title, "definition": definition or None,
            "observed": observed, "reference": reference, "observed_n": observed_n,
            "reference_n": reference_n, "direction": direction or None,
            "relative_change_pct": None, "classification": "Unavailable", "explanation": explanation,
        }
        missing = []
        if observed is None or reference is None:
            missing.append("opponent and reference values")
        if not definition:
            missing.append("metric, unit and sample definition")
        if not direction:
            missing.append("favorable direction")
        if observed_n is None or reference_n is None:
            missing.append("both sample counts")
        if "threshold" not in numbers or "min_sample" not in numbers:
            missing.append("threshold and minimum sample")
        if key == "position" and not values.get("position"):
            missing.append("player position")
        if key == "similar" and (not values.get("role") or not values.get("similar_criteria")):
            missing.append("player role and comparable-player criteria")
        if key == "scheme" and not values.get("scheme_description"):
            missing.append("scheme description")
        if missing:
            result["assessment"] = "Unavailable: provide " + ", ".join(missing) + "."
        elif key == "similar" and values.get("similar_confirmed") != "confirmed":
            result["assessment"] = "Unavailable: comparable-player criteria are unconfirmed."
        elif key == "scheme" and values.get("scheme_confirmed") != "confirmed":
            result["assessment"] = "Unavailable: scheme information is unconfirmed."
        elif reference == 0:
            result["assessment"] = "Unavailable: a zero reference makes relative change undefined."
        else:
            change = ((observed / reference) - 1) * 100
            if not math.isfinite(change):
                raise OpponentError(f"{key} relative change is outside the calculable range.")
            result["relative_change_pct"] = change
            if observed_n < numbers["min_sample"] or reference_n < numbers["min_sample"]:
                result["assessment"] = "Insufficient sample: at least one group is below your minimum."
            else:
                signed_change = change if direction == "higher" else -change
                threshold = numbers["threshold"]
                if signed_change >= threshold or math.isclose(signed_change, threshold, rel_tol=1e-12):
                    result["classification"] = "Favorable"
                elif signed_change <= -threshold or math.isclose(signed_change, -threshold, rel_tol=1e-12):
                    result["classification"] = "Unfavorable"
                else:
                    result["classification"] = "Within threshold"
                result["assessment"] = f"{result['classification']} relative to the supplied reference and threshold."
        results.append(result)
    return {
        "source": values.get("source") or "User-supplied inputs", "source_updated_at": updated or None,
        "analyzed_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "position": values.get("position") or None, "role": values.get("role") or None,
        "similar_criteria": values.get("similar_criteria") or None,
        "similar_confirmed": values.get("similar_confirmed") or None,
        "scheme_description": values.get("scheme_description") or None,
        "scheme_confirmed": values.get("scheme_confirmed") or None,
        "threshold": numbers.get("threshold"), "min_sample": numbers.get("min_sample"),
        "factors": results,
    }
