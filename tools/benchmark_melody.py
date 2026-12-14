"""Offline benchmark. Run python -m tools.benchmark_melody inside the app image.

The two singers are the project's VocalSet clips. These controlled mixes
test specific failure modes, not general accuracy on studio recordings.
"""
import argparse
import json
import tempfile
import time
from pathlib import Path

import librosa
import numpy as np
import soundfile as sf
import torch

from app import pipeline as p

SR = 44100
BEAT = 0.7
MELODY = [53, 55, 57, 56, 60, 59, 57, 55, 53, 56, 55, 53]
UPPER_MELODY = [64, 64, 68, 67, 71, 72, 72, 71, 68, 66, 67, 64]
VOICE = Path(p.__file__).parent / "static" / "voice"


def phrase(key, pitches):
    voice = json.loads((VOICE / "voice.json").read_text())[key]
    wav, _ = librosa.load(VOICE / voice["file"], sr=SR)
    clips = []
    for pitch in pitches:
        t, length = voice["clips"]["a"][str(pitch)]
        if length < 0.5:
            raise ValueError(f"{key} MIDI {pitch} is too short for a 500 ms label")
        start = round((t + (length - 0.5) / 2) * SR)
        x = wav[start:start + SR // 2].copy()
        x[:441] *= np.linspace(0, 1, 441)
        x[-441:] *= np.linspace(1, 0, 441)
        clips.append(np.pad(x, 4410))
    return np.concatenate(clips)


def examples():
    low = phrase("low", MELODY)
    high = phrase("high", [m + 4 for m in MELODY])
    lead = np.column_stack((low, low))
    harmony = np.column_stack((high, np.roll(high, 880)))
    t = np.arange(len(low)) / SR
    # Vary playback position smoothly for a roughly 35-cent vibrato.
    vib = np.interp(t + 0.0006 * np.sin(2 * np.pi * 5.5 * t), t, low)
    yield "solo", lead, low
    yield "quiet (-34 dB)", lead * 0.02, low * 0.02
    yield "vibrato", np.column_stack((vib, vib)), vib
    for g in (0.5, 1, 1.5):
        yield f"harmony x{g}", lead + g * harmony, low


def upper_examples():
    """Swap singers, move the harmony below the melody and vary stereo placement."""
    top = phrase("high", UPPER_MELODY)
    other = phrase("low", [p - 7 for p in UPPER_MELODY])
    lead = np.column_stack((top, top))
    low = np.column_stack((other, np.roll(other, 531)))
    yield "High lead, solo", lead, top
    yield "Low harmony x1", lead + low, top
    yield "Low harmony x1.5", lead + 1.5 * low, top
    yield "Both centred", lead + np.column_stack((other, other)), top
    yield "Lead off centre", np.column_stack((top, top * 0.6)) + low, top * 0.8


def backing(n):
    t = np.arange(n) / SR
    chords = sum(np.sin(2 * np.pi * f * t) for f in (130.81, 196, 261.63, 329.63))
    return np.column_stack((chords, chords)) * (0.06 * np.exp(-3 * (t % BEAT)))[:, None]


def hits(analysis, index, pitches=MELODY):
    count = 0
    for i, midi in enumerate(pitches):
        t = (index * len(pitches) + i + 0.5) * BEAT
        count += any(n["t0"] <= t < n["t1"] and n["midi"] == midi for n in analysis["notes"])
    return count


def note_scores(notes, pitches):
    """One-to-one matches for half-second clips with 100 ms of padding on each side."""
    # The 50 ms onset windows are disjoint. Duplicates still count against precision.
    matched = set()
    onsets = set()
    for note in notes:
        i = round((note["t0"] - 0.1) / BEAT)
        if not 0 <= i < len(pitches) or note["midi"] != pitches[i]:
            continue
        if abs(note["t0"] - (i * BEAT + 0.1)) <= 0.05 + 1e-8:
            onsets.add(i)
            if abs(note["t1"] - (i * BEAT + 0.6)) <= 0.1 + 1e-8:
                matched.add(i)
    hits = len(matched)
    return dict(starts=len(onsets), complete=hits, unmatched=len(notes) - hits,
                precision=hits / max(1, len(notes)), recall=hits / len(pitches),
                f1=2 * hits / (len(notes) + len(pitches)))


def si_sdr(y, ref):
    target = ref * (np.dot(y, ref) / np.dot(ref, ref))
    return 10 * np.log10(max(1e-12, target @ target) / max(1e-12, np.sum((y - target)**2)))


def benchmark(d, separator, upper=False):
    cases = list(upper_examples() if upper else examples())
    pitches = UPPER_MELODY if upper else MELODY
    stems = np.concatenate([x for _, x, _ in cases])
    ref = np.concatenate([y for _, _, y in cases])
    silence = np.zeros((SR * 3, 2))
    vocals, band = d / "vocals.wav", d / "no_vocals.wav"
    t0 = time.monotonic()
    if separator == "vocals":
        sf.write(vocals, np.vstack((stems, silence)), SR, subtype="FLOAT")
        sf.write(band, np.zeros((len(stems) + len(silence), 2)), SR)
    else:
        p.SEPARATOR = separator
        p.SEPARATOR_ID = p.DEMUCS_MODEL if separator == "demucs" else p.ROFORMERS[separator]
        src = d / "source.wav"
        mixed = np.vstack((stems, silence))
        sf.write(src, mixed + backing(len(mixed)), SR)
        p.separate(src, d)
    print(f"{separator} separation {time.monotonic() - t0:.1f}s", flush=True)
    standard = p.analyse_vocals(vocals)
    t1 = time.monotonic()
    high, split = p.compare_vocals(d, vocals, band, True)
    print(f"Comparison took {time.monotonic() - t1:.1f}s. Correct pitches at 12 note centres per row")
    print("Case                  Standard   High")
    for i, (name, _, _) in enumerate(cases):
        print(f"{name:<22} {hits(standard, i, pitches):>6} {hits(high, i, pitches):>6}")
    for name, an in (("standard", standard), ("high", high)):
        scores = note_scores(an["notes"], pitches * len(cases))
        print(name, "pitch + onset {starts}, complete {complete}, unmatched {unmatched}, "
              "precision {precision:.1%}, recall {recall:.1%}, F1 {f1:.1%}".format(**scores))
        extra = sum(n["t0"] > len(stems) / SR + 0.1 for n in an["notes"])
        print(name, "notes starting during the final 3s without vocals:", extra)
    if split:
        y = sf.read(split[0])[0].mean(axis=1)
        x = sf.read(vocals)[0].mean(axis=1)
        h = slice(len(cases[0][2]) if upper else len(ref) // 2, len(ref))
        print(f"Harmony section lead SI-SDR, mix {si_sdr(x[h], ref[h]):.1f} dB, guide {si_sdr(y[h], ref[h]):.1f} dB")
        b = sf.read(split[2][1])[0].mean(axis=1)
        np.testing.assert_allclose(y + b, x, atol=1e-6)
    print("Source changes", [(s["t0"], s["source"]) for s in high["melody_sources"]], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upper-lead", action="store_true", help="Test a higher lead and lower harmony")
    parser.add_argument("--separators", nargs="+", choices=("vocals", "roformer", "demucs"), default=["vocals"])
    args = parser.parse_args()
    torch.set_num_threads(p.THREADS)
    for model in args.separators:
        with tempfile.TemporaryDirectory() as tmp:
            benchmark(Path(tmp), model, args.upper_lead)
