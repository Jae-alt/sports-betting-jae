"""Chronological, single-player forecasts from manually supplied pregame data."""

import csv
import datetime
import io
import math


class PredictionError(ValueError):
    pass


FEATURES = ("projected_minutes", "opportunity", "opponent", "environment")
COLUMNS = ("game_time", "features_available_at", "settled_at", "actual", "projected_minutes",
           "usage_rate", "opportunity", "opponent", "environment")
INITIAL_TRAIN = 12
MIN_VALIDATION = 10
MIN_HOLDOUT = 6
MIN_RESIDUALS = 20
MAX_ROWS = 1000
RIDGE_PENALTY = 10.0
MODELS = ("historical_mean", "ridge_features")


def parse_time(value, name):
    if not isinstance(value, str) or not value.strip() or len(value) > 200:
        raise PredictionError(f"{name} must be a timezone-qualified ISO 8601 timestamp.")
    try:
        parsed = datetime.datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError
        return parsed.astimezone(datetime.timezone.utc)
    except (ValueError, OverflowError):
        raise PredictionError(f"{name} must be a timezone-qualified ISO 8601 timestamp.") from None


def number(value, name):
    if not isinstance(value, str) or not value.strip() or len(value) > 200:
        raise PredictionError(f"{name} must be a finite number.")
    try:
        parsed = float(value)
    except ValueError:
        raise PredictionError(f"{name} must be a finite number.") from None
    if not math.isfinite(parsed) or abs(parsed) > 1_000_000:
        raise PredictionError(f"{name} must be finite and at most 1,000,000 in magnitude.")
    return parsed


def read_history(raw, nonnegative, integer, as_of):
    if not isinstance(raw, str) or not raw.strip() or len(raw) > 500_000:
        raise PredictionError("Provide CSV history of at most 500,000 characters.")
    try:
        reader = csv.DictReader(io.StringIO(raw, newline=""), strict=True)
        if reader.fieldnames != list(COLUMNS):
            raise PredictionError("CSV header must be exactly: " + ",".join(COLUMNS))
        rows = []
        usage_supplied = None
        for row in reader:
            if len(rows) >= MAX_ROWS:
                raise PredictionError(f"CSV may contain at most {MAX_ROWS} games.")
            if None in row or any(value is None for value in row.values()):
                raise PredictionError(f"Every CSV row must contain exactly {len(COLUMNS)} fields.")
            when = parse_time(row["game_time"], f"Game {len(rows) + 1} time")
            if rows and when <= rows[-1]["time"]:
                raise PredictionError("Game timestamps must be strictly increasing and unique.")
            available_at = parse_time(row["features_available_at"], f"Game {len(rows) + 1} feature availability time")
            settled_at = parse_time(row["settled_at"], f"Game {len(rows) + 1} settlement time")
            if available_at >= when:
                raise PredictionError("Historical features must be available strictly before their game starts.")
            if settled_at <= when or settled_at > as_of:
                raise PredictionError("Historical outcomes must settle after game start and no later than analysis time.")
            if rows and rows[-1]["settled_at"] >= when:
                raise PredictionError("Each historical outcome must settle before the next game starts.")
            actual = number(row["actual"], f"Game {len(rows) + 1} actual")
            row_usage = bool(row["usage_rate"].strip())
            if usage_supplied is None:
                usage_supplied = row_usage
            elif row_usage != usage_supplied:
                raise PredictionError("Usage rate must be provided for every historical game or omitted from all of them.")
            features = [number(row[key], f"Game {len(rows) + 1} {key}") for key in FEATURES]
            if row_usage:
                usage = number(row["usage_rate"], f"Game {len(rows) + 1} usage rate")
                if not 0 <= usage <= 100:
                    raise PredictionError("Projected usage rate must be between 0 and 100 percent.")
                features.append(usage)
            if nonnegative and actual < 0:
                raise PredictionError("Actual values must be non-negative for this statistic.")
            if integer and not actual.is_integer():
                raise PredictionError("Actual values must be whole numbers for an integer statistic.")
            if features[0] < 0:
                raise PredictionError("Projected minutes must be non-negative.")
            rows.append({"time": when, "settled_at": settled_at, "actual": actual, "features": features})
    except csv.Error as error:
        raise PredictionError(f"Invalid CSV: {error}") from None
    holdout = max(MIN_HOLDOUT, len(rows) // 5)
    if len(rows) - holdout - INITIAL_TRAIN < MIN_VALIDATION:
        raise PredictionError("Insufficient history: need 12 initial training games, at least 10 validation games, and a holdout of at least 6 games or 20%, whichever is larger.")
    return rows, holdout, usage_supplied


def solve(matrix, vector):
    """Solve the small positive-definite ridge system by Gaussian elimination."""
    n = len(vector)
    augmented = [matrix[i][:] + [vector[i]] for i in range(n)]
    for column in range(n):
        pivot = max(range(column, n), key=lambda row: abs(augmented[row][column]))
        augmented[column], augmented[pivot] = augmented[pivot], augmented[column]
        divisor = augmented[column][column]
        if divisor == 0 or not math.isfinite(divisor):
            raise PredictionError("Unable to fit the feature model to this data.")
        for j in range(column, n + 1):
            augmented[column][j] /= divisor
        for i in range(column + 1, n):
            multiplier = augmented[i][column]
            for j in range(column, n + 1):
                augmented[i][j] -= multiplier * augmented[column][j]
    solution = [0.0] * n
    for i in range(n - 1, -1, -1):
        solution[i] = augmented[i][n] - sum(augmented[i][j] * solution[j] for j in range(i + 1, n))
    return solution


def model_predict(model, train, features, nonnegative):
    target_mean = sum(row["actual"] for row in train) / len(train)
    if model == "historical_mean":
        prediction = target_mean
    else:
        feature_count = len(features)
        means = [sum(row["features"][j] for row in train) / len(train) for j in range(feature_count)]
        scales = [math.sqrt(sum((row["features"][j] - means[j]) ** 2 for row in train) / len(train))
                  for j in range(feature_count)]
        scales = [scale if scale > 0 else 1.0 for scale in scales]
        vectors = [[(row["features"][j] - means[j]) / scales[j] for j in range(feature_count)]
                   for row in train]
        matrix = [[sum(vector[i] * vector[j] for vector in vectors) + (RIDGE_PENALTY if i == j else 0)
                   for j in range(feature_count)] for i in range(feature_count)]
        target = [sum(vector[i] * (row["actual"] - target_mean) for vector, row in zip(vectors, train))
                  for i in range(feature_count)]
        coefficients = solve(matrix, target)
        prediction = target_mean + sum(coefficients[j] * (features[j] - means[j]) / scales[j]
                                       for j in range(feature_count))
    if not math.isfinite(prediction):
        raise PredictionError("Model produced an invalid prediction; check the input scales.")
    return max(0.0, prediction) if nonnegative else prediction


def rounded(value):
    return math.floor(value + 0.5) if value >= 0 else math.ceil(value - 0.5)


def scenarios(prediction, residuals, nonnegative, integer):
    outcomes = [prediction + residual for residual in residuals]
    if nonnegative:
        outcomes = [max(0.0, outcome) for outcome in outcomes]
    if integer:
        outcomes = [rounded(outcome) for outcome in outcomes]
    return sorted(outcomes)


def interval_90(outcomes):
    n = len(outcomes)
    return {"level": 0.90, "lower": outcomes[math.ceil(0.05 * n) - 1],
            "upper": outcomes[math.ceil(0.95 * n) - 1]}


def evaluate_prediction(inputs):
    fields = {"history_csv", "game_time", "line", "statistic", "nonnegative", "integer",
              "source", "source_updated_at", "opportunity_definition", "opponent_definition",
              "environment_definition", "usage_rate", "features_available_at", *FEATURES}
    if not isinstance(inputs, dict) or set(inputs) - fields:
        raise PredictionError("Invalid prediction fields.")
    if any(not isinstance(value, str) for value in inputs.values()):
        raise PredictionError("Prediction inputs must be strings.")
    for field in ("statistic", "opportunity_definition", "opponent_definition", "environment_definition"):
        if not inputs.get(field, "").strip() or len(inputs[field]) > 200:
            raise PredictionError(f"{field} is required and must be at most 200 characters.")
    source = inputs.get("source", "").strip()
    if len(source) > 200:
        raise PredictionError("Source must be at most 200 characters.")
    updated = inputs.get("source_updated_at", "").strip()
    if updated:
        parse_time(updated, "Source timestamp")
    for field in ("nonnegative", "integer"):
        if inputs.get(field) not in ("yes", "no"):
            raise PredictionError(f"Specify yes or no for {field}.")
    nonnegative = inputs["nonnegative"] == "yes"
    integer = inputs["integer"] == "yes"
    line = number(inputs.get("line", ""), "Line")
    future_time = parse_time(inputs.get("game_time", ""), "Target game time")
    now = datetime.datetime.now(datetime.timezone.utc)
    target_available = parse_time(inputs.get("features_available_at", ""), "Target feature availability time")
    if target_available >= future_time or target_available > now:
        raise PredictionError("Target features must be available before the target game and no later than analysis time.")
    features = [number(inputs.get(key, ""), key) for key in FEATURES]
    if features[0] < 0:
        raise PredictionError("Projected minutes must be non-negative.")
    rows, holdout_size, usage_supplied = read_history(inputs.get("history_csv", ""), nonnegative, integer, now)
    future_usage = inputs.get("usage_rate", "").strip()
    if bool(future_usage) != usage_supplied:
        raise PredictionError("Usage rate must be supplied for all historical games and the target game, or omitted for all.")
    if usage_supplied:
        usage = number(future_usage, "usage_rate")
        if not 0 <= usage <= 100:
            raise PredictionError("Projected usage rate must be between 0 and 100 percent.")
        features.append(usage)
    if future_time <= rows[-1]["settled_at"]:
        raise PredictionError("The final historical outcome must settle before the target game.")
    split = len(rows) - holdout_size

    validation = {}
    errors = {}
    for model in MODELS:
        residuals = []
        for i in range(INITIAL_TRAIN, split):
            predicted = model_predict(model, rows[:i], rows[i]["features"], nonnegative)
            residuals.append(rows[i]["actual"] - predicted)
        errors[model] = residuals
        validation[model] = {"games": len(residuals), "mae": sum(abs(error) for error in residuals) / len(residuals)}
    selected = min(MODELS, key=lambda model: validation[model]["mae"])

    holdout_errors = []
    covered = evaluated_intervals = 0
    for i in range(split, len(rows)):
        predicted = model_predict(selected, rows[:i], rows[i]["features"], nonnegative)
        prior_residuals = errors[selected] + holdout_errors
        if len(prior_residuals) >= MIN_RESIDUALS:
            bounds = interval_90(scenarios(predicted, prior_residuals, nonnegative, integer))
            evaluated_intervals += 1
            covered += bounds["lower"] <= rows[i]["actual"] <= bounds["upper"]
        holdout_errors.append(rows[i]["actual"] - predicted)
    residuals = errors[selected] + holdout_errors
    projected = model_predict(selected, rows, features, nonnegative)
    warnings = []
    if selected == "historical_mean":
        warnings.append("The selected historical-mean model does not use the supplied projected features.")
    else:
        feature_names = (*FEATURES, "usage_rate") if usage_supplied else FEATURES
        for index, key in enumerate(feature_names):
            past_values = [row["features"][index] for row in rows]
            if not min(past_values) <= features[index] <= max(past_values):
                warnings.append(f"{key} is outside its historical range; the feature model is extrapolating.")
    probabilities = None
    interval = None
    if len(residuals) >= MIN_RESIDUALS:
        outcomes = scenarios(projected, residuals, nonnegative, integer)
        n = len(outcomes)
        over = sum(outcome > line for outcome in outcomes)
        under = sum(outcome < line for outcome in outcomes)
        push = n - over - under
        probabilities = {"over": over / n, "under": under / n, "push": push / n}
        interval = interval_90(outcomes)
    else:
        warnings.append(f"At least {MIN_RESIDUALS} out-of-sample residuals are required for probabilities and intervals.")
    return {
        "statistic": inputs["statistic"].strip(), "source": source or "User-supplied inputs",
        "source_updated_at": updated or None,
        "analyzed_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "selected_model": selected, "projected": projected, "line": line,
        "validation": validation,
        "holdout": {"games": len(holdout_errors), "mae": sum(abs(error) for error in holdout_errors) / len(holdout_errors),
                    "interval_games": evaluated_intervals,
                    "interval_coverage": covered / evaluated_intervals if evaluated_intervals else None},
        "calibration_residuals": len(residuals), "probabilities": probabilities, "interval": interval,
        "warnings": warnings,
    }
