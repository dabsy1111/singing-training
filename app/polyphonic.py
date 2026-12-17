"""Conservative two-voice recovery for high accuracy.

Use isolated, stable attacks only. A chart may rank the measured fundamentals,
never supply their frequencies, boundaries or voicing. Frame indices are 10 ms.
"""
from dataclasses import dataclass

import numpy as np

from .accuracy import HOP


@dataclass
class Voice:
    pitch: int
    line: np.ndarray
    timbre: np.ndarray


@dataclass
class Attack:
    start: int
    end: int
    voices: list[Voice]


def fundamentals(x, sr, tuning):
    """Track spectral peaks with independent harmonic support over one attack."""
    from scipy.fft import rfft
    from scipy.signal import find_peaks
    from scipy.ndimage import median_filter

    hop = round(sr * HOP)
    if len(x) < 14 * hop:
        return []
    size = 10 * hop
    fft = 2 ** (2 * size - 1).bit_length()
    frames = np.lib.stride_tricks.sliding_window_view(np.pad(x, size // 2), size)[::hop][:-1]
    mag = np.abs(rfft(frames * np.hanning(size).astype("f"), n=fft))
    spectrum = np.median(mag, axis=0)
    spectrum /= max(float(spectrum.max()), 1e-7)
    hz = sr / fft
    peaks = find_peaks(spectrum, height=.06, distance=32 / hz)[0]
    voices = []
    for peak in peaks:
        f = peak * hz
        if not 70 <= f <= 1080:
            continue
        # Discard overtones of a lower supported fundamental. Requiring a
        # real first partial prevents a common divisor of two voices winning.
        ratio = [f / v for v, _ in voices]
        if any(abs(r - round(r)) < .065 for r in ratio):
            continue
        partials = np.arange(1, 7)
        radius = max(2, round(12 / hz))
        shape = np.array([spectrum[peak*h-radius*h:peak*h+radius*h+1].max() for h in partials])
        if shape[1] < .06 or max(shape[2:]) < .035:
            continue
        # Interpolate the fundamental independently on each frame. Preserve
        # vibrato rather than returning the chart pitch or a constant MIDI.
        width = max(radius, round(.035 * peak))
        bins = mag[:, peak-width:peak+width+1].argmax(axis=1) + peak - width
        left, centre, right = mag[np.arange(len(mag))[:, None], bins[:, None] + [-1, 0, 1]].T
        if np.mean(centre > mag.max(axis=1) * .04) < .78:
            continue
        shift = .5 * (right - left) / np.maximum(2 * centre - left - right, 1e-8)
        freq = hz * (bins + shift.clip(-.5, .5))
        line = median_filter(69 + 12 * np.log2(freq / 440), 3)
        pitch = round(float(np.median(line)) - tuning)
        if np.mean(abs(line - tuning - pitch) < .75) < .8:
            continue
        voices.append((f, Voice(pitch, line, shape / np.linalg.norm(shape))))
    return [v for _, v in voices]


def attacks(path, tuning, length):
    """Bound FFT workspace to two seconds and skip spatially distinct voices."""
    import soundfile as sf
    from scipy.ndimage import binary_closing, maximum_filter1d

    with sf.SoundFile(path) as audio:
        sr = audio.samplerate
        hop = round(sr * HOP)
        if sr < 16000 or len(audio) < 14 * hop:
            return
        levels = []
        for block in audio.blocks(blocksize=hop * 1000, dtype="float32", always_2d=True):
            mid = block.mean(axis=1)
            frames = mid[:len(mid)//hop*hop].reshape(-1, hop)
            levels.extend(np.sqrt((frames ** 2).mean(axis=1)))
        level = np.asarray(levels[:length])
        if not len(level):
            return
        reference = np.percentile(level, 95)
        floor = max(1e-6, reference * .008)
        active = level > np.maximum(floor, maximum_filter1d(level, 31) * .04)
        active = binary_closing(active, np.ones(4), border_value=0) | active
        for a, b in np.flatnonzero(np.diff(np.r_[False, active, False])).reshape(-1, 2):
            a, b = int(a), int(b)
            if not 14 <= b - a <= 200:
                continue
            # Below the normal voice gate, separator bleed can resemble a
            # second singer. Leave these passages to the adaptive detector.
            if np.median(level[a:b]) < reference * 10 ** (-30 / 20):
                continue
            audio.seek(a * hop)
            x = audio.read((b - a) * hop, dtype="float32", always_2d=True)
            mid = x.mean(axis=1)
            if x.shape[1] > 1 and np.mean((x[:, 0] - mid)**2) > .003 * np.mean(mid**2):
                continue
            voices = fundamentals(mid, sr, tuning)
            if 1 <= len(voices) <= 2:
                yield Attack(a, b, voices)


def check_identity(chart, detected):
    """Ignore a locally consistent rival line across several anchored attacks."""
    anchored = {round(n["t0"] / HOP): n["midi"] for n in detected if n.get("review") == "polyphonic"}
    votes = []
    for n in chart:
        start = round(n["t0"] / HOP)
        nearby = [i for i in range(start - 7, start + 8) if i in anchored]
        pitch = anchored[min(nearby, key=lambda i: abs(i - start))] if nearby else None
        votes.append(0 if pitch is None else (1 if pitch == n["midi"] else -1))
    keep = []
    for i, n in enumerate(chart):
        local = [votes[j] for j in range(max(0, i - 4), min(len(chart), i + 5))
                 if abs(n["t0"] - chart[j]["t0"]) <= 3]
        if local.count(-1) < 2 or sum(local) >= 0:
            keep.append(n)
    return keep


def supported_chart(tracks, chart, selected):
    """Filter the existing stem-selection bonus before polyphonic recovery.

    Require an independently tracked match. A run of rival pitches can
    dominate several stems, so also check the unguided singer nearby.
    """
    tuning = tracks["mix"]["tuning"] / 100
    lines = [np.asarray(t["contour"], dtype=float) - tuning for t in tracks.values()]
    baseline = np.asarray(selected, dtype=float) - tuning
    supported = []
    agreement = []
    for note in chart:
        a, b = (round(note[k] / HOP) for k in ("t0", "t1"))
        if a < 0 or b > len(lines[0]) or b - a < 9:
            supported.append((False, False))
            agreement.append(False)
            continue
        error = np.abs(np.stack([line[a:b] for line in lines]) - note["midi"])
        votes = ((error <= .75).mean(axis=1) >= .78).sum()
        conflicts = ((error >= 1.5).mean(axis=1) > .6).sum()
        octave = (np.abs(error - 12) < .75).mean(axis=1).max() > .6
        supported.append((votes > 0 and not octave, votes > conflicts))
        agreement.append((abs(baseline[a:b] - note["midi"]) < .75).mean() >= .7)
    result = []
    for i, (note, (match, majority)) in enumerate(zip(chart, supported)):
        local = [agreement[j] for j in range(max(0, i-2), min(len(chart), i+3))
                 if abs(chart[j]["t0"] - note["t0"]) < 3]
        if match and np.mean(local) >= (.6 if majority else .8):
            result.append(note)
    return result


def _guidance(groups, chart):
    """Require matching acoustic boundaries and locally consistent chart pitches."""
    if not chart:
        yield from (None for _ in groups)
        return
    targets = {round(n["t0"] / HOP): n for n in chart}
    matches = []
    for group in groups:
        a, b = group.start, group.end
        keys = [i for i in range(a - 7, a + 8) if i in targets]
        note = targets[min(keys, key=lambda i: abs(i-a))] if keys else None
        if (note and abs(note["t1"] / HOP - b) <= 10
                and any(note["midi"] == v.pitch for v in group.voices)):
            matches.append(note["midi"])
        else:
            matches.append(None)
    # A sparse chart can still help within a well-aligned phrase.
    for i, group in enumerate(groups):
        local = [matches[j] for j in range(max(0, i-2), min(len(groups), i+3))
                 if abs(groups[j].start - group.start) < 250]
        yield matches[i] if sum(m is not None for m in local) >= .7 * len(local) else None


def choose(groups, tracks, chart=()):
    """Score voice identity against recent solos; abstain on weak margins."""
    tuning = tracks["mix"]["tuning"] / 100
    lines = [np.asarray(t["contour"], dtype=float) - tuning for t in tracks.values()]
    anchors = []
    previous = None
    for group, target in zip(groups, _guidance(groups, chart)):
        a, b = group.start, group.end
        voices = group.voices
        votes = [np.mean([np.mean(abs(line[a:b] - v.pitch) < .7) for line in lines])
                 for v in voices]
        if len(voices) == 1:
            if votes[0] > .45:
                if anchors and a - anchors[-1][0] > 300:
                    anchors.clear()
                anchors = anchors[-11:] + [(b, voices[0])]
                previous = b, voices[0]
            continue
        recent = [v for end, v in anchors if a - end < 4500]
        scores = []
        for i, (v, vote) in enumerate(zip(voices, votes)):
            # Shared harmonics have energy from both singers. Discount them
            # when matching the partial amplitudes of solo vowels.
            ratio = 2 ** ((v.pitch - voices[1-i].pitch) / 12)
            partials = np.arange(1, 7) * ratio
            weights = np.where(abs(partials - np.rint(partials)) < .075, .75, 1)
            colour = v.timbre * weights
            colour /= np.linalg.norm(colour)
            identity = max((float(colour @ (ref.timbre * weights) / np.linalg.norm(ref.timbre * weights))
                            - .06 * abs(v.pitch - ref.pitch) for ref in recent), default=0)
            continuity = 0
            if previous and a - previous[0] < 60:
                last = previous[1]
                continuity = .08 * (float(v.timbre @ last.timbre) - min(1, abs(v.pitch-last.pitch)/8))
            scores.append(identity + .055 * vote + continuity)
        # Protect a strong solo match even when the chart follows the rival.
        # Otherwise aligned charts can resolve ambiguity, with extra weight
        # for independent contour agreement.
        if max(scores) < .92 or abs(scores[0] - scores[1]) < .08:
            for i, v in enumerate(voices):
                if target == v.pitch:
                    scores[i] += .12 + .04 * votes[i]
        best = int(scores[1] > scores[0])
        if scores[best] - scores[1-best] < .045:
            continue
        if scores[best] < .78 and target != voices[best].pitch:
            continue
        previous = b, voices[best]
        yield a, b, voices[best], voices[1-best]


def recover(groups, tracks, contour, notes, chart=()):
    """Replace only self-contained attacks. Leave long model notes intact."""
    contour = list(contour)
    result, patches = [], []
    i = 0
    for a, b, voice, other in choose(groups, tracks, chart):
        start, end = round(a * HOP, 3), round(b * HOP, 3)
        while i < len(notes) and notes[i]["t1"] <= start:
            result.append(notes[i])
            i += 1
        j = i
        while j < len(notes) and notes[j]["t0"] < end:
            j += 1
        if any(n["t0"] < start - .08 or n["t1"] > end + .08 for n in notes[i:j]):
            continue
        i = j
        result.append(dict(t0=start, t1=end, midi=voice.pitch, review="polyphonic"))
        contour[a:b] = voice.line.round(2).tolist()
        patches.append((a, voice.line, other.line))
    return contour, result + notes[i:], patches


def masked_audio(path, patches):
    """Yield one overlap-add reconstruction at a time, with short edge fades."""
    import librosa
    import soundfile as sf

    with sf.SoundFile(path) as audio:
        sr = audio.samplerate
        hop = round(sr * HOP)
        fft = 4096
        freq = np.fft.rfftfreq(fft, 1 / sr).astype("f")[:, None]
        for a, lead, other in patches:
            audio.seek(a * hop)
            x = audio.read(len(lead)*hop, dtype="float32", always_2d=True).mean(axis=1)
            spec = librosa.stft(x, n_fft=fft, hop_length=hop)

            def comb(line):
                f0 = 440 * 2 ** ((np.r_[line, line[-1]].astype("f") - 69) / 12)
                distance = freq - f0 * np.maximum(1, np.rint(freq / f0))
                return np.exp(-.5 * (distance / (16 + .008 * freq)) ** 2)

            wanted, rival = comb(lead), comb(other)
            gain = .06 + .94 * wanted / (.10 + wanted + rival)
            y = librosa.istft(spec * gain, hop_length=hop, length=len(x))
            fade = np.ones(len(x), dtype="f")
            fade[:2*hop] = np.linspace(0, 1, 2*hop)
            fade[-2*hop:] = fade[:2*hop][::-1]
            yield a * hop, y, fade
