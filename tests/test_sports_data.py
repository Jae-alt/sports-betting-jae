import io
import json
import threading
import unittest
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import sports_data


class Response(io.BytesIO):
    def __init__(self, value):
        super().__init__(json.dumps(value).encode())


class IntegrationTests(unittest.TestCase):
    @patch("sports_data.fetch_response")
    def test_stats_preserve_source_data_and_follow_cursor(self, open_url):
        row = {"player": {"id": 7}, "pts": None, "updated_at": "2026-01-02T03:04:05Z"}
        open_url.return_value = Response({"data": [row], "meta": {"next_cursor": 123}})
        result = sports_data.fetch_data("nba", "stats", {"player_id": "7", "cursor": "10"}, "key")
        request = open_url.call_args.args[0]
        self.assertEqual(urlsplit(request.full_url).path, "/nba/v1/stats")
        self.assertEqual(parse_qs(urlsplit(request.full_url).query), {
            "player_ids[]": ["7"], "cursor": ["10"], "per_page": ["25"],
        })
        self.assertEqual(request.get_header("Authorization"), "key")
        self.assertEqual(result["data"], [row])
        self.assertEqual(result["source"], "BALLDONTLIE")
        self.assertIsNone(result["source_updated_at"])
        self.assertIsNotNone(result["retrieved_at"])
        self.assertEqual(result["next_cursor"], "123")

    @patch("sports_data.fetch_response")
    def test_league_specific_paths_and_required_match_ids(self, open_url):
        open_url.return_value = Response({"data": []})
        result = sports_data.fetch_data("epl", "props", {"game_id": "20"}, "key")
        request = open_url.call_args.args[0]
        self.assertEqual(urlsplit(request.full_url).path, "/epl/v2/odds/player_props")
        self.assertEqual(parse_qs(urlsplit(request.full_url).query), {"match_id": ["20"]})
        self.assertEqual(result["data"], [])
        with self.assertRaisesRegex(sports_data.DataError, "required"):
            sports_data.fetch_data("cs", "stats", {}, "key")
        with self.assertRaisesRegex(sports_data.DataError, "not supported"):
            sports_data.fetch_data("cs", "injuries", {}, "key")

    @patch("sports_data.fetch_response")
    def test_hockey_logs_use_box_scores_and_player_filter(self, open_url):
        open_url.return_value = Response({"data": [], "meta": {"next_cursor": None}})
        sports_data.fetch_data("nhl", "stats", {"player_id": "7", "season": "2024"}, "key")
        request = open_url.call_args.args[0]
        self.assertEqual(urlsplit(request.full_url).path, "/nhl/v1/box_scores")
        self.assertEqual(parse_qs(urlsplit(request.full_url).query), {
            "player_ids[]": ["7"], "season": ["2024"], "per_page": ["25"],
        })

    @patch("sports_data.fetch_response")
    def test_esports_match_stats_require_provider_match_id(self, open_url):
        for league in ("cs", "valorant"):
            with self.subTest(league=league):
                open_url.return_value = Response({"data": []})
                sports_data.fetch_data(league, "stats", {"game_id": "42"}, "key")
                request = open_url.call_args.args[0]
                self.assertEqual(urlsplit(request.full_url).path, f"/{league}/v1/player_match_stats")
                self.assertEqual(parse_qs(urlsplit(request.full_url).query), {"match_id": ["42"]})

    def test_invalid_input_and_missing_key_fail_explicitly(self):
        with self.assertRaisesRegex(sports_data.DataError, "positive numeric"):
            sports_data.fetch_data("nba", "stats", {"player_id": "../1"}, "key")
        with self.assertRaisesRegex(sports_data.DataError, "valid YYYY-MM-DD"):
            sports_data.fetch_data("nba", "schedule", {"date": "2025-02-29"}, "key")
        with self.assertRaisesRegex(sports_data.DataError, "Set BALLDONTLIE_API_KEY"):
            sports_data.fetch_data("nba", "schedule", {}, "")
        with self.assertRaisesRegex(sports_data.DataError, "Unsupported filter"):
            sports_data.fetch_data("lol", "schedule", {"date": "2026-01-01"}, "key")

    @patch("sports_data.fetch_response")
    def test_provider_errors_and_invalid_payload_are_not_empty_results(self, open_url):
        open_url.side_effect = urllib.error.HTTPError("url", 401, "no", {}, None)
        with self.assertRaisesRegex(sports_data.DataError, "subscription"):
            sports_data.fetch_data("nba", "schedule", {}, "key")
        open_url.side_effect = urllib.error.HTTPError("url", 429, "no", {}, None)
        with self.assertRaisesRegex(sports_data.DataError, "rate limit"):
            sports_data.fetch_data("nba", "schedule", {}, "key")
        open_url.side_effect = None
        open_url.return_value = Response({"message": "unexpected"})
        with self.assertRaisesRegex(sports_data.DataError, "unexpected response"):
            sports_data.fetch_data("nba", "schedule", {}, "key")
        for invalid in (b"{", b"\xff"):
            open_url.return_value = io.BytesIO(invalid)
            with self.subTest(invalid=invalid), self.assertRaisesRegex(sports_data.DataError, "invalid JSON"):
                sports_data.fetch_data("nba", "schedule", {}, "key")
        open_url.side_effect = urllib.error.URLError("test-secret")
        with self.assertRaises(sports_data.DataError) as caught:
            sports_data.fetch_data("nba", "schedule", {}, "key")
        self.assertNotIn("test-secret", str(caught.exception))

    @patch("sports_data.fetch_response")
    def test_oversized_provider_response_is_rejected(self, open_url):
        open_url.return_value = io.BytesIO(b"x" * (sports_data.MAX_RESPONSE_BYTES + 1))
        with self.assertRaisesRegex(sports_data.DataError, "size limit"):
            sports_data.fetch_data("nba", "schedule", {}, "key")

    def test_redirects_do_not_forward_authorization(self):
        requests = []

        class Destination(BaseHTTPRequestHandler):
            def do_GET(self):
                requests.append(self.headers.get("Authorization"))
                self.send_response(200)
                self.end_headers()

            def log_message(self, format, *args):
                pass

        destination = ThreadingHTTPServer(("127.0.0.1", 0), Destination)

        class Redirect(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(self.server.redirect_code)
                self.send_header("Location", f"http://127.0.0.1:{destination.server_port}/target")
                self.end_headers()

            def log_message(self, format, *args):
                pass

        provider = ThreadingHTTPServer(("127.0.0.1", 0), Redirect)
        threads = [threading.Thread(target=server.serve_forever, daemon=True)
                   for server in (provider, destination)]
        for thread in threads:
            thread.start()
        try:
            with patch.object(sports_data, "BASE_URL", f"http://127.0.0.1:{provider.server_port}"):
                for code in (301, 302, 303, 307, 308):
                    provider.redirect_code = code
                    with self.subTest(code=code), self.assertRaisesRegex(sports_data.DataError, f"HTTP {code}"):
                        sports_data.fetch_data("nba", "schedule", {}, "test-token")
            self.assertEqual(requests, [])
        finally:
            for server in (provider, destination):
                server.shutdown()
                server.server_close()
            for thread in threads:
                thread.join()

    def test_capabilities_omit_unavailable_esports_categories(self):
        cs = next(item for item in sports_data.capabilities() if item["id"] == "cs")
        self.assertIn("stats", cs["datasets"])
        self.assertNotIn("injuries", cs["datasets"])
        self.assertNotIn("props", cs["datasets"])


if __name__ == "__main__":
    unittest.main()
