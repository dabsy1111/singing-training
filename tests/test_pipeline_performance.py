"""Lightweight regression tests for pipeline performance controls."""
import json
import os
import queue
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import pipeline


class PerformanceTests(unittest.TestCase):
    def test_duplicate_jobs_coalesce_but_distinct_jobs_survive(self):
        with patch.object(pipeline, "_jobs", queue.Queue()), patch.object(pipeline, "_pending", set()):
            pipeline.enqueue("song", {"reanalyse": True})
            pipeline.enqueue("song", {"reanalyse": True})
            pipeline.enqueue("song", {"lookup_notes": True})
            pipeline.enqueue("other", {"reanalyse": True})
            self.assertEqual(pipeline._jobs.qsize(), 3)

    def test_fast_reanalysis_requires_opt_in_and_matching_separator(self):
        with tempfile.TemporaryDirectory() as directory:
            d = Path(directory)
            for name in ("vocals.mp3", "accompaniment.mp3"):
                (d / name).touch()
            analysis = {"v": 5, "lead_split": False, "backing": False,
                        "separator": pipeline.SEPARATOR_ID}
            (d / "analysis.json").write_text(json.dumps(analysis))
            with patch.dict(os.environ, {"FAST_REANALYSE": "0"}):
                self.assertFalse(pipeline.can_renote(d, False))
            with patch.dict(os.environ, {"FAST_REANALYSE": "1"}):
                self.assertTrue(pipeline.can_renote(d, False))
                self.assertFalse(pipeline.can_renote(d, True))
                analysis["separator"] = "different-model"
                (d / "analysis.json").write_text(json.dumps(analysis))
                self.assertFalse(pipeline.can_renote(d, False))

    def test_timeout_removes_partial_stems(self):
        import subprocess
        with tempfile.TemporaryDirectory() as directory:
            d = Path(directory)
            for name in ("vocals.wav", "no_vocals.wav", "source.wav"):
                (d / name).touch()
            with patch.object(pipeline, "_separate", side_effect=subprocess.TimeoutExpired("separator", 1)):
                with self.assertRaises(pipeline.PipelineError):
                    pipeline.separate(d / "source.wav", d)
            self.assertFalse((d / "vocals.wav").exists())
            self.assertFalse((d / "no_vocals.wav").exists())
            self.assertTrue((d / "source.wav").exists())


if __name__ == "__main__":
    unittest.main()
