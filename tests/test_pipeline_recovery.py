"""Exercise the real queue, SQLite transitions and filesystem without ML dependencies."""
import json
import os
import queue
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from app import db, pipeline


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        for change in (patch.object(pipeline, "SONGS_DIR", Path(temp.name) / "songs"),
                       patch.object(pipeline, "_jobs", queue.Queue()),
                       patch.object(pipeline, "_pending", set()),
                       patch.object(db, "_conn", None),
                       patch.dict(os.environ, FAST_REANALYSE="0")):
            change.start()
            self.addCleanup(change.stop)
        db.init(":memory:")
        self.addCleanup(db._conn.close)
        db.add_song("song", "Song", "upload:example.wav")
        self.d = pipeline.song_dir("song")

    def run_one(self, job, before_start=None):
        pipeline.enqueue("song", job)
        if before_start:
            before_start()
        pipeline._run_next()
        self.assertFalse(pipeline._pending)
        self.assertEqual(pipeline._jobs.unfinished_tasks, 0)

    def test_deleted_job_is_skipped_without_recreating_files(self):
        with patch.object(pipeline, "resource", None), patch.object(pipeline, "fetch_youtube") as download:
            self.run_one({"url": "https://example.invalid"}, before_start=lambda: db.delete_song("song"))
        download.assert_not_called()
        self.assertFalse(self.d.exists())

    def test_worker_claim_prevents_delete_and_requeue(self):
        self.assertTrue(db.claim_song("song"))
        self.assertFalse(db.queue_song("song"))
        self.assertFalse(db.delete_song("song"))
        self.assertEqual(db.get_song("song")["status"], "processing")

    def make_edited_song(self):
        self.d.mkdir(parents=True)
        for name in ("source.wav", "vocals.mp3", "accompaniment.mp3", "original.mp3",
                     "vocals.t1.mp3", "orig_vocals.mp3", "lyrics.json"):
            (self.d / name).write_bytes(b"original")
        self.old = {"v": 5, "notes_edited": True, "audio_rev": 3, "duration": 12,
                    "notes": [{"t0": 0, "t1": 1, "midi": 62}], "note_choice": "detected",
                    "key": {"detected": False, "tonic": 3, "mode": "minor"}}
        (self.d / "analysis.json").write_text(json.dumps(self.old))

    def audio_mocks(self, encode):
        for name, mock in {
            "probe_duration": Mock(return_value=12), "separate": Mock(),
            "analyse_vocals": Mock(return_value={"notes": [{"t0": 0, "t1": 1, "midi": 58}]}),
            "encode_mp3": encode, "external_notes": Mock()
        }.items():
            change = patch.object(pipeline, name, mock)
            change.start()
            self.addCleanup(change.stop)

    def test_failed_encode_keeps_audio_edits_and_copies(self):
        self.make_edited_song()
        before = {p: p.read_bytes() for p in self.d.iterdir()}

        def fail(src, dst, channels):
            dst.write_bytes(b"partial")
            raise OSError("disk full")

        self.audio_mocks(fail)
        with self.assertLogs("pipeline", level="ERROR"):
            self.run_one({"reanalyse": True})
        self.assertEqual(before, {p: p.read_bytes() for p in self.d.iterdir()})
        self.assertEqual(db.get_song("song")["status"], "ready")
        self.assertIn("disk full", db.get_song("song")["error"])

    def test_retry_preserves_edits_and_publishes_new_audio(self):
        self.make_edited_song()
        (self.d / "pending.json").write_text("{}")
        self.audio_mocks(lambda src, dst, channels: dst.write_bytes(b"new"))
        with patch("app.lyrics", create=True, new=Mock()):
            self.run_one({})  # resumed upload, no explicit reanalyse flag
        an = json.loads((self.d / "analysis.json").read_text())
        for k in ("key", "notes", "notes_edited", "note_choice"):
            self.assertEqual(an[k], self.old[k])
        self.assertEqual(an["notes_auto"][0]["midi"], 58)
        self.assertEqual(an["audio_rev"], 4)
        self.assertEqual((self.d / "vocals.mp3").read_bytes(), b"new")
        self.assertEqual((self.d / "lyrics.json").read_bytes(), b"original")
        self.assertFalse((self.d / "pending.json").exists())
        self.assertFalse((self.d / "vocals.t1.mp3").exists())
        self.assertEqual(db.get_song("song")["status"], "ready")

    def test_restart_between_renames_restores_previous_version(self):
        self.make_edited_song()
        work = self.d.parent.parent / ".rebuild" / "song"
        (work / "new").mkdir(parents=True)
        self.d.rename(work / "previous")
        pipeline.recover_rebuild("song")
        self.assertEqual(json.loads((self.d / "analysis.json").read_text()), self.old)
        self.assertFalse(work.exists())

    def test_failed_vocal_fix_rolls_back_after_audio_was_changed(self):
        self.make_edited_song()
        job = {"fix_vocals": [], "ranges": [[0, 1]]}
        (self.d / "pending.json").write_text(json.dumps(job))

        def change_audio(d, fixes):
            (d / "vocals.mp3").write_bytes(b"changed")

        with patch.object(pipeline, "apply_vocal_fixes", side_effect=change_audio), \
                patch.object(pipeline, "analyse_vocals", side_effect=RuntimeError("pitch failed")), \
                self.assertLogs("pipeline", level="ERROR"):
            self.run_one(job)
        self.assertIn("pitch failed", db.get_song("song")["error"])
        self.assertEqual((self.d / "vocals.mp3").read_bytes(), b"original")
        self.assertEqual(json.loads((self.d / "analysis.json").read_text()), self.old)
        self.assertFalse((self.d / "pending.json").exists())

    def test_timeout_removes_separator_work_directories(self):
        self.d.mkdir(parents=True)
        src = self.d / "source.wav"
        src.touch()
        for model, folder in (("demucs", "sep"), ("roformer", "roformer")):
            with self.subTest(model=model), patch.object(pipeline, "SEPARATOR", model):
                tmp = self.d / folder
                tmp.mkdir()
                (tmp / "partial.wav").touch()
                with patch("subprocess.run", side_effect=subprocess.TimeoutExpired("split", 1)):
                    with self.assertRaises(pipeline.PipelineError):
                        pipeline.separate(src, self.d)
                self.assertFalse(tmp.exists())
                self.assertTrue(src.exists())
