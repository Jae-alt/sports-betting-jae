import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import availability


class AvailabilityTests(unittest.TestCase):
    def test_comparisons_exclude_unconfirmed_and_preserve_missing_metrics(self):
        data = {
            "player": "Player A", "source": "Official report",
            "source_updated_at": "2026-01-02T03:04:05Z",
            "production_label": "points",
            "current": {"status": {"value": "Questionable", "confirmed": False}},
            "teammates": [{"name": "Player B", "status": "Out", "confirmed": False}],
            "logs": [
                {"game_id": "1", "teammate": "Player B", "availability": "available",
                 "availability_confirmed": True, "stats_confirmed": True,
                 "minutes": 30, "usage": 20, "production": 10},
                {"game_id": "2", "teammate": "player b", "availability": "unavailable",
                 "availability_confirmed": True, "stats_confirmed": True,
                 "minutes": 40, "usage": None, "production": 16},
                {"game_id": "3", "teammate": "Player B", "availability": "unavailable",
                 "availability_confirmed": False, "stats_confirmed": True, "minutes": 90},
                {"game_id": "4", "teammate": "Player B", "availability": "available",
                 "availability_confirmed": True, "stats_confirmed": False, "minutes": 90},
                {"game_id": "5", "teammate": "Player B", "availability": "unknown",
                 "availability_confirmed": True, "stats_confirmed": True, "minutes": 90},
            ],
        }
        result = availability.analyze(data)
        comparison = result["comparisons"][0]
        self.assertEqual(comparison["excluded"], 3)
        self.assertEqual(comparison["metrics"]["minutes"]["difference"], 10)
        self.assertEqual(comparison["metrics"]["production"]["difference"], 6)
        self.assertEqual(comparison["metrics"]["usage"]["available"]["mean"], 20)
        self.assertIsNone(comparison["metrics"]["usage"]["unavailable"]["mean"])
        self.assertIsNone(comparison["metrics"]["usage"]["difference"])
        self.assertFalse(result["current"][1]["confirmed"])
        self.assertFalse(result["teammates"][0]["confirmed"])
        self.assertEqual(result["source_updated_at"], "2026-01-02T03:04:05Z")

    def test_zero_and_no_comparison_are_not_missing_data(self):
        result = availability.analyze({
            "player": "Player", "production_label": "goals",
            "logs": [{"game_id": "1", "teammate": "Other", "availability": "unavailable",
                      "availability_confirmed": True, "stats_confirmed": True,
                      "minutes": 0, "usage": 0, "production": 0}],
        })
        metrics = result["comparisons"][0]["metrics"]
        self.assertEqual(metrics["minutes"]["unavailable"], {"count": 1, "mean": 0})
        self.assertIsNone(metrics["minutes"]["difference"])
        self.assertIsNone(result["current"][0]["value"])

    def test_invalid_or_duplicate_observations_are_rejected(self):
        row = {"game_id": "1", "teammate": "Other", "availability": "available",
               "availability_confirmed": True, "stats_confirmed": True, "minutes": 10}
        cases = [
            {"player": "A", "logs": [row, row]},
            {"player": "A", "logs": [{**row, "availability_confirmed": "true"}]},
            {"player": "A", "logs": [{**row, "usage": 101}]},
            {"player": "A", "logs": [{**row, "minutes": None}]},
            {"player": "A", "logs": [{**row, "production": 1}]},
            {"player": "A", "logs": [{**row, "minutes": float("nan")}]},
            {"player": "A", "current": {"injury": {"value": "sore"}}},
            {"player": "A", "source_updated_at": "2026-01-01"},
        ]
        for data in cases:
            with self.subTest(data=data), self.assertRaises(availability.AvailabilityError):
                availability.analyze(data)

    def test_local_persistence_and_corrupt_file_errors(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "data.json"
            with patch.object(availability, "STORE", path):
                record = {"player": "Player A", "current": {"lineup": {"value": "starter", "confirmed": False}}}
                availability.save_record(record)
                self.assertEqual(availability.get_record("Player A"), record)
                self.assertEqual(availability.list_records(), ["Player A"])
                with self.assertRaises(availability.AvailabilityError):
                    availability.save_record({"player": "player a"})
                path.write_text("{", encoding="utf-8")
                with self.assertRaises(availability.StorageError):
                    availability.save_record({"player": "Player B"})
                self.assertEqual(path.read_text(encoding="utf-8"), "{")


if __name__ == "__main__":
    unittest.main()
