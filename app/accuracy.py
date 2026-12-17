"""Optional high-accuracy melody analysis. Pitch and confidence use 10 ms frames."""
import numpy as np

HOP = 0.01


def adaptive_gate(db, confidence, threshold):
    """Lower the normal gate by up to 12 dB for confident pitches."""
    floor = np.percentile(db, 95) - 30
    # Short blocks keep the first soft syllable after a loud chorus audible.
    blocks = np.pad(db, (0, -len(db) % 25), mode="edge").reshape(-1, 25)
    local = np.percentile(blocks, 90, axis=1).repeat(25)[:len(db)]
    return (db > floor) | ((db > np.maximum(floor - 12, local - 14))
                           & (confidence >= max(threshold, 0.74)))


def level_for_detection(audio, sr, db):
    """Lift quiet phrases for the models only. Always gate on the original level."""
    from scipy.ndimage import maximum_filter1d, uniform_filter1d
    peak = maximum_filter1d(db, 31)
    lift = np.clip(np.percentile(db, 95) - 8 - peak, 0, 24)
    gain = 10 ** (uniform_filter1d(lift, 13) / 20)
    frames = np.arange(len(db)) * (sr * HOP)
    out = np.empty_like(audio)
    for i in range(0, len(audio), sr * 30):
        chunk = audio[i:i + sr * 30]
        out[i:i + len(chunk)] = chunk * np.interp(np.arange(i, i + len(chunk)), frames, gain)
    return out


def fix_octaves(midi, confidence):
    """Repair brief, weak octave excursions between two stable, matching pitches."""
    fixed = np.zeros(len(midi), dtype=bool)
    jumps = np.flatnonzero(np.abs(np.diff(midi)) > 9) + 1
    for a, b in zip(jumps, jumps[1:]):
        if b - a > 12 or a < 8 or b + 8 > len(midi):
            continue
        sides = np.r_[midi[a - 8:a], midi[b:b + 8]]
        mid = midi[a:b]
        if not np.isfinite(sides).all() or not np.isfinite(mid).all() or np.ptp(sides) > 0.8:
            continue
        offset = np.median(mid) - np.median(sides)
        if abs(abs(offset) - 12) < 0.65 and np.median(confidence[a:b]) < 0.8:
            midi[a:b] -= np.sign(offset) * 12
            fixed[a:b] = True
    return fixed


def refine_boundaries(notes, pitch, db):
    """Split repeated attacks and trim tails only at sustained, unpitched silence."""
    for note in notes:
        a, b = (round(note[k] / HOP) for k in ("t0", "t1"))
        values = pitch[a:b]
        same = np.abs(values - note["midi"]) < 0.75
        if same.sum() < 9:
            yield note
            continue
        # A consonant, pitch scoop or tracker dropout alone isn't a rest.
        level = db[a:b]
        quiet = ~np.isfinite(values) & (level < np.median(level[same]) - 18)
        start = 0
        for left, right in np.flatnonzero(np.diff(np.r_[False, quiet, False])).reshape(-1, 2):
            left, right = int(left), int(right)
            if right - left < 4 or same[start:left].sum() < 9:
                continue
            if same[right:].sum() >= 9:
                yield dict(note, t0=round((a + start) * HOP, 3),
                           t1=round((a + left) * HOP, 3), review="repeat")
                start = right
            elif right == len(values):
                note = dict(note, t1=round((a + left) * HOP, 3))
        if start:
            note = dict(note, t0=round((a + start) * HOP, 3), review="repeat")
        yield note


def confirms_pitch(samples, midi, sr):
    """Check a short candidate with YIN independently of the neural pitch tracker."""
    import librosa
    if len(samples) < 1024:
        return False
    hz = librosa.yin(samples, sr=sr, fmin=65, fmax=1100, frame_length=1024,
                     hop_length=sr // 100, center=False)
    return (np.abs(librosa.hz_to_midi(hz) - midi) < 0.5).mean() >= 0.75


def complete_notes(notes, fallback, pitch, confidence, fixed, *, verify_short=None):
    """Fill stable gaps only. Never split a model note to make room for a guess."""
    result = []
    occupied = np.zeros(len(pitch), dtype=bool)
    for note in notes:
        a, b = (round(note[k] / HOP) for k in ("t0", "t1"))
        occupied[a:b] = True
        support = np.abs(pitch[a:b] - note["midi"]) <= 0.75
        if fixed[a:b].any():
            note = dict(note, review="octave")
        elif not len(support) or support.mean() < 0.55:
            note = dict(note, review="weak")
        result.append(note)
    for note in fallback:
        a, b = (round(note[k] / HOP) for k in ("t0", "t1"))
        if b - a < 9 or occupied[max(0, a - 3):b + 3].any():
            continue
        stable = (np.abs(pitch[a:b] - note["midi"]) < 0.5) & (confidence[a:b] >= 0.8)
        if stable.mean() >= 0.8:
            if b - a < 15 and (verify_short is None or not verify_short(a, b, note["midi"])):
                continue
            result.append(dict(note, review="recovered"))
            occupied[a:b] = True
    return sorted(result, key=lambda n: n["t0"])


def phrases(voiced, notes):
    """Cut in rests. For continuous singing, prefer note boundaries near 4 seconds."""
    n = len(voiced)
    cuts = []
    for a, b in np.flatnonzero(np.diff(np.r_[False, ~voiced, False])).reshape(-1, 2):
        if b - a >= 14 and a > 0 and b < n:
            cuts.append(int((a + b) // 2))
    ends = np.array([round(note["t1"] / HOP) for note in notes])
    start = 0
    for end in [*cuts, n]:
        while end - start > 600:
            candidates = ends[(ends > start + 200) & (ends < min(end - 60, start + 600))]
            if not len(candidates):
                break
            cut = int(candidates[np.argmin(abs(candidates - start - 400))])
            yield start, cut
            start = cut
        yield start, end
        start = end


def source_path(regions):
    """Maximise total phrase scores minus the cost of switching sources.

    Each region has candidate scores and the first and end frames of singing.
    Backtracking lets strong evidence on either side resolve a close call.
    """
    costs, previous = {}, []
    last_end = None
    for scores, first, end in regions:
        # A long breath or a fully silent region resets continuity.
        penalty = 0.0
        if first is not None and last_end is not None:
            penalty = 0.08 * max(0, 1 - (first - last_end) / 60)
        last_end = end
        best = max(costs, key=costs.get) if costs else None
        parents, updated = {}, {}
        for name, score in scores.items():
            parent = best
            if name in costs and costs[name] >= costs[best] - penalty:
                parent = name
            parents[name] = parent
            updated[name] = score + costs.get(parent, 0) - (penalty if parent != name else 0)
        previous.append(parents)
        costs = updated
    path = []
    if costs:
        name = max(costs, key=costs.get)
        for parents in reversed(previous):
            path.append(name)
            name = parents[name]
    return path[::-1]


def select(tracks, chart=()):
    """Choose a stem per phrase using voiced time, note support, confidence and level.

    All candidates share a tuning. Keep the mixed vocal as a fallback when
    the split suppresses the singer. The backing stem needs a clear win.
    """
    base = tracks["mix"]
    n = len(base["contour"])
    data = {}
    for name, track in tracks.items():
        pitch = np.asarray(track["contour"], dtype=float) - base["tuning"] / 100
        supported = np.zeros(n, dtype=bool)
        for note in track["notes"]:
            a, b = (round(note[k] / HOP) for k in ("t0", "t1"))
            supported[a:b] = np.abs(pitch[a:b] - note["midi"]) <= 0.75
        voiced = np.isfinite(pitch)
        data[name] = (voiced, supported, track["_confidence"], track["_db"])
    contour, notes, spans = [], [], []
    voiced = data["mix"][0]
    target = np.full(n, np.nan)
    for note in chart:
        a, b = (round(note[k] / HOP) for k in ("t0", "t1"))
        target[max(a, 0):max(b, 0)] = note["midi"] + base["tuning"] / 100
    boundaries = list(phrases(voiced, base["notes"]))
    regions = []
    for a, b in boundaries:
        scores = {}
        activity = np.zeros(b - a, dtype=bool)
        ref = np.percentile(data["mix"][3][a:b], 90)
        for name, (active, supported, conf, db) in data.items():
            on = active[a:b]
            if not on.any():
                continue
            activity |= on
            level = np.percentile(db[a:b], 90)
            drop = ref - level
            scores[name] = (0.55 * supported[a:b].mean() + 0.45 * (conf[a:b] * on).mean()
                            - max(0, drop - 5) * 0.035
                            + {"lead": 0.08, "backing": -0.14, "centre": 0.07, "mix": 0}[name])
            if chart:
                pitch = np.array(tracks[name]["contour"][a:b], dtype=float)
                scores[name] += 0.75 * (np.abs(pitch - target[a:b]) <= 0.75).mean()
        if scores:
            indices = np.flatnonzero(activity)
            regions.append((scores, a + int(indices[0]), a + int(indices[-1]) + 1))
        else:
            quiet = "lead" if "lead" in tracks else "mix"
            regions.append(({quiet: 0}, None, None))
    for (a, b), name in zip(boundaries, source_path(regions)):
        left, right = round(a * HOP, 3), round(b * HOP, 3)
        if spans and spans[-1]["source"] == name:
            spans[-1]["t1"] = right
        else:
            spans.append({"source": name, "t0": left, "t1": right})
    for span in spans:
        name, left, right = span["source"], span["t0"], span["t1"]
        track = tracks[name]
        contour.extend(track["contour"][round(left / HOP):round(right / HOP)])
        for note in track["notes"]:
            if note["t1"] <= left or note["t0"] >= right:
                continue
            t0, t1 = max(left, note["t0"]), min(right, note["t1"])
            if t1 - t0 < 0.05:
                continue
            note = dict(note, t0=t0, t1=t1)
            if name == "backing":
                note.setdefault("review", "backing")
            a, b = round(t0 / HOP), round(t1 / HOP)
            for other in ("lead", "mix", "centre"):
                if other not in tracks or other == name:
                    continue
                pitch = np.array(tracks[other]["contour"][a:b], dtype=float)
                if len(pitch) and (np.abs(pitch - base["tuning"] / 100 - note["midi"]) >= 1.5).mean() > 0.6:
                    note.setdefault("review", "conflict")
                    break
            notes.append(note)
    return contour, notes, spans


def centre_vocal(src, dst):
    """Attenuate stereo differences, in overlapping blocks to bound memory."""
    import librosa
    import soundfile as sf

    with sf.SoundFile(src) as inp:
        if inp.channels != 2:
            return False
        with sf.SoundFile(dst, "w", inp.samplerate, 1, subtype="FLOAT") as out:
            side_power = total_power = 0.0
            block = 512 * 1024
            for start in range(0, len(inp), block):
                offset = min(start, 2048)
                inp.seek(start - offset)
                stereo = inp.read(block + offset + 2048, dtype="float32")
                mid = stereo.mean(axis=1)
                side = (stereo[:, 0] - stereo[:, 1]) * 0.5
                side_power += float(side @ side)
                total_power += float(mid @ mid)
                m, s = librosa.stft(mid), librosa.stft(side)
                power = np.abs(m)**2
                # Suppress off-centre harmonics even when the mid signal is louder
                # than the side. The unfiltered mix remains a separate candidate.
                gain = power / (power + 20 * np.abs(s)**2 + 1e-8)
                y = librosa.istft(m * gain, length=len(mid))
                out.write(y[offset:offset + block])
    return side_power > 0.001 * total_power


def render_split(paths, spans, band, d, replacements=()):
    """Crossfade the chosen guide at switches. Return the residual to backing."""
    from contextlib import ExitStack
    import soundfile as sf

    with ExitStack() as stack:
        inputs = {k: stack.enter_context(sf.SoundFile(v)) for k, v in paths.items()}
        music = stack.enter_context(sf.SoundFile(band))
        sr = music.samplerate
        channels = inputs["mix"].channels
        out = {k: stack.enter_context(sf.SoundFile(d / (k + ".wav"), "w", sr,
                                                  max(music.channels, channels) if k == "music" else channels,
                                                  subtype="FLOAT"))
               for k in ("lead", "backing", "music")}
        length = min(map(len, [music, *inputs.values()]))
        # Interpolate only around switches (30 ms). The guide is mono in playback.
        times, sources = [], []
        for span in spans:
            times.extend([span["t0"] + 0.015, span["t1"] - 0.015])
            sources.extend([span["source"]] * 2)
        patches = iter(replacements)
        patch = next(patches, None)
        for a in range(0, length, sr * 10):
            n = min(sr * 10, length - a)
            t = (np.arange(n) + a) / sr
            lead = np.zeros(n, dtype=np.float32)
            for name, audio in inputs.items():
                x = audio.read(n, dtype="float32", always_2d=True)
                if name == "mix":
                    mix = x
                gain = np.interp(t, times, [s == name for s in sources])
                lead += gain * x.mean(axis=1)
            # Recovered attacks can straddle a ten-second I/O boundary.
            while patch is not None and patch[0] < a + n:
                start, y, fade = patch
                left, right = max(start, a), min(start + len(y), a + n)
                dst = lead[left-a:right-a]
                src = slice(left-start, right-start)
                dst += fade[src] * (y[src] - dst)
                if start + len(y) > a + n:
                    break
                patch = next(patches, None)
            backing = mix - lead[:, None]
            out["lead"].write(np.repeat(lead[:, None], channels, axis=1))
            out["backing"].write(backing)
            out["music"].write(music.read(n, dtype="float32", always_2d=True) + backing)
    return d / "lead.wav", d / "music.wav", (band, d / "backing.wav")
