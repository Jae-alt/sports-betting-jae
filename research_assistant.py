"""NBA prop corroboration and constrained, locally hosted research assistance."""

import datetime
import http.client
import json
import os
import re
import urllib.parse

from availability import AvailabilityError, analyze as analyze_availability
from game_environment import AnalysisError, analyze as analyze_environment
from opponent import OpponentError, analyze_opponent
from opportunity import OpportunityError, analyze_opportunities
from prediction import PredictionError, evaluate_prediction, parse_time
from sports_data import DataError, fetch_data


class ResearchError(ValueError):
    pass


PHASES = ("data", "environment", "availability", "opportunity", "opponent", "prediction")
MARKETS = {"points": "player_points", "rebounds": "player_rebounds", "assists": "player_assists",
           "threes": "player_threes", "steals": "player_steals", "blocks": "player_blocks"}
BOOKS = ("draftkings", "betmgm", "betrivers")


def read_json(connection, method, path, body=None, headers=None, limit=2_000_000):
    try:
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        if response.status != 200:
            raise ResearchError(f"Data or model service returned HTTP {response.status}.")
        raw = response.read(limit + 1)
        if len(raw) > limit:
            raise ResearchError("Data or model service response exceeds the size limit.")
        return json.loads(raw)
    except (OSError, http.client.HTTPException):
        raise ResearchError("Could not reach the data or model service.") from None
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise ResearchError("Data or model service returned invalid JSON.") from None
    finally:
        connection.close()


def odds_request(path, params):
    key = os.environ.get("ODDS_API_KEY", "").strip()
    if not key:
        raise ResearchError("Set ODDS_API_KEY on the server to corroborate the quote.")
    query = urllib.parse.urlencode({"apiKey": key, **params})
    try:
        return read_json(http.client.HTTPSConnection("api.the-odds-api.com", timeout=15), "GET", f"{path}?{query}")
    except ResearchError as error:
        raise ResearchError(f"The Odds API: {error}") from None


def odds_event(event_id, market, book):
    return odds_request(f"/v4/sports/basketball_nba/events/{event_id}/odds",
                        {"regions": "us", "bookmakers": book, "markets": market, "oddsFormat": "american"})


def nba_events():
    events = odds_request("/v4/sports/basketball_nba/events", {})
    if not isinstance(events, list) or len(events) > 500:
        raise ResearchError("The Odds API returned an invalid event list.")
    result = []
    now = datetime.datetime.now(datetime.timezone.utc)
    for event in events:
        if not isinstance(event, dict) or not isinstance(event.get("id"), str) or not re.fullmatch(r"[a-f0-9]{32}", event["id"]) or \
           event.get("sport_key") != "basketball_nba" or any(
               not isinstance(event.get(key), str) or not event[key].strip() for key in ("home_team", "away_team")
           ):
            raise ResearchError("The Odds API returned an invalid NBA event.")
        start = timestamp(event.get("commence_time"), "The Odds API game time")
        if start > now:
            result.append({key: event[key] for key in ("id", "home_team", "away_team", "commence_time")})
    return {"source": "The Odds API", "retrieved_at": now.isoformat(), "events": result}


def all_pages(dataset, filters):
    rows = []
    seen = set()
    result = None
    for _ in range(10):
        try:
            result = fetch_data("nba", dataset, filters)
        except DataError as error:
            raise ResearchError(f"BALLDONTLIE: {error}") from None
        if not isinstance(result.get("data"), list):
            raise ResearchError(f"BALLDONTLIE returned invalid {dataset} records.")
        rows.extend(result["data"])
        cursor = result.get("next_cursor")
        if not cursor:
            return rows, result["retrieved_at"]
        if cursor in seen:
            raise ResearchError("BALLDONTLIE returned a repeated pagination cursor.")
        seen.add(cursor)
        filters = {**filters, "cursor": cursor}
    raise ResearchError(f"BALLDONTLIE {dataset} search exceeds ten pages; refine the search.")


def normalized_name(value):
    return " ".join(value.split()).casefold() if isinstance(value, str) else ""


def unique(values, label):
    if len(values) != 1:
        raise ResearchError(f"{label} is missing or ambiguous; independent corroboration failed.")
    return values[0]


def timestamp(value, label):
    try:
        return parse_time(value, label)
    except PredictionError as error:
        raise ResearchError(str(error)) from None


def corroborate(data, prediction, player_name):
    game_id, player_id, event_id = data.get("game_id"), data.get("player_id"), data.get("odds_event_id")
    if not isinstance(game_id, str) or not re.fullmatch(r"[1-9][0-9]{0,15}", game_id):
        raise ResearchError("BALLDONTLIE game ID must be a positive numeric ID.")
    if not isinstance(player_id, str) or not re.fullmatch(r"[1-9][0-9]{0,15}", player_id):
        raise ResearchError("BALLDONTLIE player ID must be a positive numeric ID.")
    if not isinstance(event_id, str) or not re.fullmatch(r"[a-fA-F0-9]{32}", event_id):
        raise ResearchError("The Odds API event ID must be 32 hexadecimal characters.")
    event_id = event_id.lower()
    game_date = data.get("game_date")
    try:
        if not isinstance(game_date, str) or datetime.date.fromisoformat(game_date).isoformat() != game_date:
            raise ValueError
    except ValueError:
        raise ResearchError("Enter the BALLDONTLIE game date as YYYY-MM-DD.") from None
    book, side = data.get("book"), data.get("side")
    if book not in BOOKS or side not in ("over", "under"):
        raise ResearchError("Choose a supported sportsbook and prop side.")
    statistic = prediction["statistic"].strip().casefold()
    if statistic not in MARKETS:
        raise ResearchError("Prediction statistic must be exactly points, rebounds, assists, threes, steals or blocks.")
    if not isinstance(player_name, str) or not 1 <= len(player_name.strip()) <= 100:
        raise ResearchError("The availability player must be the player's full name, at most 100 characters.")
    try:
        max_age = int(data.get("max_age_seconds", ""))
    except (ValueError, TypeError):
        raise ResearchError("Quote age must be a whole number from 1 to 3600 seconds.") from None
    if isinstance(data.get("max_age_seconds"), bool) or not 1 <= max_age <= 3600:
        raise ResearchError("Quote age must be a whole number from 1 to 3600 seconds.")

    players, players_at = all_pages("players", {"search": player_name.strip()})
    same_name = [p for p in players if isinstance(p, dict) and
                 normalized_name(f"{p.get('first_name', '')} {p.get('last_name', '')}") == normalized_name(player_name)]
    player = unique(same_name, "BALLDONTLIE player name")
    if str(player.get("id")) != player_id:
        raise ResearchError("BALLDONTLIE player ID does not match the supplied full name.")
    games, games_at = all_pages("schedule", {"date": game_date})
    game = unique([g for g in games if isinstance(g, dict) and str(g.get("id")) == game_id],
                  "BALLDONTLIE game ID")
    home = game.get("home_team")
    away = game.get("visitor_team")
    team = player.get("team")
    if not all(isinstance(item, dict) and isinstance(item.get("full_name"), str) and item["full_name"].strip()
               for item in (home, away, team)):
        raise ResearchError("BALLDONTLIE team identities are unavailable.")
    if normalized_name(team["full_name"]) not in (normalized_name(home["full_name"]), normalized_name(away["full_name"])):
        raise ResearchError("The player's BALLDONTLIE team does not match the game.")
    game_time = timestamp(game.get("datetime"), "BALLDONTLIE game time")
    target_time = timestamp(data["snapshots"]["prediction"].get("game_time"), "Prediction game time")
    if game_time != target_time:
        raise ResearchError("BALLDONTLIE game time and prediction target time differ.")

    try:
        props = fetch_data("nba", "props", {"game_id": game_id})
    except DataError as error:
        raise ResearchError(f"BALLDONTLIE: {error}") from None
    if not isinstance(props.get("data"), list):
        raise ResearchError("BALLDONTLIE returned invalid prop records.")
    line = prediction["line"]
    matched = []
    for prop in props["data"]:
        if not isinstance(prop, dict) or str(prop.get("game_id")) != game_id or str(prop.get("player_id")) != player_id:
            continue
        if prop.get("vendor") != book or prop.get("prop_type") != statistic:
            continue
        market = prop.get("market")
        if not isinstance(prop.get("line_value"), str):
            continue
        try:
            prop_line = float(prop.get("line_value"))
        except (ValueError, TypeError, OverflowError):
            continue
        if prop_line == line and isinstance(market, dict) and market.get("type") == "over_under":
            matched.append(prop)
    prop = unique(matched, "BALLDONTLIE sportsbook prop")
    if isinstance(prop.get("id"), bool) or not isinstance(prop.get("id"), int) or prop["id"] <= 0:
        raise ResearchError("BALLDONTLIE prop record has no valid identifier.")
    price = prop["market"].get(f"{side}_odds")
    if isinstance(price, bool) or not isinstance(price, int) or -100 < price < 100:
        raise ResearchError("BALLDONTLIE did not provide valid American odds for the selected side.")
    bdl_updated = timestamp(prop.get("updated_at"), "BALLDONTLIE prop update")
    odds = odds_event(event_id, MARKETS[statistic], book)
    if not isinstance(odds, dict) or odds.get("id") != event_id or odds.get("sport_key") != "basketball_nba":
        raise ResearchError("The Odds API returned a different or invalid event.")
    if normalized_name(odds.get("home_team")) != normalized_name(home["full_name"]) or \
       normalized_name(odds.get("away_team")) != normalized_name(away["full_name"]):
        raise ResearchError("Provider event teams do not match.")
    if timestamp(odds.get("commence_time"), "The Odds API game time") != game_time:
        raise ResearchError("Provider event start times do not match.")
    bookmakers = odds.get("bookmakers")
    if not isinstance(bookmakers, list):
        raise ResearchError("The Odds API sportsbook data is unavailable.")
    bookmaker = unique([b for b in bookmakers if isinstance(b, dict) and b.get("key") == book], "Sportsbook")
    markets = bookmaker.get("markets")
    if not isinstance(markets, list):
        raise ResearchError("The Odds API markets are unavailable.")
    other_market = unique([m for m in markets if isinstance(m, dict) and m.get("key") == MARKETS[statistic]],
                          "The Odds API player market")
    odds_updated = timestamp(other_market.get("last_update"), "The Odds API market update")
    outcomes = other_market.get("outcomes")
    if not isinstance(outcomes, list):
        raise ResearchError("The Odds API outcomes are unavailable.")
    matches = [o for o in outcomes if isinstance(o, dict) and normalized_name(o.get("description")) == normalized_name(player_name)
               and normalized_name(o.get("name")) == side and not isinstance(o.get("point"), bool)
               and isinstance(o.get("point"), (int, float)) and o["point"] == line]
    outcome = unique(matches, "The Odds API player, side and line")
    if isinstance(outcome.get("price"), bool) or not isinstance(outcome.get("price"), int) or outcome["price"] != price:
        raise ResearchError("The providers disagree on the selected sportsbook price.")
    now = datetime.datetime.now(datetime.timezone.utc)
    if game_time <= now:
        raise ResearchError("The game has started; pre-game research is unavailable.")
    for name, when in (("BALLDONTLIE", bdl_updated), ("The Odds API", odds_updated)):
        if when > now or (now - when).total_seconds() > max_age:
            raise ResearchError(f"{name} quote timestamp is future or older than the maximum age.")
    expires = min(game_time, bdl_updated + datetime.timedelta(seconds=max_age),
                  odds_updated + datetime.timedelta(seconds=max_age))
    return {
        "player": player_name.strip(), "game": f"{away['full_name']} at {home['full_name']}",
        "game_time": game_time.isoformat(), "statistic": statistic, "side": side, "line": line,
        "book": book, "american_odds": price, "expires_at": expires.isoformat(),
        "sources": [
            {"name": "BALLDONTLIE", "url": "https://docs.balldontlie.io/#player-props",
             "updated_at": bdl_updated.isoformat(), "timestamp_kind": "quote last updated", "retrieved_at": props["retrieved_at"],
             "reference": f"game {game_id}, player {player_id}, prop {prop.get('id')}"},
            {"name": "The Odds API", "url": "https://the-odds-api.com/liveapi/guides/v4/",
             "updated_at": odds_updated.isoformat(), "timestamp_kind": "market last seen", "retrieved_at": now.isoformat(),
             "reference": f"event {event_id}, market {MARKETS[statistic]}, book {book}"},
            {"name": "BALLDONTLIE player and schedule", "url": "https://docs.balldontlie.io/",
             "updated_at": None, "timestamp_kind": "source last updated", "retrieved_at": f"players {players_at}; schedule {games_at}",
             "reference": f"game {game_id}, player {player_id}"},
        ],
    }


def local_model():
    model = os.environ.get("OLLAMA_MODEL", "").strip()
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._:-]{0,127}", model) or "cloud" in model.casefold():
        raise ResearchError("Set OLLAMA_MODEL to an installed local, non-cloud Ollama model.")
    return model


def check_local_model():
    model = local_model()
    try:
        result = read_json(http.client.HTTPConnection("127.0.0.1", 11434, timeout=5), "GET", "/api/tags", limit=100_000)
    except ResearchError as error:
        raise ResearchError(f"Local Ollama: {error}") from None
    if not isinstance(result, dict) or not isinstance(result.get("models"), list):
        raise ResearchError("Ollama returned an invalid local model list.")
    names = [entry.get("name") for entry in result["models"] if isinstance(entry, dict)]
    if model not in names and f"{model}:latest" not in names:
        raise ResearchError("The configured Ollama model is not installed locally.")


def rank_phases(signals):
    model = local_model()
    schema = {"type": "object", "properties": {"order": {"type": "array",
              "items": {"type": "string", "enum": list(PHASES)}, "minItems": 6, "maxItems": 6,
              "uniqueItems": True}}, "required": ["order"], "additionalProperties": False}
    message = ("Rank the six research phases for review. Return only a permutation of the six IDs. "
               "Do not generate claims, numbers, probabilities or advice. Signals: " + json.dumps(signals))
    request = json.dumps({"model": model, "stream": False, "format": schema,
                          "options": {"temperature": 0}, "messages": [{"role": "user", "content": message}]}).encode()
    try:
        result = read_json(http.client.HTTPConnection("127.0.0.1", 11434, timeout=120), "POST", "/api/chat",
                           request, {"Content-Type": "application/json"}, limit=100_000)
    except ResearchError as error:
        raise ResearchError(f"Local Ollama: {error}") from None
    try:
        if not isinstance(result, dict) or result.get("done") is not True:
            raise ValueError
        content = result["message"]["content"]
        answer = json.loads(content)
        order = answer["order"]
        if set(answer) != {"order"} or not isinstance(order, list) or len(order) != len(PHASES) or \
           any(not isinstance(item, str) for item in order) or set(order) != set(PHASES):
            raise ValueError
    except (KeyError, TypeError, ValueError, json.JSONDecodeError):
        raise ResearchError("The local model returned an invalid phase ordering; no model output was used.") from None
    return order


def analyze_research(data):
    allowed = {"game_id", "player_id", "odds_event_id", "game_date", "book", "side", "max_age_seconds",
               "identity_confirmed", "matchup_factor", "matchup_confirmed", "snapshots"}
    if not isinstance(data, dict) or set(data) - allowed:
        raise ResearchError("Invalid research request.")
    snapshots = data.get("snapshots")
    if not isinstance(snapshots, dict):
        raise ResearchError("Run the required analyses before requesting research.")
    if data.get("identity_confirmed") != "yes":
        raise ResearchError("Confirm that all supplied analyses refer to this player, game and prop.")
    if not isinstance(snapshots.get("availability"), dict) or not isinstance(snapshots.get("prediction"), dict):
        raise ResearchError("Run the availability and prediction analyses first.")
    if data.get("matchup_factor") not in ("none", "position", "similar", "scheme"):
        raise ResearchError("Select a matchup factor or none.")
    if data.get("matchup_confirmed") not in ("yes", "no"):
        raise ResearchError("Specify whether the matchup metric matches this prop.")
    check_local_model()
    try:
        availability = analyze_availability(snapshots["availability"])
        prediction = evaluate_prediction(snapshots["prediction"])
        results = {"availability": availability, "prediction": prediction}
        for key, function in (("environment", analyze_environment), ("opportunity", analyze_opportunities),
                              ("opponent", analyze_opponent)):
            if key in snapshots:
                results[key] = function(snapshots[key])
        quote = corroborate(data, prediction, availability["player"])
    except (AvailabilityError, PredictionError, AnalysisError, OpportunityError, OpponentError) as error:
        raise ResearchError(str(error)) from None
    phases = {name: {"status": "missing", "source": None, "updated_at": None, "findings": []} for name in PHASES}
    phases["data"] = {"status": "corroborated", "source": None, "updated_at": None,
                      "findings": [{"polarity": "context", "text": "Two provider snapshots agree on the specified sportsbook quote."}]}
    for name, result in results.items():
        phases[name] = {"status": "user-supplied; not independently corroborated",
                        "source": result["source"], "updated_at": result["source_updated_at"], "findings": []}

    def add(phase, polarity, text):
        phases[phase]["findings"].append({"polarity": polarity, "text": text})

    def show(value):
        return "unavailable" if value is None else str(value)

    if "environment" in results:
        for factor in results["environment"]["factors"]:
            add("environment", "uncertainty", f"{factor['name']}: {factor['assessment']} {factor['explanation']}")
    for item in availability["current"]:
        add("availability", "uncertainty", f"{item['name']}: {item['value'] or 'Unavailable'}; "
            f"{'confirmed by user' if item['confirmed'] else 'unconfirmed or missing'}.")
    for item in availability["teammates"]:
        add("availability", "uncertainty", f"Teammate {item['name']}: {item['status']}; "
            f"{'confirmed by user' if item['confirmed'] else 'UNCONFIRMED'}.")
    for row in availability["observations"]:
        if not row["availability_confirmed"] or not row["stats_confirmed"] or row["availability"] == "unknown":
            add("availability", "uncertainty", f"Game {row['game_id']} / {row['teammate']}: "
                "historical observation excluded because status or statistics are unknown or unconfirmed.")
    for item in availability["comparisons"]:
        for metric, groups in item["metrics"].items():
            add("availability", "uncertainty", f"Teammate {item['teammate']}, {metric}: "
                f"available mean {show(groups['available']['mean'])} (n={groups['available']['count']}), "
                f"unavailable mean {show(groups['unavailable']['mean'])} (n={groups['unavailable']['count']}); "
                f"difference {show(groups['difference'])}. Descriptive only.")
    if "opportunity" in results:
        opportunity = results["opportunity"]
        add("opportunity", "uncertainty", f"Role: {opportunity['role'] or 'Unavailable'}; "
            f"{opportunity['role_confirmed'] or 'confirmation unavailable'}.")
        for metric in opportunity["metrics"]:
            add("opportunity", "uncertainty", f"{metric['name']}: projected {show(metric['projected'])}, "
                f"recent {show(metric['recent'])}, baseline {show(metric['baseline'])}. {metric['explanation']}")
        samples = opportunity["samples"]
        add("opportunity", "uncertainty", f"Recent games {show(samples['recent_games'])}; "
            f"baseline games {show(samples['baseline_games'])}; user minimum {show(samples['min_games'])}.")
        add("opportunity", "uncertainty", opportunity["efficiency"]["assessment"])
    if "opponent" in results:
        for factor in results["opponent"]["factors"]:
            polarity = "uncertainty"
            if factor["key"] == data["matchup_factor"] and data["matchup_confirmed"] == "yes":
                direction = factor["classification"]
                if direction in ("Favorable", "Unfavorable"):
                    supports = (direction == "Favorable") == (quote["side"] == "over")
                    polarity = "support" if supports else "oppose"
            add("opponent", polarity, f"{factor['name']}: {factor['assessment']} "
                f"Definition: {factor['definition'] or 'unavailable'}; relative difference: "
                f"{show(factor['relative_change_pct'])}; opponent n={show(factor['observed_n'])}, reference n={show(factor['reference_n'])}. "
                f"{factor['explanation']}")
    difference = prediction["projected"] - prediction["line"]
    direction = difference if quote["side"] == "over" else -difference
    polarity = "support" if direction > 0 else "oppose" if direction < 0 else "uncertainty"
    add("prediction", polarity, f"Conditional point projection {prediction['projected']} versus line "
        f"{prediction['line']:g}; this is not a guarantee or a probability.")
    for warning in prediction["warnings"]:
        add("prediction", "uncertainty", warning)
    if prediction["probabilities"] is None:
        add("prediction", "uncertainty", "Probabilities and interval are unavailable: insufficient residuals.")
    signals = [{"phase": name, "status": "missing" if phases[name]["status"] == "missing" else "present",
                "support": any(f["polarity"] == "support" for f in phases[name]["findings"]),
                "oppose": any(f["polarity"] == "oppose" for f in phases[name]["findings"])} for name in PHASES]
    order = rank_phases(signals)
    if datetime.datetime.now(datetime.timezone.utc) >= timestamp(quote["expires_at"], "Quote expiry"):
        raise ResearchError("The quote expired while the model was running; refresh and try again.")
    return {"quote": quote, "phases": phases, "order": order,
            "prediction": {key: prediction[key] for key in ("projected", "line", "selected_model", "validation",
                           "holdout", "probabilities", "interval", "calibration_residuals", "warnings")},
            "limitations": [
                "Two independent provider responses agree; they may use the same underlying sportsbook feed. Agreement does not guarantee accuracy or current availability.",
                "Other research phases and their source names are user-supplied, not independently corroborated; calculations are conditional on those inputs.",
                "The model only orders the six phases; it cannot supply claims, statistics, citations, probabilities or grades.",
            ]}
