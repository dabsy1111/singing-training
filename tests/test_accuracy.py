"""No model weights or network needed for the melody decision tests."""
import json
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

import numpy as np

from app import accuracy, pipeline


def note(a, b, pitch=60):
    return {"t0": a, "t1": b, "midi": pitch}


def track(midi, notes, db=-20):
    return {"contour": midi, "notes": notes, "tuning": 0,
            "_confidence": np.full(len(midi), 0.96), "_db": np.full(len(midi), db)}


class AccuracyTests(unittest.TestCase):
    def test_quiet_gate_requires_pitch_evidence_and_limits_gain(self):
        db = np.repeat([-10, -44, -44, -56], 50)
        confidence = np.repeat([0.95, 0.95, 0.55, 0.95], 50)
        on = accuracy.adaptive_gate(db, confidence, 0.5)
        self.assertTrue(on[:100].all())
        self.assertFalse(on[100:].any())

    def test_only_short_weak_octave_errors_are_corrected(self):
        for length, confidence, correct in [(8, 0.6, True), (8, 0.97, False), (30, 0.6, False)]:
            pitch = np.r_[np.full(20, 60.), np.full(length, 72.), np.full(20, 60.)]
            fixed = accuracy.fix_octaves(pitch, np.full(len(pitch), confidence))
            self.assertEqual(fixed.sum(), length if correct else 0)
            self.assertEqual(pitch[22], 60 if correct else 72)

    def test_gap_recovery_respects_detected_notes_and_rejects_unsteady_pitch(self):
        notes = [note(0, 0.4)]
        extra = [note(0.2, 0.6), note(0.62, 0.92), note(1, 1.4)]
        pitch = np.r_[np.full(100, 60.), np.tile([59., 61.], 20)]
        out = accuracy.complete_notes(notes, extra, pitch, np.ones(140), np.zeros(140, bool))
        self.assertEqual(out, notes + [dict(extra[1], review="recovered")])

    def test_short_gap_needs_independent_confirmation(self):
        extra = [note(0, 0.12), note(0.2, 0.3), note(0.4, 0.48)]
        args = ([], extra, np.full(50, 60.), np.ones(50), np.zeros(50, bool))
        self.assertEqual(accuracy.complete_notes(*args), [])
        out = accuracy.complete_notes(*args, verify_short=lambda a, b, m: (a, b, m) == (20, 30, 60))
        self.assertEqual(out, [dict(extra[1], review="recovered")])

    @unittest.skipUnless(find_spec("librosa"), "requires the audio dependencies")
    def test_short_note_pitch_check(self):
        samples = np.sin(2 * np.pi * 440 * np.arange(1920) / 16000)
        self.assertTrue(accuracy.confirms_pitch(samples, 69, 16000))
        self.assertFalse(accuracy.confirms_pitch(samples, 70, 16000))
        self.assertFalse(accuracy.confirms_pitch(samples[:500], 69, 16000))

    @unittest.skipUnless(all(find_spec(name) for name in ("librosa", "torch", "soundfile")),
                         "requires the audio dependencies")
    def test_upper_benchmark_scores_labels_measured_from_audio(self):
        from tools.benchmark_melody import SR, UPPER_MELODY, charts, hits, note_scores, passages

        cases = list(passages(upper=True, extended=False))
        notes = []
        offset = 0
        for name, audio, ref, pitches, _ in cases:
            # Infer note boundaries from digital silence, independently of the
            # benchmark's timing constants. The fades zero both endpoint samples.
            active = np.flatnonzero(ref)
            runs = np.split(active, np.flatnonzero(np.diff(active) > 100) + 1)
            self.assertEqual(len(runs), 12, name)
            self.assertEqual(len(audio), 370440, name)
            self.assertEqual(len(ref), len(audio))
            for midi, run in zip(pitches, runs):
                notes.append(note((offset + int(run[0])) / SR,
                                  (offset + int(run[-1]) + 1) / SR, midi))
            offset += len(audio)

        self.assertEqual(cases[3][0], "Both centred")
        self.assertAlmostEqual(notes[36]["t0"], 25.3, delta=2 / SR)
        self.assertEqual(hits({"notes": notes[36:48]}, 3, UPPER_MELODY), 12)
        for i, (name, _, _, pitches, _) in enumerate(cases):
            self.assertEqual(hits({"notes": notes}, i, pitches), 12, name)
        self.assertEqual(note_scores(notes, UPPER_MELODY * len(cases))["complete"], 60)
        for measured, expected in zip(notes, dict(charts(cases))["accurate"], strict=True):
            for key in ("t0", "t1"):
                self.assertAlmostEqual(measured[key], expected[key], delta=2 / SR)

    @unittest.skipUnless(all(find_spec(name) for name in ("librosa", "torch", "soundfile")),
                         "requires the audio dependencies")
    def test_benchmark_counts_duplicates_and_late_endings(self):
        from tools.benchmark_melody import note_scores
        pred = [note(0.05, 0.7), note(0.11, 0.61), note(0.8, 1.41, 61), note(1.5, 2., 63)]
        scores = note_scores(pred, [60, 61, 62])
        self.assertEqual(scores["complete"], 1)
        self.assertEqual(scores["starts"], 2)
        self.assertEqual(scores["unmatched"], 3)
        self.assertAlmostEqual(scores["f1"], 2 / 7)

    def test_repeated_attack_and_silent_tail(self):
        pitch = np.repeat([60., np.nan, 60., np.nan], [20, 8, 15, 7])
        db = np.where(np.isfinite(pitch), -20., -60.)
        notes = [note(0, 0.5)]
        out = list(accuracy.refine_boundaries(notes, pitch, db))
        self.assertEqual(out, [dict(note(0, 0.2), review="repeat"),
                               dict(note(0.28, 0.43), review="repeat")])
        json.dumps(out)
        # Missing pitch without a drop in level and vice versa must not cut the note.
        self.assertEqual(list(accuracy.refine_boundaries(notes, pitch, np.full(50, -20.))), notes)
        self.assertEqual(list(accuracy.refine_boundaries(notes, np.full(50, 60.), db)), notes)

    def test_track_continuity_yields_to_clear_evidence_and_long_rests(self):
        first = ({"centre": 0.9, "mix": 0.6}, 0, 40)
        last = ({"centre": 0.9, "mix": 0.6}, 120, 160)
        for margin, want in [(0.04, "centre"), (0.3, "mix")]:
            middle = ({"centre": 0.6, "mix": 0.6 + margin}, 60, 100)
            self.assertEqual(accuracy.source_path([first, middle, last]), ["centre", want, "centre"])
        after_rest = ({"centre": 0.6, "mix": 0.61}, 150, 190)
        self.assertEqual(accuracy.source_path([first, after_rest]), ["centre", "mix"])

    def test_switches_in_rests_keep_one_timeline(self):
        tracks = {
            "mix": track([60] * 40 + [None] * 20 + [65] * 40, [note(0, 0.4)]),
            "lead": track([None] * 60 + [65] * 40, [note(0.6, 1, 65)]),
        }
        contour, notes, spans = accuracy.select(tracks)
        self.assertEqual(contour, tracks["mix"]["contour"])
        self.assertEqual(notes, [note(0, 0.4), note(0.6, 1, 65)])
        self.assertEqual([s["source"] for s in spans], ["mix", "lead"])
        self.assertEqual(spans[0]["t1"], spans[1]["t0"])

    def test_weak_lead_does_not_replace_mix(self):
        tracks = {"mix": track([60] * 100, [note(0, 1)]),
                  "lead": track([64] * 100, [note(0, 1, 64)], -43)}
        _, notes, spans = accuracy.select(tracks)
        self.assertEqual(spans[0]["source"], "mix")
        self.assertEqual(notes[0]["review"], "conflict")

    def test_aligned_chart_can_resolve_conflicting_tracks(self):
        tracks = {"mix": track([64] * 100, [note(0, 1, 64)]),
                  "backing": track([60] * 100, [note(0, 1)])}
        self.assertEqual(accuracy.select(tracks)[2][0]["source"], "mix")
        contour, notes, spans = accuracy.select(tracks, [note(0, 1)])
        self.assertEqual(spans[0]["source"], "backing")
        self.assertEqual(notes[0]["review"], "backing")
        self.assertEqual(contour, [60] * 100)
        json.dumps(spans)

    def test_single_track_and_silence(self):
        for pitch in ([None] * 120, [60] * 900):
            notes = [] if pitch[0] is None else [note(0, 4), note(4, 9)]
            line, out, spans = accuracy.select({"mix": track(pitch, notes)})
            self.assertEqual(line, pitch)
            self.assertEqual(out, notes)
            self.assertEqual(len(spans), 1)

    def test_standard_mode_remains_default(self):
        from app.db import DEFAULT_SETTINGS
        self.assertFalse(DEFAULT_SETTINGS["highAccuracy"])
        with patch.object(pipeline.db, "get_settings", return_value=DEFAULT_SETTINGS), \
                patch.object(pipeline, "renote", return_value={}) as reuse, \
                patch.object(pipeline, "can_renote", return_value=True), \
                patch.object(pipeline, "needs_separating", return_value=False), \
                patch.object(pipeline, "is_split", return_value=False):
            pipeline._process("s", pipeline.song_dir("s"), {"reanalyse": True})
        reuse.assert_called_once()

    def test_switching_to_standard_rebuilds_the_adaptive_guide_if_possible(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            for name in ("vocals.mp3", "accompaniment.mp3", "band.mp3", "backing.mp3"):
                (d / name).touch()
            (d / "analysis.json").write_text(json.dumps({
                "v": 5, "lead_split": True, "backing": True, "melody_sources": [{"source": "centre"}],
            }))
            self.assertTrue(pipeline.can_renote(d, True))
            (d / "source.wav").touch()
            self.assertFalse(pipeline.can_renote(d, True))
