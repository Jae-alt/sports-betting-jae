"""Transparent game-context analysis using user-supplied inputs."""

import datetime
import math


class AnalysisError(ValueError):
    pass


NUMBER_FIELDS = {
    "pace": (0, False),
    "pace_baseline": (0, False),
    "total": (0, False),
    "total_baseline": (0, False),
    "home_spread": (None, False),
    "large_spread": (0, False),
    "home_wins": (0, True),
    "home_draws": (0, True),
    "home_losses": (0, True),
    "away_wins": (0, True),
    "away_draws": (0, True),
    "away_losses": (0, True),
}
DATE_FIELDS = ("game_date", "home_previous_date", "away_previous_date")
ALLOWED_FIELDS = set(NUMBER_FIELDS) | set(DATE_FIELDS) | {"source", "source_updated_at"}


def parse_number(raw, name, minimum, integer):
    try:
        value = float(raw)
    except (ValueError, TypeError, OverflowError):
        raise AnalysisError(f"{name} must be a valid number.") from None
    if not math.isfinite(value) or abs(value) > 1_000_000:
        raise AnalysisError(f"{name} must be finite and at most 1,000,000 in magnitude.")
    if minimum is not None and value < minimum:
        raise AnalysisError(f"{name} must be non-negative.")
    if integer and (not value.is_integer() or value > 10000):
        raise AnalysisError(f"{name} must be a whole number between 0 and 10,000.")
    return int(value) if integer else value


def analyze(inputs):
    if not isinstance(inputs, dict) or any(key not in ALLOWED_FIELDS for key in inputs):
        raise AnalysisError("Invalid analysis fields.")
    if any(not isinstance(value, str) for value in inputs.values()):
        raise AnalysisError("Analysis inputs must be strings.")
    values = {key: value.strip() for key, value in inputs.items()}
    if any(len(value) > 200 for value in values.values()):
        raise AnalysisError("Each field must be at most 200 characters.")
    numbers = {}
    for field, (minimum, integer) in NUMBER_FIELDS.items():
        if values.get(field):
            numbers[field] = parse_number(values[field], field, minimum, integer)
    if numbers.get("large_spread") == 0:
        raise AnalysisError("large_spread must be greater than zero.")
    dates = {}
    for field in DATE_FIELDS:
        if values.get(field):
            try:
                date = datetime.date.fromisoformat(values[field])
                if date.isoformat() != values[field]:
                    raise ValueError
                dates[field] = date
            except ValueError:
                raise AnalysisError(f"{field} must be a valid YYYY-MM-DD date.") from None
    updated = values.get("source_updated_at")
    if updated:
        try:
            timestamp = datetime.datetime.fromisoformat(updated.replace("Z", "+00:00"))
            if timestamp.tzinfo is None or timestamp.utcoffset() is None:
                raise ValueError
        except ValueError:
            raise AnalysisError("Source last-updated timestamp must be ISO 8601 with a timezone.") from None
    factors = []

    def add(name, assessment, explanation):
        factors.append({"name": name, "assessment": assessment, "explanation": explanation})

    def compare(field, baseline, unit):
        if field not in numbers:
            return "Unavailable: no projection supplied."
        value = numbers[field]
        if baseline not in numbers:
            return f"{value:g} {unit}; no baseline supplied for comparison."
        reference = numbers[baseline]
        relation = "above" if value > reference else "below" if value < reference else "equal to"
        return f"{value:g} {unit}, {relation} the supplied baseline of {reference:g}."

    add("Projected pace", compare("pace", "pace_baseline", "pace units"),
        "A faster pace can create more possessions or plays and counting-stat opportunities; "
        "a slower pace can reduce them. Compare like-for-like units for the same sport.")
    add("Game total", compare("total", "total_baseline", "points/goals"),
        "A higher total can indicate more scoring opportunities, but not every player benefits equally.")
    spread = numbers.get("home_spread")
    threshold = numbers.get("large_spread")
    if spread is None:
        spread_text = "Unavailable: no home spread supplied."
        risk = competitive = "Unavailable: no home spread supplied."
    else:
        if spread < 0:
            spread_text = f"Home {spread:g}; home is the market favorite by {abs(spread):g}."
        elif spread > 0:
            spread_text = f"Home +{spread:g}; away is the market favorite by {spread:g}."
        else:
            spread_text = "Home 0; the market spread is even."
        if threshold is None:
            risk = competitive = "Unavailable: provide a sport-appropriate large-spread threshold."
        elif abs(spread) >= threshold:
            risk = f"Elevated relative to your {threshold:g}-point/goal threshold."
            competitive = f"Less competitive relative to your {threshold:g}-point/goal threshold."
        else:
            risk = f"Lower relative to your {threshold:g}-point/goal threshold; a blowout remains possible."
            competitive = f"More competitive relative to your {threshold:g}-point/goal threshold."
    add("Spread", spread_text,
        "The spread reflects a market expectation, not a guaranteed result. Game script can shift player usage.")
    add("Blowout risk", risk,
        "A lopsided game can reduce starters' late playing time and increase reserve opportunities; rotations vary.")
    add("Projected competitiveness", competitive,
        "Closer games may keep starters involved longer; a close spread does not guarantee a close game.")

    for side in ("home", "away"):
        fields = [f"{side}_{result}" for result in ("wins", "draws", "losses")]
        if all(field in numbers for field in fields):
            wins, draws, losses = (numbers[field] for field in fields)
            games = wins + draws + losses
            assessment = (f"{wins} wins, {draws} draws, {losses} losses in {games} games; "
                          + (f"win rate {wins / games:.1%}." if games else "win rate unavailable: no games."))
        else:
            assessment = "Unavailable: provide wins, draws and losses, including zeroes."
        add(f"{side.title()} performance", assessment,
            f"The supplied {side} venue record is context, not a forecast of player performance. "
            "Team strength and game script can affect possession and playing time.")

        previous = dates.get(f"{side}_previous_date")
        game = dates.get("game_date")
        if previous and game:
            difference = (game - previous).days
            if difference <= 0:
                raise AnalysisError(f"{side.title()} previous game date must precede the game date.")
            rest = difference - 1
            rest_text = f"{rest} calendar rest day(s) between games."
            back_to_back = "Yes: consecutive calendar dates." if rest == 0 else "No: at least one calendar rest day."
        else:
            rest_text = back_to_back = "Unavailable: provide the game and previous game dates."
        add(f"{side.title()} rest days", rest_text,
            "Less rest can affect fatigue, pace, rotations or availability, but effects vary by player and team.")
        add(f"{side.title()} back-to-back", back_to_back,
            "Consecutive-date games may lead to fatigue or minutes management; verify lineup and availability.")

    return {
        "source": values.get("source") or "User-supplied inputs",
        "source_updated_at": updated or None,
        "analyzed_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "factors": factors,
    }
