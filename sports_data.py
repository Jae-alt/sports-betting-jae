"""On-demand access to documented BALLDONTLIE endpoints."""

import datetime
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request


SOURCE = "BALLDONTLIE"
BASE_URL = "https://api.balldontlie.io"
MAX_RESPONSE_BYTES = 8 * 1024 * 1024


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch_response(request):
    return urllib.request.build_opener(NoRedirect()).open(request, timeout=15)


# Query parameter names intentionally follow each league's documented API.
LEAGUES = {
    "nba": {"name": "NBA", "prefix": "/nba/v1", "kind": "basketball"},
    "nfl": {"name": "NFL", "prefix": "/nfl/v1", "kind": "football"},
    "nhl": {"name": "NHL", "prefix": "/nhl/v1", "kind": "hockey"},
    "epl": {"name": "Premier League", "prefix": "/epl/v2", "kind": "soccer"},
    "laliga": {"name": "La Liga", "prefix": "/laliga/v1", "kind": "soccer"},
    "seriea": {"name": "Serie A", "prefix": "/seriea/v1", "kind": "soccer"},
    "bundesliga": {"name": "Bundesliga", "prefix": "/bundesliga/v1", "kind": "soccer"},
    "ligue1": {"name": "Ligue 1", "prefix": "/ligue1/v1", "kind": "soccer"},
    "mls": {"name": "MLS", "prefix": "/mls/v1", "kind": "soccer"},
    "ucl": {"name": "Champions League", "prefix": "/ucl/v1", "kind": "soccer"},
    "cs": {"name": "Counter-Strike 2", "prefix": "/cs/v1", "kind": "cs"},
    "lol": {"name": "League of Legends", "prefix": "/lol/v1", "kind": "lol"},
    "valorant": {"name": "Valorant", "prefix": "/valorant/v1", "kind": "valorant"},
}

DATASETS = {
    "players": "Player search",
    "schedule": "Schedules and game results",
    "stats": "Player statistics / historical game logs",
    "injuries": "Injuries",
    "props": "Sportsbook player props",
}

FIELDS = {
    "search": "Player name",
    "date": "Date (YYYY-MM-DD)",
    "season": "Season start year",
    "player_id": "Player ID",
    "game_id": "Game / match ID",
}


class DataError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def endpoint(league, dataset):
    """Return endpoint, supported input mappings, required inputs, pagination."""
    kind, prefix = league["kind"], league["prefix"]
    if dataset == "players":
        return prefix + "/players", {"search": "name" if kind == "hockey" else "search"}, ("search",), True
    if dataset == "schedule":
        path = "/games" if kind in ("basketball", "football", "hockey") else "/matches"
        if kind == "lol":
            fields = {}
        elif kind == "soccer":
            fields = {"date": "dates[]", "season": "season"}
        elif kind in ("cs", "valorant"):
            fields = {"date": "dates[]"}
        elif kind == "hockey":
            fields = {"date": "dates[]", "season": "seasons[]"}
        else:
            fields = {"date": "dates[]", "season": "seasons[]"}
        return prefix + path, fields, (), True
    if dataset == "injuries" and kind not in ("cs", "lol", "valorant"):
        return prefix + "/player_injuries", {}, (), kind != "hockey"
    if dataset == "props" and kind not in ("cs", "lol", "valorant"):
        path = "/nba/v2/odds/player_props" if kind == "basketball" else prefix + "/odds/player_props"
        return path, {"game_id": "match_id" if kind == "soccer" else "game_id"}, ("game_id",), False
    if dataset == "stats":
        if kind in ("basketball", "football"):
            return prefix + "/stats", {"player_id": "player_ids[]", "season": "seasons[]"}, ("player_id",), True
        if kind == "hockey":
            return prefix + "/box_scores", {"player_id": "player_ids[]", "season": "season"}, ("player_id",), True
        if kind == "soccer":
            return prefix + "/player_match_stats", {"player_id": "player_ids[]", "game_id": "match_ids[]"}, ("player_id",), True
        if kind in ("cs", "valorant"):
            return prefix + "/player_match_stats", {"game_id": "match_id"}, ("game_id",), False
        if kind == "lol":
            return prefix + "/player_match_map_stats", {"player_id": "player_id"}, ("player_id",), True
    raise DataError("This data category is not supported by the selected provider for this league.", 404)


def capabilities():
    result = []
    for key, league in LEAGUES.items():
        datasets = {}
        for dataset, label in DATASETS.items():
            try:
                _, fields, required, paginated = endpoint(league, dataset)
            except DataError:
                continue
            datasets[dataset] = {
                "label": label,
                "fields": [{"name": name, "label": FIELDS[name], "required": name in required}
                           for name in fields],
                "paginated": paginated,
            }
        result.append({"id": key, "name": league["name"], "datasets": datasets})
    return result


def validate(value, field):
    if field in ("player_id", "game_id", "cursor"):
        if not re.fullmatch(r"[1-9][0-9]{0,15}", value):
            raise DataError(f"{field} must be a positive numeric ID.")
    elif field == "season":
        if not re.fullmatch(r"[0-9]{4}", value):
            raise DataError("Season must be a four-digit year.")
    elif field == "date":
        try:
            if datetime.date.fromisoformat(value).isoformat() != value:
                raise ValueError
        except ValueError:
            raise DataError("Date must be a valid YYYY-MM-DD date.") from None
    elif field == "search" and (len(value) > 100 or not value.strip()):
        raise DataError("Player search must contain 1 to 100 characters.")


def fetch_data(league_id, dataset, inputs, api_key=None):
    if league_id not in LEAGUES or dataset not in DATASETS:
        raise DataError("Unknown league or data category.")
    path, fields, required, paginated = endpoint(LEAGUES[league_id], dataset)
    if any(field not in fields and field != "cursor" for field in inputs):
        raise DataError("Unsupported filter for this data category.")
    for field in required:
        if not inputs.get(field):
            raise DataError(f"{FIELDS[field]} is required.")
    params = {}
    for field, value in inputs.items():
        if not isinstance(value, str) or not value:
            raise DataError(f"{field} cannot be empty.")
        if field == "cursor" and not paginated:
            raise DataError("This endpoint does not support pagination.")
        validate(value, field)
        params["cursor" if field == "cursor" else fields[field]] = value
    if paginated:
        params["per_page"] = "25"
    key = api_key if api_key is not None else os.environ.get("BALLDONTLIE_API_KEY")
    if not key:
        raise DataError("Set BALLDONTLIE_API_KEY on the server to retrieve data.", 503)
    url = BASE_URL + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    request = urllib.request.Request(url, headers={"Authorization": key, "Accept": "application/json"})
    try:
        with fetch_response(request) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
            if len(raw) > MAX_RESPONSE_BYTES:
                raise DataError("Provider response exceeds the size limit.", 502)
            payload = json.loads(raw)
    except urllib.error.HTTPError as error:
        if error.code == 401 or error.code == 403:
            message = "Provider rejected the key or your subscription does not include this endpoint."
        elif error.code == 429:
            message = "Provider rate limit reached. Try again later."
        else:
            message = f"Provider returned HTTP {error.code}."
        error.close()
        raise DataError(message, 502) from None
    except (urllib.error.URLError, TimeoutError, OSError):
        raise DataError("Could not reach the provider; try again later.", 502) from None
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise DataError("Provider returned invalid JSON.", 502) from None
    if not isinstance(payload, dict) or "data" not in payload or not isinstance(payload["data"], (list, dict)):
        raise DataError("Provider returned an unexpected response.", 502)
    meta = payload.get("meta")
    if meta is not None and not isinstance(meta, dict):
        raise DataError("Provider returned invalid pagination metadata.", 502)
    cursor = meta.get("next_cursor") if meta else None
    if cursor is not None and not re.fullmatch(r"[1-9][0-9]{0,15}", str(cursor)):
        raise DataError("Provider returned an invalid pagination cursor.", 502)
    return {
        "source": SOURCE,
        "source_updated_at": None,
        "retrieved_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "league": LEAGUES[league_id]["name"],
        "dataset": DATASETS[dataset],
        "data": payload["data"],
        "next_cursor": str(cursor) if cursor is not None else None,
    }
