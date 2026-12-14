# Melody detection comparison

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
