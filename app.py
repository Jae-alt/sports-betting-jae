"""Loopback sports data dashboard with optional Codespaces forwarding."""

import json
import os
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from availability import AvailabilityError, StorageError, get_record, list_records, save_record
from game_environment import AnalysisError, analyze
from opportunity import OpportunityError, analyze_opportunities
from opponent import OpponentError, analyze_opponent
from prediction import PredictionError, evaluate_prediction
from grading import GradeError, grade_prop
from research_assistant import ResearchError, analyze_research, nba_events
from sports_data import DataError, capabilities, fetch_data

ROOT = Path(__file__).resolve().parent
ASSETS = {
    "/": ("static/index.html", "text/html; charset=utf-8"),
    "/app.js": ("static/app.js", "text/javascript; charset=utf-8"),
    "/opportunity.js": ("static/opportunity.js", "text/javascript; charset=utf-8"),
    "/opponent.js": ("static/opponent.js", "text/javascript; charset=utf-8"),
    "/prediction.js": ("static/prediction.js", "text/javascript; charset=utf-8"),
    "/grading.js": ("static/grading.js", "text/javascript; charset=utf-8"),
    "/research.js": ("static/research.js", "text/javascript; charset=utf-8"),
    "/style.css": ("static/style.css", "text/css; charset=utf-8"),
}


def codespaces_host(port):
    if os.environ.get("CODESPACES") != "true":
        return None
    name = os.environ.get("CODESPACE_NAME", "")
    domain = os.environ.get("GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN", "")
    label = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    if not re.fullmatch(label, name) or not re.fullmatch(rf"{label}(?:\.{label})+", domain):
        raise ValueError("Invalid Codespaces forwarding configuration.")
    host = f"{name}-{port}.{domain}"
    if len(host) > 253 or len(f"{name}-{port}") > 63:
        raise ValueError("Invalid Codespaces forwarding configuration.")
    return host


class Handler(BaseHTTPRequestHandler):
    def send_content(self, status, content, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(content)

    def send_json(self, status, obj):
        self.send_content(status, json.dumps(obj).encode(), "application/json; charset=utf-8")

    def valid_request(self):
        host = self.headers.get("Host", "")
        port = self.server.server_port
        forwarded_host = self.server.codespaces_host
        allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        allowed_origins = {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}
        if forwarded_host:
            allowed_hosts.add(forwarded_host)
            allowed_origins.add(f"https://{forwarded_host}")
        if host not in allowed_hosts:
            self.send_json(403, {"error": "Invalid host."})
            return False
        origin = self.headers.get("Origin")
        if origin and origin not in allowed_origins:
            self.send_json(403, {"error": "Cross-origin requests are not allowed."})
            return False
        site = self.headers.get("Sec-Fetch-Site")
        navigation = (
            forwarded_host and self.command == "GET" and urlsplit(self.path).path == "/"
            and self.headers.get("Sec-Fetch-Mode") == "navigate"
            and self.headers.get("Sec-Fetch-Dest") == "document" and not origin
        )
        if site not in (None, "same-origin", "none") and not navigation:
            self.send_json(403, {"error": "Cross-site requests are not allowed."})
            return False
        return True

    def do_GET(self):
        if not self.valid_request():
            return
        parsed = urlsplit(self.path)
        if parsed.path in ASSETS:
            filename, content_type = ASSETS[parsed.path]
            self.send_content(200, (ROOT / filename).read_bytes(), content_type)
            return
        if parsed.path == "/api/capabilities":
            self.send_json(200, capabilities())
            return
        if parsed.path == "/api/nba-events":
            if parsed.query:
                self.send_json(400, {"error": "Invalid event query."})
                return
            try:
                self.send_json(200, nba_events())
            except ResearchError as error:
                self.send_json(400, {"error": str(error)})
            return
        if parsed.path == "/api/availability":
            try:
                query = parse_qs(parsed.query, keep_blank_values=True, max_num_fields=1)
                if set(query) - {"player"} or any(len(values) != 1 for values in query.values()):
                    self.send_json(400, {"error": "Invalid availability query."})
                    return
                if "player" in query:
                    record = get_record(query["player"][0])
                    if record is None:
                        self.send_json(404, {"error": "Saved player not found."})
                    else:
                        self.send_json(200, record)
                else:
                    self.send_json(200, {"players": list_records()})
            except (OSError, StorageError):
                self.send_json(500, {"error": "Unable to read saved availability data."})
            except ValueError:
                self.send_json(400, {"error": "Invalid availability query."})
            return
        if parsed.path != "/api/data":
            self.send_json(404, {"error": "Not found."})
            return
        try:
            query = parse_qs(parsed.query, keep_blank_values=True, max_num_fields=12)
            if any(len(values) != 1 for values in query.values()):
                raise DataError("Each parameter may only be supplied once.")
            values = {key: value[0] for key, value in query.items()}
            league, dataset = values.pop("league", ""), values.pop("dataset", "")
            result = fetch_data(league, dataset, values)
            self.send_json(200, result)
        except DataError as error:
            self.send_json(error.status, {"error": str(error)})
        except ValueError:
            self.send_json(400, {"error": "Invalid query string."})

    def do_POST(self):
        if not self.valid_request():
            return
        path = urlsplit(self.path).path
        if path not in ("/api/game-environment", "/api/availability", "/api/opportunity", "/api/opponent", "/api/prediction", "/api/grading", "/api/research"):
            self.send_json(404, {"error": "Not found."})
            return
        if self.headers.get_content_type() != "application/json":
            self.send_json(415, {"error": "Content-Type must be application/json."})
            return
        try:
            length = int(self.headers.get("Content-Length", ""))
            limit = 1572864 if path in ("/api/grading", "/api/research") else 524288 if path in ("/api/availability", "/api/prediction") else 8192
            if not 0 < length <= limit:
                raise ValueError
            data = json.loads(self.rfile.read(length))
            if path == "/api/availability":
                result = save_record(data)
            elif path == "/api/opportunity":
                result = analyze_opportunities(data)
            elif path == "/api/opponent":
                result = analyze_opponent(data)
            elif path == "/api/prediction":
                result = evaluate_prediction(data)
            elif path == "/api/grading":
                result = grade_prop(data)
            elif path == "/api/research":
                result = analyze_research(data)
            else:
                result = analyze(data)
            self.send_json(200, result)
        except (OSError, StorageError):
            self.send_json(500, {"error": "Unable to read or save availability data."})
        except (ValueError, UnicodeDecodeError) as error:
            self.send_json(400, {"error": str(error) if isinstance(error, (AnalysisError, AvailabilityError, OpportunityError, OpponentError, PredictionError, GradeError, ResearchError))
                                 else "Invalid analysis request."})


if __name__ == "__main__":
    try:
        port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
        if not 1 <= port <= 65535:
            raise ValueError
    except ValueError:
        sys.exit("Usage: python app.py [port from 1 to 65535]")
    try:
        forwarded_host = codespaces_host(port)
    except ValueError as error:
        sys.exit(str(error))
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.codespaces_host = forwarded_host
    print(f"Dashboard: http://127.0.0.1:{port}", flush=True)
    if forwarded_host:
        print(f"Codespaces: https://{forwarded_host}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
