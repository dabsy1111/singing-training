import unittest
from unittest.mock import patch

from app import db


class ProgressTests(unittest.TestCase):
    def setUp(self):
        connection = patch.object(db, "_conn", None)
        connection.start()
        self.addCleanup(connection.stop)
        db.init(":memory:")
        self.addCleanup(db._conn.close)

    def test_scores_are_compact_and_song_sections_and_takes_survive(self):
        details = {"section": {"from": 15.5, "to": 38}, "judgedBy": "line",
                   "notes": [{"midi": 60, "score": 0}, {"midi": 60, "score": 0.8},
                             {"midi": 65, "score": None}]}
        rid = db.add_run("song", "abc", "Test", 40, details, "take.webm")
        result = db.progress_runs()
        self.assertFalse(result["more"])
        row, = result["runs"]
        self.assertNotIn("details", row)
        self.assertEqual(row["items"], {"60": [2, 0.8]})
        self.assertEqual(row["landed"], 1)
        self.assertEqual(row["section"], details["section"])
        self.assertEqual(row["take"], "take.webm")
        self.assertEqual(row["judgedBy"], "line")
        self.assertEqual(db.get_run(rid)["details"], details)

    def test_ear_training_and_missing_scores_stay_distinct(self):
        db.add_run("drill", "steps", "Steps", None, {})
        db.add_run("ear", "iv", "Intervals", 0, {"answers": [
            {"item": "Fifth", "correct": False}, {"item": "Fifth", "correct": False}]})
        db.execute("UPDATE runs SET created=1")
        result = db.progress_runs(limit=1)
        self.assertTrue(result["more"])
        self.assertEqual(result["runs"][0]["items"], {"Fifth": [2, 0]})
        self.assertEqual(result["runs"][0]["score"], 0)
        self.assertIsNone(db.progress_runs()["runs"][1]["score"])
