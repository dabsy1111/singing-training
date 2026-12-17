"""Deterministic two-voice fixtures. Model integration runs in the app image."""
import json
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

import numpy as np

from app import accuracy, pipeline as p, polyphonic as poly

AUDIO = all(find_spec(name) for name in ("soundfile", "librosa", "scipy"))
SR = 44100


def note(pitch, start=.1, end=.6):
    return {"t0": start, "t1": end, "midi": pitch}


def voice(pitch, shape, cents=0, vibrato=0):
    t = np.arange(SR // 2) / SR
    midi = pitch + cents / 100 + vibrato * np.sin(2 * np.pi * 5 * t)
    phase = np.cumsum(440 * 2 ** ((midi - 69) / 12)) * (2 * np.pi / SR)
    return .2 * sum(a * np.sin(i * phase) for i, a in enumerate(shape, 1))


def track(pitch, notes, tuning=0):
    return dict(contour=pitch, notes=notes, tuning=tuning, high_accuracy=True,
                _db=np.full(len(pitch), -20.), _confidence=np.full(len(pitch), .95))


def chart(notes, verdict="use"):
    return dict(source="test", id="1", verdict=verdict, notes=notes)


class SelectionTests(unittest.TestCase):
    def test_consistent_local_rival_does_not_override_anchored_singer(self):
        detected = [dict(note(60, i, i+.5), review="polyphonic") for i in (0, 1, 2)]
        prior = [note(67, i, i+.5) for i in (0, 1, 2, 9)]
        self.assertEqual(poly.check_identity(prior, detected), prior[-1:])
        self.assertEqual(poly.check_identity(prior[:1], detected), prior[:1])

    def test_stem_bonus_needs_local_agreement_and_rejects_octaves(self):
        prior = [note(60, 0, .5), note(64, .7, 1.2), note(67, 1.4, 1.9)]
        line = [60]*50 + [None]*20 + [64]*50 + [None]*20 + [67]*50
        tracks = {"mix": track(line, []), "lead": track(line, [])}
        self.assertEqual(poly.supported_chart(tracks, prior, line), prior)
        self.assertEqual(poly.supported_chart(tracks, prior, [55]*190), [])
        tracks["backing"] = track([72] * 190, [])
        self.assertNotIn(prior[0], poly.supported_chart(tracks, prior, line))
        self.assertEqual(poly.supported_chart(tracks, [note(60, .2, .7)], line), [])
        self.assertEqual(poly.supported_chart(tracks, [note(67, 2, 2.7)], line), [])

    def test_crossing_uses_solo_identity_on_either_side(self):
        def v(m, colour):
            return poly.Voice(m, np.full(30, float(m)), np.eye(6)[colour])
        groups = [poly.Attack(0, 30, [v(62, 0)]), poly.Attack(40, 70, [v(61, 0), v(67, 1)]),
                  poly.Attack(80, 110, [v(59, 1), v(63, 0)])]
        tracks = {"mix": track([62] * 40 + [67] * 40 + [59] * 30, [])}
        wrong = [note(62, 0, .3), note(67, .4, .7), note(59, .8, 1.1)]
        for prior in ([], wrong):
            self.assertEqual([v.pitch for _, _, v, _ in poly.choose(groups, tracks, prior)], [61, 63])

    def test_unreliable_neighbours_block_local_prior(self):
        voices = [poly.Voice(p, np.full(50, p), np.ones(6)) for p in (60, 67)]
        groups = [poly.Attack(i, i+50, voices) for i in (10, 80, 150)]
        tracks = {"mix": track([None] * 200, [])}
        wrong = [note(59), note(67, .8, 1.3), note(72, 1.5, 2.)]
        self.assertEqual(list(poly.choose(groups, tracks, wrong)), [])

    @unittest.skipUnless(find_spec("requests"), "requires the chart module's HTTP library")
    def test_chart_choice_keeps_detection_and_merge_semantics(self):
        detected = [note(60), note(65, 2, 2.5)]
        a = dict(notes=detected)
        found = {"candidates": [chart([note(64)], "merge")]}
        p.apply_note_choice(a, found)
        self.assertEqual(a["notes"], [note(64), detected[1]])
        self.assertEqual(a["notes_detected"], detected)
        p.apply_note_choice(a, found, "detected")
        self.assertEqual(a["notes"], detected)
        self.assertNotIn("note_source", a)


@unittest.skipUnless(AUDIO, "requires app audio libraries")
class AudioTests(unittest.TestCase):
    def setUp(self):
        import soundfile as sf
        self.sf = sf
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        self.path = self.d / "mix.wav"
        self.lead = voice(64, [.7, 1, .6])
        self.other = voice(57, [1, .5, .25])
        self.write(self.lead + self.other)

    def write(self, x, channels=1):
        padded = np.pad(x, SR // 10)
        self.sf.write(self.path, np.repeat(padded[:, None], channels, axis=1), SR, subtype="FLOAT")

    def compare(self, candidate=None, choice=None):
        mix = track([None]*10 + [57]*50 + [None]*10, [note(57)])
        prepared = ({"mix": self.path}, {"mix": mix})
        with patch.object(p, "external_notes", side_effect=AssertionError("network lookup")):
            result, split = p.compare_vocals(self.d, self.path, None, False, chart=candidate,
                                             choice=choice, prepared=prepared, experimental=True)
        self.assertIsNone(split)
        json.dumps(result)
        return result

    def test_chart_can_recover_pitch_absent_from_neural_tracks(self):
        self.assertEqual(self.compare()["notes"], [note(57)])
        prior = chart([note(64, .13, .58)])
        a = self.compare(prior)
        self.assertEqual(a["notes"], prior["notes"])
        self.assertEqual(a["notes_detected"], [dict(note(64), review="polyphonic")])
        self.assertAlmostEqual(a["contour"][30], 64, delta=.1)
        self.assertEqual(len(a["contour"]), 70)
        self.assertEqual(self.compare(prior, "detected")["notes"], [note(57)])

    def test_unsupported_octave_misalignment_and_rejected_explicit_choice(self):
        for n in [note(76), note(55), note(64, .3, .8), note(64, .6, 1.1)]:
            a = self.compare(chart([n]))
            self.assertEqual(a["notes_detected"], [note(57)])
        explicit = self.compare(chart([note(64)], "no"), "test:1")
        self.assertEqual(explicit["notes"][0]["midi"], 64)
        self.assertEqual(explicit["notes_detected"], [note(57)])
        self.assertEqual(explicit["notes"][0]["review"], "chart")

    def test_tuning_quiet_vibrato_and_repeated_attacks(self):
        x = voice(64, [.7, 1, .6], 35, .27) + voice(57, [1, .5, .25], 35)
        self.write(.02 * np.r_[x, np.zeros(SR // 10), x], 2)
        groups = list(poly.attacks(self.path, .35, 130))
        self.assertEqual([(g.start, g.end) for g in groups], [(10, 60), (70, 120)])
        tracks = {"mix": track([None]*130, [], 35)}
        line, notes, _ = poly.recover(groups, tracks, [None]*130, [], [note(64), note(64, .7, 1.2)])
        self.assertEqual([n["midi"] for n in notes], [64, 64])
        self.assertIsNone(line[65])
        self.assertAlmostEqual(np.median(line[10:60]), 64.35, delta=.12)
        self.assertGreater(np.ptp(line[10:60]), .3)

    def test_silence_short_empty_and_octave(self):
        for length in (0, 150, SR):
            self.sf.write(self.path, np.zeros(length), SR)
            self.assertEqual(list(poly.attacks(self.path, 0, 100)), [])
            if length == 0:
                a, split = p.compare_vocals(self.d, self.path, None, True, experimental=True)
                self.assertEqual((a["notes"], a["contour"], split), ([], [], None))
        x = voice(57, [.4, 1, .3, .5, .3, .2])
        self.assertEqual([v.pitch for v in poly.fundamentals(x, SR, 0)], [57])
        self.assertEqual(poly.fundamentals(x[:500], SR, 0), [])

    def test_long_runs_bound_fft_workspace(self):
        self.write(np.tile(self.lead, 24))
        with patch.object(poly, "fundamentals", return_value=[]) as f:
            list(poly.attacks(self.path, 0, 1220))
            f.assert_not_called()

    def test_quiet_passage_with_bleed_keeps_adaptive_detection(self):
        self.write(np.r_[self.lead, np.zeros(SR // 5), .015 * (self.lead + self.other)])
        groups = list(poly.attacks(self.path, 0, 140))
        self.assertTrue(groups)
        self.assertTrue(all(g.end <= 60 for g in groups))

    def test_benchmark_never_scores_displayed_chart(self):
        if not find_spec("torch"):
            self.skipTest("benchmark requires torch")
        from tools.benchmark_melody import charts, score
        audio = np.tile(np.pad(self.lead, SR // 10), 12)
        mix = np.column_stack((audio, audio))
        cases = [("pair", mix, audio, [64] * 12, [57] * 12)]
        priors = dict(charts(cases))
        for name, count in [("wrong-25", 3), ("wrong-50", 6), ("harmony", 12)]:
            self.assertEqual(sum(n["midi"] != 64 for n in priors[name]), count)
        a = dict(notes=priors["silence"], notes_detected=[], tuning=0, note_model="test")
        metrics = score(cases, a, mix, None)
        self.assertEqual((metrics["midpoint"], metrics["complete"], metrics["silence"]), (0, 0, 0))
        a["notes_detected"] = [note(57, 9, 9.1)]
        self.assertEqual(score(cases, a, mix, None)["silence"], 1)

    def test_standard_ignores_experimental_flag(self):
        with patch.object(p, "NOTE_MODEL", "contour"), patch.object(p, "PITCH_MODEL", "swiftf0"), \
                patch.object(p, "_swiftf0", return_value=(np.full(71, 440.), np.ones(71))), \
                patch.object(poly, "attacks", side_effect=AssertionError("standard path")):
            with patch.object(p, "POLYPHONIC", False):
                original = p.analyse_vocals(self.path)
            with patch.object(p, "POLYPHONIC", True):
                self.assertEqual(p.analyse_vocals(self.path), original)
            self.assertEqual([n["midi"] for n in original["notes"]], [69])
            self.assertNotIn("high_accuracy", original)

    def test_mask_crosses_block_boundary_and_reconstructs_each_channel(self):
        for c in (1, 2):
            x = np.zeros((SR*11, c), dtype="f")
            start = 980 * 441
            sl = slice(start, start + len(self.lead))
            x[sl] = (self.lead + self.other)[:, None]
            if c == 2:
                x[sl, 1] *= .97
            self.sf.write(self.path, x, SR, subtype="FLOAT")
            band = self.d / "band.wav"
            self.sf.write(band, np.zeros_like(x), SR)
            patches = [(980, np.full(50, 64.), np.full(50, 57.))]
            guide, _, (_, residual) = accuracy.render_split(
                {"mix": self.path}, [dict(t0=0, t1=11, source="mix")], band, self.d,
                poly.masked_audio(self.path, patches))
            y, sr = self.sf.read(guide, always_2d=True)
            z, sr2 = self.sf.read(residual, always_2d=True)
            self.assertEqual((y.shape, z.shape, sr, sr2), (x.shape, x.shape, SR, SR))
            np.testing.assert_allclose(y + z, x, atol=1e-6)
            self.assertLess(np.linalg.norm(y[sl, 0] - self.lead), np.linalg.norm(self.other))


@unittest.skipUnless(AUDIO and find_spec("torch") and find_spec("swift_f0")
                     and p.KARAOKE_MODEL.is_file() and (p.GAME_MODEL / "encoder.onnx").is_file(),
                     "requires the app image with models")
class VocalSetTests(unittest.TestCase):
    def test_centred_vocalset_and_chart_scoring(self):
        import torch
        from tools.benchmark_melody import benchmark
        torch.set_num_threads(p.THREADS)
        with tempfile.TemporaryDirectory() as tmp:
            result = benchmark(Path(tmp), "vocals", upper=True, scenarios=True)
        runs = result["runs"]
        standard = runs["standard"]
        self.assertEqual((standard["midpoint"], standard["complete"]), (25, 22))
        base = runs["high/none"]
        recovered = runs["experimental/none"]
        self.assertGreaterEqual(recovered["passages"]["Both centred"]["midpoint"], 8)
        self.assertGreaterEqual(runs["experimental/accurate"]["passages"]["Both centred"]["midpoint"], 11)
        self.assertGreater(recovered["passages"]["Both centred"]["si_sdr_db"],
                           standard["passages"]["Both centred"]["si_sdr_db"])
        self.assertLessEqual(recovered["wall_s"], 1.5 * base["wall_s"])
        for name, row in runs.items():
            self.assertEqual(row["silence"], 0, name)
            if name.startswith("experimental/"):
                self.assertGreaterEqual(row["midpoint"], recovered["midpoint"], name)
