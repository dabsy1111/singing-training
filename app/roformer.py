"""Split a song into vocals and music with a RoFormer model, via python-audio-separator
(MIT, github.com/nomadkaraoke/python-audio-separator).

Run as its own process so the model's memory (about 2 GB) is handed back when it's done:
    python -m app.roformer SRC.wav OUT_DIR MODEL_FILENAME
Writes OUT_DIR/vocals.wav and OUT_DIR/no_vocals.wav (44.1 kHz float, stereo).

The default model is Kimberley Jensen's Mel-Band RoFormer vocals model (MIT,
huggingface.co/KimberleyJSN/melbandroformer). On 11 Rock Band songs with their real vocal
stems and Harmonix note charts it found 83.5% of the charted notes vs 79.0% for htdemucs
(83.8% from the real vocal stem itself); see the project notes.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

MODEL_DIR = os.environ.get("SEPARATOR_MODEL_DIR", "/models/separator")


def separate(src: str, out_dir: str, model: str) -> None:
    import numpy as np
    import soundfile as sf
    import torch
    from audio_separator.separator import Separator

    torch.set_num_threads(int(os.environ.get("OMP_NUM_THREADS", "4")))
    out = Path(out_dir)
    tmp = out / "roformer"
    tmp.mkdir(parents=True, exist_ok=True)
    sep = Separator(model_file_dir=MODEL_DIR, output_dir=str(tmp), output_format="WAV", log_level=30)
    sep.load_model(model_filename=model)
    files = [Path(f) if os.path.isabs(f) else tmp / f for f in sep.separate(src)]
    vocals = next((f for f in files if "(vocals)" in f.name.lower()), None)
    if vocals is None:
        raise SystemExit(f"{model} gave no vocals stem: {[f.name for f in files]}")
    mix, sr = sf.read(src, dtype="float32", always_2d=True)
    voc, sr2 = sf.read(str(vocals), dtype="float32", always_2d=True)
    if sr2 != sr:
        raise SystemExit(f"stem is {sr2} Hz, source {sr} Hz")
    n = min(len(mix), len(voc))
    if voc.shape[1] == 1 and mix.shape[1] == 2:
        voc = np.repeat(voc, 2, axis=1)
    # music = mix minus the vocal, so vocals + music always add back up to the song
    sf.write(str(out / "vocals.wav"), voc[:n], sr, subtype="FLOAT")
    sf.write(str(out / "no_vocals.wav"), mix[:n] - voc[:n], sr, subtype="FLOAT")
    for f in files:
        f.unlink(missing_ok=True)
    tmp.rmdir()


if __name__ == "__main__":
    separate(*sys.argv[1:4])
