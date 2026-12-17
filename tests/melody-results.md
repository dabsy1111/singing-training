# Melody detection comparison

[17 December 2026 results and reproducible benchmark](#17-december-2026--centred-duet-experiment)

14 December 2026 · Linux CPU container · SwiftF0 and GAME checked

## Controlled test

Run [the offline benchmark](../tools/benchmark_melody.py) with `--separators vocals roformer demucs`. Each row contains 12 labelled notes. A hit means the predicted note at its midpoint has the expected MIDI pitch. The vocals-only case starts with the generated voices. The separator cases add a synthesised chord pattern to those voices before separation.

| Passage | Vocals only, standard → high | RoFormer, standard → high | Demucs, standard → high |
| --- | ---: | ---: | ---: |
| Solo | 12 → 12 | 12 → 12 | 12 → 12 |
| Quiet passage, −34 dB | 0 → 11 | 0 → 12 | 0 → 12 |
| Vibrato | 12 → 12 | 12 → 12 | 12 → 12 |
| Harmony at half amplitude | 10 → 12 | 10 → 12 | 10 → 12 |
| Harmony at equal amplitude | 4 → 12 | 4 → 12 | 3 → 12 |
| Harmony at 1.5 times amplitude | 0 → 12 | 0 → 10 | 0 → 12 |
| **Total out of 72** | **38 → 71** | **38 → 70** | **37 → 72** |

### Whole notes

A complete match requires the exact MIDI pitch, a start within 50 ms and an end within 100 ms. Each reference can match once. Precision measures the proportion of detected notes that match, recall measures the proportion of expected notes found, and F1 is their harmonic mean. Duplicates and timing errors count against precision.

| Input and mode | Pitch + start | Complete | Unmatched detections | Precision | Recall | F1 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| RoFormer standard | 38 | 38 | 5 | 88.4% | 52.8% | 66.1% |
| RoFormer high, prior version | 65 | 63 | 10 | 86.3% | 87.5% | 86.9% |
| RoFormer high, updated | 69 | 66 | 8 | 89.2% | 91.7% | 90.4% |
| Vocals only standard | 38 | 36 | 8 | 81.8% | 50.0% | 62.1% |
| Vocals only high | 70 | 66 | 8 | 89.2% | 91.7% | 90.4% |
| Demucs standard | 37 | 34 | 9 | 79.1% | 47.2% | 59.1% |
| Demucs high | 69 | 61 | 15 | 80.3% | 84.7% | 82.4% |

Neither mode started extra notes in the final three-second rest. RoFormer improved from 65 to 70 correct midpoint pitches after strengthening the centre filter and favouring track continuity. In the harmony section, lead SI-SDR (scale-invariant signal-to-distortion ratio, higher is better) measured 2.4 dB in the combined voices, 4.1 dB in the prior guide and 6.3 dB in the updated guide. Demucs measured 2.2 dB in the combined voices and 7.3 dB in the updated guide. Demucs results varied between runs. The benchmark also checks that the guide and residual sum back to the vocal mix before encoding.

The synthetic harmony is spread across stereo channels and the lead is centred. Those conditions favour the centre filter. These figures measure a particular test case. They do not predict accuracy for a library of commercial recordings.

### Higher lead and lower harmony

Run `python -m tools.benchmark_melody --upper-lead` for the second melody, with repeated notes, reversed singer roles and a lower harmony a fifth below the lead. These are vocal mixes without instrumental backing. Each phrase repeats the same 12 pitches.

| Passage | Midpoint, standard → high | Complete, high |
| --- | ---: | ---: |
| Solo | 10 → 10 | 10 |
| Equal harmony | 7 → 12 | 8 |
| Louder harmony | 1 → 10 | 9 |
| Both singers centred | 1 → 3 | 2 |
| Lead off centre | 6 → 8 | 8 |
| **Total out of 60** | **25 → 43** | **37** |

Whole-note F1 rose from 44.9% to 61.2% (22 to 37 complete matches). The guide's lead SI-SDR fell from 0.4 dB in the vocal mix to −0.7 dB across the four harmony passages. Pitch selection improved overall while isolation was worse on this set. Track continuity cannot identify a particular singer when two voices share the same track.

## Song excerpts from the first comparison

Each excerpt starts 31% into the recording, rounded to the nearest second, and runs for 22 seconds. Both modes used the same RoFormer vocal stem. The comparison counts notes before chart replacement or chart-guided selection. Counts alone cannot distinguish missed notes from spurious detections.

| Song | Excerpt | Notes, standard → high | Flagged in high | Chart agreement, standard → high |
| --- | --- | ---: | ---: | --- |
| [Better Half Of Me](https://www.youtube.com/watch?v=VVSQEvZBzss) | 0:58–1:20 | 30 → 30 | 2 | No chart found |
| [It Hurts](https://www.youtube.com/watch?v=To1a9SBkayg) | 1:19–1:41 | 46 → 51 | 21 | 74.0% → 72.3% |
| [Chasing Cars](https://www.youtube.com/watch?v=GemKqzILV4w) | 1:09–1:31 | 16 → 16 | 0 | 94.8% → 94.8% |
| [Rooftops](https://www.youtube.com/watch?v=li8oTUdzd9c) | 1:23–1:45 | 28 → 28 | 3 | 96.2% → 96.2% and 98.4% → 98.4% |
| [If It Means A Lot To You](https://www.youtube.com/watch?v=bx7l7X7qy2g) | 1:15–1:37 | 32 → 38 | 9 | Neither chart passed alignment |
| [Kyoto Snow](https://www.youtube.com/watch?v=c-vZmWf4XEM) | 1:43–2:05 | 39 → 43 | 14 | No chart found |

The lookup checked AllKaraoke, Encore and MIR-ST500. Agreement is the share of charted time with a matching detected pitch, sampled every 10 ms and excluding 30 ms at each chart note edge. Chart timing was fitted to the standard pitch line once and held fixed for both modes, which can favour standard detection. Rooftops had two accepted charts. The excerpts have no independently labelled lead recordings, so they cannot establish whether isolation sounds better.

### Rerun with the updated detector

I repeated the three previously charted excerpts. The chart lookup and timing fit ran again, so compare the two modes within each row. The fitted Rooftops scores changed between runs even in standard mode.

| Song | Notes, standard → high | Flagged in high | Chart agreement, standard → high |
| --- | ---: | ---: | --- |
| It Hurts | 46 → 49 | 20 | Chart failed alignment, including a retry with clip-relative timestamps |
| Chasing Cars | 16 → 16 | 0 | 94.8% → 94.8% |
| Rooftops | 28 → 28 | 3 | 97.1% → 97.1% and 94.7% → 94.7% |

Keep high accuracy optional. The controlled tests show it can recover quiet and harmonised notes. Neither repeatable song comparison showed a gain in chart agreement. Check flagged notes by ear, particularly with loud harmonies, doubles or an off-centre lead.

## 17 December 2026 · centred duet experiment

**Keep recovery opt-in.** The original centred phrase reached 12/12 with and without an accurate chart, above the 11/12 and 8/12 targets. The previous detector got 3/12 in both conditions. On that phrase the experimental guide measured 3.21 dB lead SI-SDR against −0.25 dB for the combined voices, a gain of about 3.5 dB. This is a controlled measurement before encoding. There was no listening trial or new commercial-song evaluation. [Docker and Dockge trial and rollback instructions](../README.md#testing-and-rolling-back-the-duet-build).

### Reproduction and controls

**Timing check, 17 December.** At 44,100 Hz each slot has 4,410 silent samples, 22,050 sung samples and another 4,410 silent samples. The note ends at 0.60 s and the next slot starts at 0.70 s. The centred passage starts at 25.20 s, with its first note centred at 25.55 s. Labels measured from the generated waveform scored 12/12 midpoints in every upper passage and 60/60 complete notes on the original scorer. Rerunning unmodified `main` at `a62066b` reproduced 1/12 standard and 3/12 high on the centred passage. After deriving timing from sample counts, the decoded audio hash and all 25 upper-set results matched [the saved run](melody-data/upper.json), excluding timing and memory. The [regression test](test_accuracy.py) infers boundaries from digital silence independently of the scoring grid.

I ran all three original commands at `a62066b` before editing production code. The [baseline JSON](melody-data/baseline.json) contains the commands, versions, timings, complete-note metrics and per-passage SI-SDR. An external recorder timed the original calls and read the generated WAVs before cleanup. The shell's text log copy failed, but the three benchmarks printed through their final reconstruction checks and the independent recorder saved all ten mode results. Standard-mode analysis dictionaries on the original stems matched the saved baseline exactly with recovery enabled, including contours, note boundaries and loudness. The analysis hashes use Python's `json.dumps(analysis, sort_keys=True)` encoded as UTF-8.

The Linux CPU image was `ghcr.io/dabsy1111/singing-training@sha256:a393076e21b21c6b3a44cb5f2e5886915e123437d31916030050478f2bfd6b14`. The checkout was mounted over its older application code. WSL2 exposed 16 logical CPUs on a Ryzen 7 7800X3D. Runs used five processing threads, OpenBLAS limited to one, Python 3.13.18, Torch 2.15.0+cpu, ONNX Runtime 1.32.0, SwiftF0 0.3.0, GAME 1.0.3 small checked and UVR MDX Karaoke 2. The separator runs used Mel-Band RoFormer with audio-separator 0.49.1 and htdemucs with Demucs 4.1.0.

| Original input | 14 Dec midpoint / complete, high | 17 Dec midpoint / complete, high | Standard time | High time | Separation |
| --- | ---: | ---: | ---: | ---: | ---: |
| Vocals | 71 / 66 | 71 / 66 | 3.4 s | 32.2 s | — |
| Upper lead | 43 / 37 | 43 / 37 | 3.3 s | 24.1 s | — |
| RoFormer | 70 / 66 | 70 / 66 | 3.6 s | 29.6 s | 106.2 s |
| Demucs | 72 / 61 | 69 / 56 | 3.4 s | 27.7 s | 18.2 s |

Demucs varied between runs, including a fresh 69 / 58 high result. The paired separator comparisons below replayed the **original 17 December WAVs** and verified the hashes against the pre-change recording. Running separation again can produce a different baseline.

For a fresh run from the repository root in Bash, set `IMAGE` to the image above or a local build with the models. The app image alone does not include the tools or tests.

```sh
mkdir -p results
bench() {
  docker run --rm --network none --no-healthcheck -e PROCESS_THREADS=5 \
    -e OPENBLAS_NUM_THREADS=1 -e HF_HUB_OFFLINE=1 \
    -v "$PWD:/srv:ro" -v "$PWD/results:/out" --entrypoint python "$IMAGE" \
    -B -m tools.benchmark_melody "$@"
}
bench --charts --json /out/vocals.json
bench --upper-lead --charts --json /out/upper.json
bench --extended --charts --json /out/extended.json
bench --separators roformer demucs --charts --json /out/separators.json
```

For replay, place the matching stereo `vocals.wav` and `no_vocals.wav` files in `results/replay/<separator>/` and add `--replay /out/replay` to the last command. Keep input lengths, suite and singer order identical. WAVs are excluded from the repository. Compare `replay_sha256` with the baseline standard row's file `sha256`. The paired run's `pcm_sha256` hashes decoded samples, excluding headers.

### Paired measurements

Results below use code at `d92954b`. Standard follows the original benchmark and analyses the vocal mix once. Each high-accuracy mode uses identical shared stems, tuning and neural evidence for every chart scenario. Wall times include the same measured preparation cost plus each actual selection and render. Peak RSS is the larger Linux process high-water mark from those stages, including resident models and benchmark data. Timings exclude fixture creation, separation, chart construction, scoring and encoding. Some jobs shared the host, so use within-run ratios. These are single runs.

| Input | Mode | Midpoint | Complete | Precision | Recall | F1 | Seconds | Peak MiB |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Vocals | Standard | 38/72 | 36 | 81.8% | 50.0% | 62.1% | 4.67 | 988 |
| Vocals | High | 71/72 | 66 | 89.2% | 91.7% | 90.4% | 33.73 | 2794 |
| Vocals | Experimental | 71/72 | 66 | 89.2% | 91.7% | 90.4% | 33.95 | 2794 |
| RoFormer | Standard | 38/72 | 38 | 88.4% | 52.8% | 66.1% | 3.81 | 1334 |
| RoFormer | High | 70/72 | 66 | 89.2% | 91.7% | 90.4% | 31.56 | 3142 |
| RoFormer | Experimental | 70/72 | 66 | 89.2% | 91.7% | 90.4% | 31.77 | 3142 |
| Demucs | Standard | 37/72 | 31 | 72.1% | 43.1% | 53.9% | 3.11 | 1682 |
| Demucs | High | 69/72 | 56 | 77.8% | 77.8% | 77.8% | 27.80 | 3404 |
| Demucs | Experimental | 69/72 | 56 | 77.8% | 77.8% | 77.8% | 28.03 | 3404 |
| Upper | Standard | 25/60 | 22 | 57.9% | 36.7% | 44.9% | 3.23 | 953 |
| Upper | High | 43/60 | 37 | 60.7% | 61.7% | 61.2% | 27.49 | 2731 |
| Upper | Experimental | 52/60 | 47 | 74.6% | 78.3% | 76.4% | 27.73 | 2731 |
| Upper | High + chart | 44/60 | 38 | 62.3% | 63.3% | 62.8% | 27.49 | 2731 |
| Upper | Experimental + chart | 52/60 | 47 | 75.8% | 78.3% | 77.0% | 27.77 | 2731 |
| Extended | Standard | 90/168 | 85 | 73.3% | 50.6% | 59.9% | 7.50 | 1178 |
| Extended | High | 124/168 | 102 | 63.7% | 60.7% | 62.2% | 60.90 | 3147 |
| Extended | Experimental | 156/168 | 136 | 81.4% | 81.0% | 81.2% | 61.91 | 3147 |
| Extended | High + chart | 127/168 | 106 | 64.6% | 63.1% | 63.9% | 60.83 | 3147 |
| Extended | Experimental + chart | 162/168 | 143 | 83.6% | 85.1% | 84.4% | 61.97 | 3147 |

Across the 60 paired comparisons the experimental time was 1.006–1.020 times existing high accuracy, within the 1.5 target. The shared model stage dominated measured peak memory. Equal reported peaks do not imply the added FFT and mask require zero memory.

Each row below has 12 lead notes. “+ chart” means an accurate chart. SI-SDR compares the mono playback guide with the clean lead. Higher values mean less distortion relative to that reference.

| Passage | Standard | High | Experimental | Experimental + chart | Mix dB | High dB | Experimental dB | Experimental + chart dB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Both centred | 1 | 3 | 12 | 12 | -0.25 | -0.25 | 3.21 | 3.21 |
| Centred louder | 0 | 0 | 11 | 11 | -2.93 | -2.93 | -0.47 | -0.47 |
| Crossings | 4 | 5 | 8 | 11 | -0.07 | -0.08 | 1.01 | 4.38 |
| Held out high | 4 | 5 | 10 | 12 | -0.12 | -0.12 | 2.10 | 4.00 |
| Lower lead centred | 3 | 3 | 10 | 10 | -0.04 | -0.04 | 2.80 | 2.80 |
| Held out low | 5 | 4 | 10 | 11 | -0.003 | -0.006 | 3.69 | 5.95 |

On the original six vocals-only passages, unguided high and experimental both got 12, 11, 12, 12, 12 and 12. The upper set's off-centre lead stayed at 8/12. With an accurate chart, the conservative stem gate missed one midpoint the existing chart selector found in the quiet row (11 vs 12) and one in the upper set's louder stereo harmony (10 vs 11). On the separator replays with accurate charts, experimental scored 70 vs 72 for RoFormer and 69 vs 70 for Demucs. Those losses and the limited fixtures argue for keeping the original high-accuracy detector as the default.

On the original upper set, all experimental scenarios got 52/60, including 12/12 centred. The deliberately wrong local harmony passed global alignment. On the original six passages that chart reduced existing high from 71 to 64, while experimental stayed at 71. A chart with invented notes during the rest could still be selected for display. No scored detector started a note in the final rest.

On the extended set the experimental midpoint totals were 156/168 with no chart, either 200 ms or 500 ms shift in either direction, 50% wrong pitches or the harmony chart. They were 159 for 25% wrong or partial charts, 161 for local harmony and 162 for accurate or silence-augmented charts. An earlier version fell from 10 to 3 on the held-out low phrase when a chart switched singers locally. Checking repeated conflicts with unguided recovery restored 10/12 there. The separate “Lower lead centred” phrase still missed the 11/12 chart target. The louder centred guide improved by about 2.5 dB but remained below 0 dB.

Full measurements are in [vocals](melody-data/vocals.json), [upper lead](melody-data/upper.json), [extended](melody-data/extended.json) and [separator replay](melody-data/separators.json). Each contains per-passage midpoint counts, whole-note scores, SI-SDR, chart verdicts where applicable, timing and RSS.

### What the chart test measures

The benchmark supplies song-time candidates without contacting a chart service. It computes `notesources.metrics` and the normal synced-chart verdict against each detector's own unguided pitch line. It holds offsets fixed to test residual timing error after alignment. It does not measure the network lookup or the time fitter. A candidate must pass the existing use/merge rule to influence detection. An explicit weak chart can still be displayed. Standard has no chart-guided detection pass and is measured once.

Every passage contains 12 independent labels based on the VocalSet clips used to construct the clean singer reference. Only `notes_detected` (or the original detections if no chart was applied) enter the scores. Complete matches require the correct pitch, start within 50 ms and end within 100 ms. Unmatched duplicates reduce precision. The three-second final rest tests false starts, including a chart with two seconds of invented singing. The ±200 ms and ±500 ms shifts, every fourth or second pitch raised three semitones, six-note alternating omissions and harmony substitutions are deterministic. A local substitution corrupts just one passage.

### What changes in production

The experiment measures candidate fundamentals and six partials on 100 ms windows every 10 ms. It compares their amplitudes with recent solo attacks, discounts shared harmonics and considers temporal continuity and track agreement. Recovery needs two stable pitches on an isolated, mostly centred attack lasting 140 ms to two seconds. Weak matches fall back to the existing detected notes. A chart may help rank supported voices. It cannot supply new boundaries or frequencies. The detector also checks local agreement before awarding a stem bonus. Each recovered note carries a review flag.

Playback filtering requires the backing split. A soft harmonic mask attenuates the competing singer during recovered attacks, with overlap-add synthesis and 20 ms edge fades. The residual is computed from the original channels after rendering. The paired benchmark checked 44.1 kHz, duration, channel count and reconstruction within 1e-6 per sample on both channels before encoding. Compressed playback is lossy.

These fixtures share two singers and a vowel. Solo previews can reuse the exact clips in later mixtures. The two held-out sequences have no prior solo rendition of their melody, but individual samples can recur. They are additional controlled tests, not independent singers. Crossings occur between attacks. Sustained legato crossings, unison, dense choirs, weak fundamentals and new singers without solo anchors remain difficult. Very quiet sections below the normal relative gate stay with the adaptive detector because residual accompaniment produced a spurious two-voice estimate during development. A higher SI-SDR on a synthetic phrase cannot establish whether a guide sounds natural.
