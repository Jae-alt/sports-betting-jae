import http.client
import json
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from app import Handler, codespaces_host
from test_prediction import history, inputs
from test_grading import payload as grading_payload


class DashboardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.server.codespaces_host = None
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.thread.join()
        cls.server.server_close()

    def request(self, path, headers=None, method="GET", body=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port)
        try:
            connection.request(method, path, body=body, headers=headers or {})
            response = connection.getresponse()
            return response.status, response.read()
        finally:
            connection.close()

    def test_dashboard_and_capabilities(self):
        status, body = self.request("/")
        self.assertEqual(status, 200)
        self.assertIn(b"Sports data explorer", body)
        status, body = self.request("/api/capabilities")
        self.assertEqual(status, 200)
        self.assertTrue(any(league["id"] == "nba" for league in json.loads(body)))

    @patch("app.fetch_data")
    def test_data_request_and_duplicate_parameters(self, fetch):
        fetch.return_value = {"source": "BALLDONTLIE", "data": []}
        status, body = self.request("/api/data?league=nba&dataset=stats&player_id=7")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["data"], [])
        fetch.assert_called_once_with("nba", "stats", {"player_id": "7"})
        status, _ = self.request("/api/data?league=nba&league=nfl&dataset=stats")
        self.assertEqual(status, 400)

    def test_cross_site_and_invalid_host_are_rejected(self):
        self.assertEqual(self.request("/api/capabilities", {"Host": "attacker.example"})[0], 403)
        self.assertEqual(self.request("/api/capabilities", {"Sec-Fetch-Site": "cross-site"})[0], 403)
        self.assertEqual(self.request("/api/capabilities", {"Origin": "https://attacker.example"})[0], 403)

    def test_codespaces_forwarding_and_cross_site_protections(self):
        port = self.server.server_port
        host = f"example-space-{port}.app.github.dev"
        origin = f"https://{host}"
        with patch.object(self.server, "codespaces_host", host):
            navigation = {"Host": f"127.0.0.1:{port}", "Sec-Fetch-Site": "cross-site",
                          "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"}
            self.assertEqual(self.request("/", navigation)[0], 200)
            self.assertEqual(self.request("/api/capabilities", navigation)[0], 403)
            self.assertEqual(self.request("/", {**navigation, "Sec-Fetch-Dest": "iframe"})[0], 403)
            self.assertEqual(self.request("/", {**navigation, "Origin": "https://attacker.example"})[0], 403)
            for trusted_host in (host, f"127.0.0.1:{port}"):
                headers = {"Host": trusted_host, "Origin": origin, "Sec-Fetch-Site": "same-origin"}
                self.assertEqual(self.request("/api/capabilities", headers)[0], 200)
                self.assertEqual(self.request("/api/game-environment",
                                              {**headers, "Content-Type": "application/json"},
                                              "POST", "{}")[0], 200)
            headers = {"Host": host, "Sec-Fetch-Site": "same-origin", "Content-Type": "application/json"}
            for bad_origin in ("https://attacker.example", f"http://{host}", f"https://{host}.attacker.example"):
                self.assertEqual(self.request("/api/game-environment",
                                              {**headers, "Origin": bad_origin}, "POST", "{}")[0], 403)
            self.assertEqual(self.request("/api/capabilities", {"Host": f"{host}.attacker.example"})[0], 403)
            self.assertEqual(self.request("/api/capabilities",
                                          {**headers, "Sec-Fetch-Site": "cross-site"})[0], 403)
            self.assertEqual(self.request("/api/capabilities",
                                          {**headers, "Sec-Fetch-Site": "same-site"})[0], 403)

    def test_codespaces_host_is_derived_from_trusted_configuration(self):
        config = {"CODESPACES": "true", "CODESPACE_NAME": "example-space",
                  "GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN": "app.github.dev"}
        with patch.dict("os.environ", config, clear=True):
            self.assertEqual(codespaces_host(8000), "example-space-8000.app.github.dev")
        for field, value in (("CODESPACE_NAME", "../evil"), ("CODESPACE_NAME", "evil.example"),
                             ("GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN", "app.github.dev/evil"),
                             ("GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN", "app..github.dev")):
            with self.subTest(field=field), patch.dict("os.environ", {**config, field: value}, clear=True):
                with self.assertRaisesRegex(ValueError, "Invalid Codespaces"):
                    codespaces_host(8000)
        with patch.dict("os.environ", {}, clear=True):
            self.assertIsNone(codespaces_host(8000))

    @patch.dict("os.environ", {"BALLDONTLIE_API_KEY": ""})
    def test_missing_key_is_reported_to_dashboard(self):
        status, body = self.request("/api/data?league=nba&dataset=schedule")
        self.assertEqual(status, 503)
        self.assertIn("BALLDONTLIE_API_KEY", json.loads(body)["error"])

    def test_game_environment_request_and_invalid_input(self):
        headers = {"Content-Type": "application/json"}
        status, body = self.request(
            "/api/game-environment", headers, "POST",
            json.dumps({"home_spread": "-4", "large_spread": "5"}),
        )
        self.assertEqual(status, 200)
        result = json.loads(body)
        self.assertEqual(result["source"], "User-supplied inputs")
        self.assertEqual(len(result["factors"]), 11)
        status, body = self.request(
            "/api/game-environment", headers, "POST", json.dumps({"home_spread": "nan"})
        )
        self.assertEqual(status, 400)
        self.assertIn("finite", json.loads(body)["error"])
        self.assertEqual(self.request(
            "/api/game-environment", {"Content-Type": "text/plain"}, "POST", "{}"
        )[0], 415)
        self.assertEqual(self.request(
            "/api/game-environment",
            {"Content-Type": "application/json", "Origin": "https://attacker.example"},
            "POST", "{}",
        )[0], 403)

    def test_analysis_request_body_limit_and_malformed_json(self):
        headers = {"Content-Type": "application/json"}
        self.assertEqual(self.request("/api/game-environment", headers, "POST", "{}" + " " * 8190)[0], 200)
        self.assertEqual(self.request("/api/game-environment", headers, "POST", "{}" + " " * 8191)[0], 400)
        self.assertEqual(self.request("/api/game-environment", headers, "POST", "{")[0], 400)
        self.assertEqual(self.request("/api/game-environment", headers, "POST", "")[0], 400)

    def test_availability_save_load_and_invalid_request(self):
        with TemporaryDirectory() as directory, patch("availability.STORE", Path(directory) / "data.json"):
            headers = {"Content-Type": "application/json"}
            data = {"player": "Player A", "current": {"lineup": {"value": "starter", "confirmed": False}}}
            status, body = self.request("/api/availability", headers, "POST", json.dumps(data))
            self.assertEqual(status, 200)
            self.assertFalse(json.loads(body)["current"][2]["confirmed"])
            status, body = self.request("/api/availability")
            self.assertEqual(json.loads(body)["players"], ["Player A"])
            status, body = self.request("/api/availability?player=Player+A")
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body), data)
            self.assertEqual(self.request("/api/availability?player=missing")[0], 404)
            status, _ = self.request("/api/availability", headers, "POST", json.dumps({"player": ""}))
            self.assertEqual(status, 400)
            self.assertEqual(self.request("/api/availability", {
                "Content-Type": "application/json", "Origin": "https://attacker.example",
            }, "POST", json.dumps(data))[0], 403)

    def test_opportunity_request_and_validation(self):
        headers = {"Content-Type": "application/json"}
        status, body = self.request("/api/opportunity", headers, "POST", json.dumps({
            "projected_minutes": "35", "role": "starter", "role_confirmed": "unconfirmed",
        }))
        self.assertEqual(status, 200)
        result = json.loads(body)
        self.assertEqual(result["metrics"][0]["projected"], 35)
        self.assertEqual(result["role_confirmed"], "unconfirmed")
        status, body = self.request("/api/opportunity", headers, "POST", json.dumps({"recent_usage": "101"}))
        self.assertEqual(status, 400)
        self.assertIn("Usage", json.loads(body)["error"])
        self.assertEqual(self.request("/api/opportunity", {
            "Content-Type": "application/json", "Origin": "https://attacker.example",
        }, "POST", "{}")[0], 403)

    def test_opponent_endpoint(self):
        headers = {"Content-Type": "application/json"}
        status, body = self.request("/api/opponent", headers, "POST", json.dumps({
            "threshold": "10", "min_sample": "5",
            "pace_definition": "Possessions per game, season, games",
            "pace_observed": "110", "pace_reference": "100",
            "pace_observed_n": "10", "pace_reference_n": "10",
        }))
        self.assertEqual(status, 200)
        result = json.loads(body)
        self.assertEqual(result["factors"][1]["classification"], "Favorable")
        self.assertEqual(result["source"], "User-supplied inputs")
        status, body = self.request("/api/opponent", headers, "POST", json.dumps({"min_sample": "0"}))
        self.assertEqual(status, 400)
        self.assertIn("greater than zero", json.loads(body)["error"])
        self.assertEqual(self.request("/api/opponent", {
            "Content-Type": "application/json", "Origin": "https://attacker.example",
        }, "POST", "{}")[0], 403)

    def test_prediction_endpoint(self):
        headers = {"Content-Type": "application/json"}
        status, body = self.request("/api/prediction", headers, "POST", json.dumps(inputs(history(40))))
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["probabilities"]["push"], 1)
        status, body = self.request("/api/prediction", headers, "POST", json.dumps(inputs(history(10))))
        self.assertEqual(status, 400)
        self.assertIn("Insufficient history", json.loads(body)["error"])
        self.assertEqual(self.request("/api/prediction", {
            "Content-Type": "application/json", "Origin": "https://attacker.example",
        }, "POST", "{}")[0], 403)

    def test_grading_endpoint_reports_missing_evidence(self):
        headers = {"Content-Type": "application/json"}
        status, body = self.request("/api/grading", headers, "POST", "{}")
        self.assertEqual(status, 200)
        result = json.loads(body)
        self.assertIsNone(result["grade"])
        self.assertIn("prediction", result["reasons"][0])
        status, body = self.request("/api/grading", headers, "POST", json.dumps(grading_payload()))
        self.assertEqual(status, 200)
        self.assertIsNotNone(json.loads(body)["grade"])
        self.assertEqual(self.request("/api/grading", {
            "Content-Type": "application/json", "Origin": "https://attacker.example",
        }, "POST", "{}")[0], 403)

    @patch("app.analyze_research", return_value={"quote": {"line": 10}})
    @patch("app.nba_events", return_value={"events": []})
    def test_research_endpoints(self, events, research):
        status, body = self.request("/api/nba-events")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["events"], [])
        self.assertEqual(self.request("/api/nba-events?unexpected=1")[0], 400)
        status, body = self.request("/api/research", {"Content-Type": "application/json"}, "POST", "{}")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["quote"]["line"], 10)
        self.assertEqual(self.request("/api/research", {
            "Content-Type": "application/json", "Origin": "https://attacker.example",
        }, "POST", "{}")[0], 403)


if __name__ == "__main__":
    unittest.main()
