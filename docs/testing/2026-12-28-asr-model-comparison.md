# New speech models on real meetings (2026-12-28)

Covers: TRN-003, TRN-008. A measurement only: no product code, model catalog
or runtime was changed.

## Setup and limits

- Intel i5-1335U, Iris Xe, Vulkan, no NVIDIA GPU. Official transcribe.cpp 0.6.0
  `windows-x86_64-cpu-vulkan` build through its Python binding, not through
  `MeThemLiveRuntime.exe`.
- 14 excerpts of 101–125 s (26 minutes, 2,871 reference words) from nine real
  Russian calls: nine "them", five "me", the densest speech of each track. The
  temporary copies and all recognized text were deleted afterwards.
- **The reference is the saved Whisper large-v3-turbo text (Groq), not a manual
  transcript.** The numbers are a distance to Whisper, not a true error rate.
- In two "me" excerpts the reference looks wrong (repetitions, or many English
  words that no other model but the new Nemotron leans towards). They were
  singled out before the new Nemotron and GigaAM Multilingual were run. The
  table shows both totals.
- Offline models got the product's silence spans and per-span normalization
  (GigaAM cap 20 s, Nemotron Unified 120 s). Live models were fed 0.5 s pieces.

## Accuracy, % of words that differ from Whisper

| Model and mode | Language | 12 excerpts | me | them | All 14 |
|---|---|---|---|---|---|
| Nemotron 3.5 Q4, R=13 (current live and final) | auto | 20.4 | 24.7 | 19.5 | 24.3 |
| Same | ru | 20.5 | 24.7 | 19.7 | 24.5 |
| Nemotron Unified Q8, offline | ru | **13.4** | 17.5 | 12.6 | 17.9 |
| Same | auto | 15.7 | 29.9 | 13.1 | 21.2 |
| Nemotron Unified Q4, offline | auto | 16.7 | 27.9 | 14.6 | 22.1 |
| Nemotron Unified Q4, live 1.12 s | ru | **14.7** | 22.5 | 13.3 | 18.8 |
| Same | auto | 19.3 | 27.9 | 17.7 | 23.2 |
| Nemotron Unified Q4, live 2.08 s | auto | 18.5 | 25.2 | 17.3 | 23.4 |
| GigaAM v4 Q8, offline | ru | **13.7** | 16.3 | 13.2 | 18.3 |
| GigaAM Multilingual v2 Q8, offline | auto | **14.0** | 15.3 | 13.8 | 18.4 |

- The 95 % bootstrap interval of the difference to the current model excludes
  zero for all four bold rows (between -8.5 and -3.8 points). The bold rows are
  too close to each other to rank.
- With `auto`, Nemotron Unified loses words (91–95 % of the reference count,
  97–98 % with `ru`). It needs an explicit language.
- Latin-script words found, out of 110 in the reference: Nemotron Unified
  31–41, Nemotron 3.5 8–9, GigaAM Multilingual 9, GigaAM v4 3. 44 of the 110
  come from one of the two doubtful excerpts.

## Speed

Offline RTF, one channel: GigaAM v4 0.053, GigaAM Multilingual 0.096, Nemotron
Unified Q4 0.044, Q8 0.055–0.063. Current Nemotron final pass: 0.30–0.35.

Live, one channel of dense speech, product core mask `0x5`:

| Model | RTF | Two channels, estimated |
|---|---|---|
| Nemotron 3.5 Q4, R=13 (before / after) | 0.188 / 0.212 | 0.4 |
| Nemotron Unified Q4, 1.12 s | 0.532 | 1.06, does not keep up |
| Nemotron Unified Q4, 2.08 s | 0.285 | 0.57 |

Peak committed memory: current 1.3 GB, GigaAM v4 1.0 GB, GigaAM Multilingual
1.6 GB, Nemotron Unified 1.3 GB live and 2.0–2.2 GB offline.

## Not measured

Live 2.08 s with `ru`; two real live channels at once; Nemotron Unified on
CPU only or on NVIDIA; Parakeet v3; languages other than Russian; meetings
checked by hand.
