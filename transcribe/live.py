"""Live (semi-streaming) transcription for Call/Online mode.

Every ~``chunk_seconds`` during an active Call/Online recording, the live
worker drains new audio from the capture buffers and calls
``transcribe_live_chunk`` to turn it into finalized me/them ``Segment``s.
This is *not* true streaming inference — each window is transcribed
independently and concatenated. The trick is keeping the engine hot
(``transcribe.engine_pool``) so the per-chunk overhead is just the
inference, not the model load.

Constraints:
  - Call/Online capture only. Room mode's per-chunk pyannote label drift makes live
    diarization unreliable; the regular post-stop pipeline covers it.
  - Both local (WhisperX) and Groq engines are supported.
  - The worker thread is the sole producer of ``partial`` events; the
    pipeline is single-threaded per chunk.
"""
from __future__ import annotations

import logging
from dataclasses import replace
from typing import Callable, Optional

import numpy as np

from audio.preprocess import preprocess
from config import CAPTURE_SAMPLE_RATE
from transcribe.engine_pool import engine_operation, get_engine
from transcribe.glossary import combine_prompt
from transcribe.params import TranscribeParams
from transcribe.types import Segment

log = logging.getLogger(__name__)


def transcribe_live_chunk(
    me_samples: np.ndarray,
    them_samples: np.ndarray,
    me_offset: float,
    them_offset: float,
    engine_key: str,
    params: TranscribeParams,
    engine_model: Optional[str] = None,
    engine: Optional[object] = None,
    context_prompt: str = "",
    stage: Optional[Callable[[str], None]] = None,
    me_sample_rate: int = CAPTURE_SAMPLE_RATE,
    them_sample_rate: int = CAPTURE_SAMPLE_RATE,
) -> list[Segment]:
    """Transcribe one ~60 s window and return segments on the global timeline.

    ``me_samples`` / ``them_samples`` are int16 mono at the channel's own
    capture rate — exactly what ``audio.io.collect_chunk_samples`` yields.
    The two devices run independent clocks (WASAPI loopback follows the
    system mix format, often 44.1 kHz), so each channel carries its own
    ``*_sample_rate`` and its own ``*_offset``: the wall-clock start of its
    window in seconds relative to the session t0. All returned segment
    timestamps for a channel carry that channel's offset.

    The function accepts an optional pre-warmed ``engine`` so the worker
    thread can reuse one instance across chunks. When ``engine`` is ``None``
    we fall back to ``engine_pool.get_engine`` so even an ad-hoc caller gets
    the cached instance.

    No diarization — the live draft identifies speakers by device. Returned
    segments are tagged ``"me"`` / ``"them"`` directly.
    """
    resolved_engine = engine if engine is not None else get_engine(engine_key, engine_model)
    prompt = combine_prompt(params.initial_prompt, context_prompt)
    chunk_params = replace(params, initial_prompt=prompt)

    with engine_operation(resolved_engine):
        me_segments = _transcribe_one_channel(
            resolved_engine, engine_key, me_samples, chunk_params,
            src_sr=me_sample_rate, stage=stage,
        )
        them_segments = _transcribe_one_channel(
            resolved_engine, engine_key, them_samples, chunk_params,
            src_sr=them_sample_rate, stage=stage,
        )

    for seg in me_segments:
        seg.start += me_offset
        seg.end += me_offset
        seg.speaker = "me"
    for seg in them_segments:
        seg.start += them_offset
        seg.end += them_offset
        seg.speaker = "them"

    merged = me_segments + them_segments
    merged.sort(key=lambda s: s.start)
    return merged


def _transcribe_one_channel(
    engine: object,
    engine_key: str,
    samples: np.ndarray,
    params: TranscribeParams,
    src_sr: int = CAPTURE_SAMPLE_RATE,
    stage: Optional[Callable[[str], None]] = None,
) -> list[Segment]:
    """Run the engine on one channel's int16 buffer and return Segments.

    Empty or near-silent windows return an empty list — WhisperX/Groq would
    hallucinate on digital silence and Groq would charge for it. The silence
    gate uses a small RMS threshold (≈ -54 dBFS for int16) so a stray DC
    offset of ±1 doesn't trigger a full inference pass on an otherwise silent
    minute.

    ``stage`` is forwarded to the engine so the first (cold) chunk can
    report ``loading_model`` while a local model loads.
    """
    arr = np.asarray(samples, dtype=np.int16).reshape(-1)
    if arr.size == 0:
        return []
    # int16 range is ±32768. An RMS of ~64 corresponds to roughly -54 dBFS,
    # well below any real speech but well above DC/quantization noise.
    rms = float(np.sqrt(np.mean(arr.astype(np.float32) ** 2)))
    if rms < 64.0:
        return []

    # preprocess returns 16 kHz mono float32 — exactly what both engines
    # expect on their array entry points. The channel's real capture rate
    # drives the resampler: WASAPI loopback commonly runs at the 44.1 kHz
    # mix format, and treating it as 48 kHz would compress the track to
    # 44100/48000 of its true duration.
    buffer = preprocess(arr, src_sr=src_sr, normalize=True)

    if engine_key == "local":
        # WhisperXEngine.transcribe_array accepts float32 mono.
        return engine.transcribe_array(buffer.samples, params, stage=stage)
    if engine_key == "groq":
        # GroqEngine.transcribe_array accepts float32 mono + its sample rate.
        return engine.transcribe_array(
            buffer.samples, buffer.sample_rate, params, stage=stage,
        )
    raise ValueError(f"Неизвестный движок: {engine_key!r}")
