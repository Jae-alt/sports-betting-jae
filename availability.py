"""User-supplied availability records and descriptive historical comparisons."""

import datetime
import json
import math
import os
import tempfile
import threading
from pathlib import Path

class AvailabilityError(ValueError):
    pass


class StorageError(Exception):
    pass


CURRENT_FIELDS = {
    "injury": "Injury",
    "status": "Availability / questionable status",
    "lineup": "Starting lineup",
    "rotation": "Rotation changes",
    "restriction": "Minutes restriction",
}
STORE = Path(__file__).resolve().parent / "availability-data.json"
LOCK = threading.Lock()


def text(value, field, required=False):
    if not isinstance(value, str) or len(value) > 200:
        raise AvailabilityError(f"{field} must be text of at most 200 characters.")
    value = value.strip()
    if required and not value:
        raise AvailabilityError(f"{field} is required.")
    return value


def fields(value, allowed, label):
    if not isinstance(value, dict) or set(value) - set(allowed):
        raise AvailabilityError(f"Invalid {label} fields.")


def confirmation(value, label):
    if not isinstance(value, bool):
        raise AvailabilityError(f"{label} must be explicitly confirmed or unconfirmed.")
    return value


def number(value, field, minimum=None, maximum=None):
    if value is None or value == "":
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise AvailabilityError(f"{field} must be a number or omitted.")
    try:
        valid = math.isfinite(value) and abs(value) <= 1_000_000
    except OverflowError:
        valid = False
    if not valid or (minimum is not None and value < minimum) or (maximum is not None and value > maximum):
        raise AvailabilityError(f"{field} is outside the permitted range.")
    return value


def analyze(data):
    fields(data, {"player", "source", "source_updated_at", "production_label", "current", "teammates", "logs"}, "availability")
    player = text(data.get("player", ""), "Player", True)
    source = text(data.get("source", ""), "Source") or "User-supplied inputs"
    updated = text(data.get("source_updated_at", ""), "Source timestamp")
    if updated:
        try:
            stamp = datetime.datetime.fromisoformat(updated.replace("Z", "+00:00"))
            if stamp.tzinfo is None or stamp.utcoffset() is None:
                raise ValueError
        except ValueError:
            raise AvailabilityError("Source timestamp must be ISO 8601 with a timezone.") from None
    production_label = text(data.get("production_label", ""), "Production metric")
    current = data.get("current", {})
    fields(current, CURRENT_FIELDS, "current status")
    statuses = []
    for key, label in CURRENT_FIELDS.items():
        if key not in current:
            statuses.append({"name": label, "value": None, "confirmed": None})
            continue
        entry = current[key]
        fields(entry, {"value", "confirmed"}, label)
        statuses.append({
            "name": label, "value": text(entry.get("value", ""), label, True),
            "confirmed": confirmation(entry.get("confirmed"), label),
        })

    teammates = data.get("teammates", [])
    logs = data.get("logs", [])
    if not isinstance(teammates, list) or len(teammates) > 100:
        raise AvailabilityError("Teammates must be a list of at most 100 entries.")
    if not isinstance(logs, list) or len(logs) > 1000:
        raise AvailabilityError("Game observations must be a list of at most 1,000 entries.")
    names = {}
    seen_current = set()
    normalized_teammates = []
    for item in teammates:
        fields(item, {"name", "status", "confirmed"}, "teammate")
        name = text(item.get("name", ""), "Teammate name", True)
        key = name.casefold()
        if key in seen_current:
            raise AvailabilityError("Duplicate current teammate name.")
        seen_current.add(key)
        names[key] = name
        normalized_teammates.append({
            "name": name, "status": text(item.get("status", ""), "Teammate status", True),
            "confirmed": confirmation(item.get("confirmed"), "Teammate status"),
        })

    observations = []
    seen_games = set()
    for item in logs:
        fields(item, {"game_id", "teammate", "availability", "availability_confirmed",
                      "stats_confirmed", "minutes", "usage", "production"}, "game observation")
        game_id = text(item.get("game_id", ""), "Game ID", True)
        teammate = text(item.get("teammate", ""), "Historical teammate name", True)
        key = teammate.casefold()
        if (game_id.casefold(), key) in seen_games:
            raise AvailabilityError("Duplicate game ID for the same teammate.")
        seen_games.add((game_id.casefold(), key))
        names.setdefault(key, teammate)
        availability = item.get("availability")
        if availability not in ("available", "unavailable", "unknown"):
            raise AvailabilityError("Historical teammate availability must be available, unavailable or unknown.")
        availability_confirmed = confirmation(item.get("availability_confirmed"), "Historical availability")
        stats_confirmed = confirmation(item.get("stats_confirmed"), "Historical stats")
        metrics = {
            "minutes": number(item.get("minutes"), "Minutes", 0),
            "usage": number(item.get("usage"), "Usage percentage", 0, 100),
            "production": number(item.get("production"), "Production"),
        }
        if all(value is None for value in metrics.values()):
            raise AvailabilityError("Each game observation must include at least one metric.")
        if metrics["production"] is not None and not production_label:
            raise AvailabilityError("Provide a production metric and unit before entering production values.")
        observations.append({"game_id": game_id, "teammate": teammate, "availability": availability,
                             "availability_confirmed": availability_confirmed,
                             "stats_confirmed": stats_confirmed, **metrics})

    comparisons = []
    for key, name in names.items():
        relevant = [row for row in observations if row["teammate"].casefold() == key]
        eligible = [row for row in relevant if row["availability_confirmed"] and row["stats_confirmed"]
                    and row["availability"] != "unknown"]
        metrics = {}
        for metric in ("minutes", "usage", "production"):
            groups = {}
            for group in ("available", "unavailable"):
                samples = [row[metric] for row in eligible if row["availability"] == group
                           and row[metric] is not None]
                groups[group] = {"count": len(samples),
                                 "mean": sum(samples) / len(samples) if samples else None}
            groups["difference"] = (groups["unavailable"]["mean"] - groups["available"]["mean"]
                                    if groups["unavailable"]["mean"] is not None
                                    and groups["available"]["mean"] is not None else None)
            metrics[metric] = groups
        comparisons.append({"teammate": name, "observations": len(relevant),
                            "excluded": len(relevant) - len(eligible), "metrics": metrics})
    return {
        "player": player, "source": source, "source_updated_at": updated or None,
        "analyzed_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "production_label": production_label or None, "current": statuses,
        "teammates": normalized_teammates, "observations": observations, "comparisons": comparisons,
    }


def load_records():
    if not STORE.exists():
        return {}
    try:
        with STORE.open(encoding="utf-8") as file:
            records = json.load(file)
    except (ValueError, UnicodeDecodeError) as error:
        raise StorageError("Saved availability data is invalid.") from error
    if not isinstance(records, dict) or any(not isinstance(value, dict) for value in records.values()):
        raise StorageError("Saved availability data has an invalid format.")
    return records


def list_records():
    with LOCK:
        records = load_records()
        return sorted(records, key=str.casefold)


def get_record(player):
    with LOCK:
        records = load_records()
        record = records.get(player)
        if record is not None:
            try:
                analyze(record)
            except AvailabilityError as error:
                raise StorageError("Saved availability data has an invalid format.") from error
        return record


def save_record(data):
    result = analyze(data)
    player = result["player"]
    with LOCK:
        records = load_records()
        existing = next((name for name in records if name.casefold() == player.casefold()), None)
        if existing and existing != player:
            raise AvailabilityError(f"Player already exists as {existing}; use that exact name to update.")
        records[player] = data
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=STORE.parent, delete=False) as file:
                temporary = file.name
                json.dump(records, file, ensure_ascii=False, allow_nan=False)
                file.flush()
                os.fsync(file.fileno())
            os.replace(temporary, STORE)
        finally:
            if temporary and os.path.exists(temporary):
                os.unlink(temporary)
    return result
