"""Offline benchmark. Run python -m tools.benchmark_melody inside the app image.

The two singers are the project's VocalSet clips. These controlled mixes
test specific failure modes, not general accuracy on studio recordings.
"""
import argparse
import hashlib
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
NOTE_SAMPLES = SR // 2
PAD_SAMPLES = SR // 10  # 100 ms on each side of the sung note
STEP_SAMPLES = NOTE_SAMPLES + 2 * PAD_SAMPLES
BEAT = STEP_SAMPLES / SR
ONSET = PAD_SAMPLES / SR
OFFSET = (PAD_SAMPLES + NOTE_SAMPLES) / SR
MELODY = [53, 55, 57, 56, 60, 59, 57, 55, 53, 56, 55, 53]
UPPER_MELODY = [64, 64, 68, 67, 71, 72, 72, 71, 68, 66, 67, 64]
VOICE = Path(p.__file__).parent / "static" / "voice"


def phrase(key, pitches):
    voice = json.loads((VOICE / "voice.json").read_text())[key]
    wav, _ = librosa.load(VOICE / voice["file"], sr=SR)
    clips = []
    for pitch in pitches:
        t, length = voice["clips"]["a"][str(pitch)]
        if length < NOTE_SAMPLES / SR:
            raise ValueError(f"{key} MIDI {pitch} is too short for a 500 ms label")
        start = round((t + (length - NOTE_SAMPLES / SR) / 2) * SR)
        x = wav[start:start + NOTE_SAMPLES].copy()
        if len(x) != NOTE_SAMPLES:
            raise ValueError(f"{key} MIDI {pitch} is truncated in {voice['file']}")
        x[:441] *= np.linspace(0, 1, 441)
        x[-441:] *= np.linspace(1, 0, 441)
        clips.append(np.pad(x, (PAD_SAMPLES, PAD_SAMPLES)))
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
        t = ((index * len(pitches) + i) * STEP_SAMPLES + STEP_SAMPLES / 2) / SR
        count += any(n["t0"] <= t < n["t1"] and n["midi"] == midi for n in analysis["notes"])
    return count


def note_scores(notes, pitches):
    """One-to-one matches for half-second clips with 100 ms of padding on each side."""
    # The 50 ms onset windows are disjoint. Duplicates still count against precision.
    matched = set()
    onsets = set()
    for note in notes:
        i = round((note["t0"] - ONSET) / BEAT)
        if not 0 <= i < len(pitches) or note["midi"] != pitches[i]:
            continue
        if abs(note["t0"] - (i * BEAT + ONSET)) <= 0.05 + 1e-8:
            onsets.add(i)
            if abs(note["t1"] - (i * BEAT + OFFSET)) <= 0.1 + 1e-8:
                matched.add(i)
    hits = len(matched)
    return dict(starts=len(onsets), complete=hits, unmatched=len(notes) - hits,
                precision=hits / max(1, len(notes)), recall=hits / len(pitches),
                f1=2 * hits / (len(notes) + len(pitches)))


def si_sdr(y, ref):
    target = ref * (np.dot(y, ref) / np.dot(ref, ref))
    return 10 * np.log10(max(1e-12, target @ target) / max(1e-12, np.sum((y - target)**2)))


def passages(upper, extended):
    """Each entry has a clean reference, independent lead labels and optional harmony."""
    lead = UPPER_MELODY if upper else MELODY
    harmony = [m + (-7 if upper else 4) for m in lead]
    for i, case in enumerate(upper_examples() if upper else examples()):
        yield (*case, lead, harmony if i >= (1 if upper else 3) else None)
    if not extended:
        return
    # New sequences; some individual samples also occur in the original phrases.
    for name, key, pitches, other, gain in [
        ("Centred louder", "high", [67, 71, 73, 74, 76, 73, 71, 68, 67, 66, 68, 71],
         [60, 64, 66, 67, 69, 66, 64, 61, 60, 59, 61, 64], 1.5),
        ("Crossings", "high", [60, 63, 66, 68, 71, 68, 64, 61, 59, 61, 63, 66],
         [67, 66, 63, 61, 64, 65, 67, 68, 66, 64, 60, 59], 1),
        ("Lower lead centred", "low", [52, 54, 58, 59, 61, 63, 62, 58, 56, 54, 51, 52],
         [59, 61, 66, 67, 68, 71, 71, 66, 64, 61, 58, 59], 1),
    ]:
        ref = phrase(key, pitches)
        second = phrase("low" if key == "high" else "high", other)
        # Introduce the new singer before asking the tracker to follow them.
        yield name + " solo", np.column_stack((ref, ref)), ref, pitches, None
        mix = ref + gain * second
        yield name, np.column_stack((mix, mix)), ref, pitches, other
        if name == "Centred louder":
            continue
        # Held-out sequences: no solo preview of this melody. Keep singer
        # roles constant so the task doesn't require guessing a role swap.
        if key == "high":
            unseen = [64, 66, 67, 71, 73, 72, 68, 67, 64, 63, 61, 64]
            harmony = [57, 59, 60, 64, 65, 65, 61, 60, 57, 56, 54, 57]
        else:
            unseen = [55, 57, 60, 62, 64, 60, 58, 53, 50, 53, 57, 55]
            harmony = [63, 64, 67, 71, 72, 68, 66, 60, 57, 60, 64, 63]
        ref = phrase(key, unseen)
        mix = ref + phrase("low" if key == "high" else "high", harmony)
        yield "Held out " + key, np.column_stack((mix, mix)), ref, unseen, harmony


def charts(cases):
    """Song-time charts. Keep residual timing errors intact, without another fit."""
    clean, other = [], []
    for _, _, _, pitches, harmony in cases:
        for m, h in zip(pitches, harmony or pitches):
            t = BEAT * len(clean)
            clean.append(dict(t0=t + ONSET, t1=t + OFFSET, midi=m))
            other.append(dict(clean[-1], midi=h))
    yield "accurate", clean
    for stride in (4, 2):
        yield f"wrong-{100 // stride}", [
            dict(n, midi=n["midi"] + (3 if i % stride == 0 else 0)) for i, n in enumerate(clean)]
    yield "harmony", other
    # A short wrong section can pass the global alignment test.
    last = max(i for i, c in enumerate(cases) if c[4] is not None)
    section = next((i for i, c in enumerate(cases) if c[0] == "Both centred"), last)
    yield "local-harmony", [other[i] if i // 12 == section else n for i, n in enumerate(clean)]
    for ms in (-500, -200, 200, 500):
        yield f"offset{ms:+}", [dict(n, t0=max(0, n["t0"] + ms / 1000), t1=n["t1"] + ms / 1000)
                                for n in clean]
    yield "partial", [n for i, n in enumerate(clean) if (i // 6) % 2 == 0]
    t = len(clean) * BEAT
    yield "silence", clean + [dict(t0=t + .5, t1=t + 2.5, midi=60)]


def candidate(name, chart, unguided):
    from app import notesources
    metrics = notesources.metrics(p.pitch_line(unguided), chart)
    partial = name == "partial"
    return dict(source="offline", id=name, notes=chart, partial=partial, metrics=metrics,
                verdict=notesources.verdict(metrics, partial, "synced"))


def start_measurement():
    # Reset only the Linux process RSS high water mark, including native allocations.
    Path("/proc/self/clear_refs").write_text("5")
    return time.monotonic()


def finish(start):
    wall = time.monotonic() - start
    peak = next(l for l in Path("/proc/self/status").read_text().splitlines() if l.startswith("VmHWM:"))
    return dict(wall_s=round(wall, 4), peak_rss_kib=int(peak.split()[1]))


def score(cases, analysis, mix, split):
    # A selected chart may replace every displayed note, even during silence.
    notes = analysis.get("notes_detected", analysis["notes"])
    guide = mix
    if split:
        guide, sr = sf.read(split[0], always_2d=True)
        residual, sr2 = sf.read(split[2][1], always_2d=True)
        assert sr == sr2 == SR and guide.shape == residual.shape == mix.shape
        np.testing.assert_allclose(guide + residual, mix, rtol=0, atol=1e-6)
    output = {}
    labels = []
    for i, (name, _, ref, pitches, _) in enumerate(cases):
        start = len(labels) * BEAT
        labels.extend(pitches)
        local = [dict(n, t0=n["t0"] - start, t1=n["t1"] - start) for n in notes
                 if start <= n["t0"] < len(labels) * BEAT]
        sl = slice(i * len(ref), (i + 1) * len(ref))
        output[name] = dict(midpoint=hits({"notes": notes}, i, pitches),
                            si_sdr_db=round(float(si_sdr(guide[sl].mean(axis=1), ref)), 3),
                            **note_scores(local, pitches))
    return dict(model=analysis["note_model"], tuning=analysis["tuning"],
                midpoint=sum(r["midpoint"] for r in output.values()),
                silence=sum(n["t0"] >= len(labels) * BEAT for n in notes),
                reviews=sum("review" in n for n in notes), passages=output,
                **note_scores(notes, labels))


def benchmark(d, separator, upper=False, extended=False, scenarios=False, replay=None):
    cases = list(passages(upper, extended))
    for name, audio, ref, pitches, _ in cases:
        if len(audio) != len(ref) or len(ref) != len(pitches) * STEP_SAMPLES:
            raise ValueError(f"{name}: audio duration does not match the scoring grid")
    stems = np.concatenate([x for _, x, _, _, _ in cases])
    mixed = np.vstack((stems, np.zeros((SR * 3, 2))))
    vocals, band = d / "vocals.wav", d / "no_vocals.wav"
    t0 = time.monotonic()
    if replay:
        vocals, band = replay / separator / "vocals.wav", replay / separator / "no_vocals.wav"
        if any(sf.info(path).frames != len(mixed) for path in (vocals, band)):
            raise ValueError("Replay stem length does not match the selected benchmark")
    elif separator == "vocals":
        sf.write(vocals, mixed, SR, subtype="FLOAT")
        sf.write(band, np.zeros_like(mixed), SR)
    else:
        p.SEPARATOR = separator
        p.SEPARATOR_ID = p.DEMUCS_MODEL if separator == "demucs" else p.ROFORMERS[separator]
        src = d / "source.wav"
        sf.write(src, mixed + backing(len(mixed)), SR)
        p.separate(src, d)
    runs = {}
    report = dict(separator=separator, separation_s=time.monotonic() - t0, runs=runs)
    if replay:
        report.update(separation_s=None, replay_sha256=hashlib.sha256(vocals.read_bytes()).hexdigest())
    elif separator != "vocals":
        import resource
        report["separator_children_peak_rss_kib"] = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    mix, sr = sf.read(vocals, always_2d=True)
    assert sr == SR
    report["pcm_sha256"] = hashlib.sha256(mix.tobytes()).hexdigest()
    print(f"{separator} replay" if replay else f"{separator} separation {report['separation_s']:.1f}s",
          flush=True)
    start = start_measurement()
    standard = p.analyse_vocals(vocals)
    runs["standard"] = dict(**finish(start), **score(cases, standard, mix, None))
    # Share the expensive chart-independent model inference for exact paired comparisons.
    start = start_measurement()
    with p.vocal_candidates(d, vocals) as prepared:
        report["preparation"] = finish(start)
        for mode in ("high", "experimental"):
            unguided = None
            for name, chart in [("none", None), *(charts(cases) if scenarios else ())]:
                pick = candidate(name, chart, unguided) if chart else None
                start = start_measurement()
                an, split = p.compare_vocals(d, vocals, band, True, prepared=prepared,
                                             experimental=mode == "experimental", chart=pick)
                timing = finish(start)
                if chart is None:
                    unguided = an
                timing["wall_s"] = round(timing["wall_s"] + report["preparation"]["wall_s"], 4)
                timing["peak_rss_kib"] = max(timing["peak_rss_kib"], report["preparation"]["peak_rss_kib"])
                row = runs[f"{mode}/{name}"] = dict(**timing, **score(cases, an, mix, split))
                if pick:
                    row.update(verdict=pick["verdict"], alignment=pick["metrics"])
                print(f"{mode}/{name} {row['midpoint']} midpoint, {row['complete']} complete, "
                      f"F1 {row['f1']:.1%}, {row['silence']} in rest, {row['wall_s']:.2f}s", flush=True)
    print("Passage                  Standard High Experimental")
    for name, *_ in cases:
        print(f"{name:<24}", *(runs[m]["passages"][name]["midpoint"]
                               for m in ("standard", "high/none", "experimental/none")))
    return report


def environment():
    from importlib.metadata import version
    import platform
    cpu = next((l for l in Path("/proc/cpuinfo").read_text().splitlines() if l.startswith("model name")),
               platform.machine())
    return dict(cpu=cpu.split(":")[-1].strip(), threads=p.THREADS, python=platform.python_version(),
                versions={s: version(s) for s in ("torch", "torchaudio", "numpy", "scipy", "soundfile",
                          "librosa", "onnxruntime", "swift-f0", "demucs", "audio-separator")},
                game=p.GAME_MODEL.name, karaoke=p.KARAOKE_MODEL.name, pitch=p.PITCH_MODEL,
                roformer=p.ROFORMERS["roformer"], demucs=p.DEMUCS_MODEL)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upper-lead", action="store_true", help="Test a higher lead and lower harmony")
    parser.add_argument("--separators", nargs="+", choices=("vocals", "roformer", "demucs"), default=["vocals"])
    parser.add_argument("--extended", action="store_true", help="Append new VocalSet melodies and crossings")
    parser.add_argument("--charts", action="store_true", help="Also measure fixed song-time charts")
    parser.add_argument("--replay", type=Path, help="Read saved DIR/<separator>/{vocals,no_vocals}.wav")
    parser.add_argument("--json", type=Path, help="Write paired measurements as JSON")
    args = parser.parse_args()
    torch.set_num_threads(p.THREADS)
    report = dict(environment=environment(), upper=args.upper_lead, extended=args.extended, results=[])
    for model in args.separators:
        with tempfile.TemporaryDirectory() as tmp:
            report["results"].append(benchmark(Path(tmp), model, args.upper_lead, args.extended,
                                               args.charts, args.replay))
        if args.json:
            args.json.write_text(json.dumps(report, indent=2, default=float) + "\n")
