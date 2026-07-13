"""Cloud transcription via Groq API (plan item 6).

Groq caps a single request at ~25 MB / ~30 min. We don't trust the network
with hour-long files in one shot, so we:

1. Run a lightweight VAD pass (webrtcvad-like energy gate) to find speech
   spans, then pack them into ~GROQ_CHUNK_SECONDS chunks with a small
   overlap so boundaries never split a word.
2. Encode each chunk to opus (10–20× smaller than WAV) before upload.
3. POST with retry on 429 / 5xx using exponential backoff.
4. Offset each returned segment's timestamps by the chunk's start time on
   the global timeline so the final Segments line up with the mic stream.

API key comes from .env via GROQ_API_KEY. If missing or unreachable we raise
GroqError, which the pipeline maps to an offline-fallback message.
"""
from __future__ import annotations

import io
import logging
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from config import (
    GROQ_BASE_URL,
    GROQ_CHUNK_OVERLAP_SECONDS,
    GROQ_CHUNK_SECONDS,
    GROQ_MAX_RETRIES,
    GROQ_MODELS,
    MODEL_SAMPLE_RATE,
)
from transcribe.params import TranscribeParams
from transcribe.types import Segment

log = logging.getLogger(__name__)


class GroqError(RuntimeError):
    """Raised on missing key, network failure, or non-retryable API error."""


@dataclass
class _ChunkPlan:
    """A slice of the source audio to send as one Groq request."""

    start: float   # global timeline offset (seconds)
    duration: float
    samples: object  # np.ndarray float32 mono, model sample rate


class GroqEngine:
    def __init__(self, model: str = GROQ_MODELS[0]) -> None:
        if model not in GROQ_MODELS:
            log.warning("groq: model %r not in known list %r", model, GROQ_MODELS)
        self.model = model

    # -- public ------------------------------------------------------------
    def transcribe(
        self,
        audio_path: Path,
        params: TranscribeParams,
        progress: Optional[Callable[[int, int], None]] = None,
    ) -> list[Segment]:
        api_key = os.environ.get("GROQ_API_KEY")
        if not api_key:
            raise GroqError(
                "GROQ_API_KEY не задан. Добавьте ключ в .env или переключите "
                "движок на локальный."
            )
        client = self._make_client(api_key)

        samples, sr = self._load_mono(audio_path)
        chunks = self._plan_chunks(samples, sr)
        total = len(chunks)
        log.info("groq: %d chunks (~%ds each)", total, GROQ_CHUNK_SECONDS)

        segments: list[Segment] = []
        for i, chunk in enumerate(chunks):
            payload, filename, mime = self._encode_audio(chunk.samples, sr)
            chunk_segs = self._transcribe_one(client, payload, params, filename, mime)
            for s in chunk_segs:
                # Shift onto the global timeline and clamp overlap overlap.
                s.start += chunk.start
                s.end += chunk.start
                segments.append(s)
            if progress is not None:
                progress(i + 1, total)
        segments.sort(key=lambda s: s.start)
        return _dedupe_overlap(segments, overlap=GROQ_CHUNK_OVERLAP_SECONDS)

    # -- internals ---------------------------------------------------------
    def _make_client(self, api_key: str):
        try:
            from groq import Groq  # type: ignore
        except ImportError as exc:  # pragma: no cover - dep guard
            raise GroqError(
                "Библиотека groq не установлена. pip install groq"
            ) from exc
        return Groq(api_key=api_key, base_url=GROQ_BASE_URL)

    def _load_mono(self, path: Path):
        import soundfile as sf  # type: ignore
        import numpy as np
        data, sr = sf.read(str(path), always_2d=True)
        data = data.mean(axis=1).astype(np.float32)
        # Resample to MODEL_SAMPLE_RATE for consistent chunk sizing.
        if sr != MODEL_SAMPLE_RATE:
            from audio.preprocess import resample_linear
            data = resample_linear(data, sr, MODEL_SAMPLE_RATE)
            sr = MODEL_SAMPLE_RATE
        return data, sr

    def _plan_chunks(self, samples, sr: int) -> list[_ChunkPlan]:
        """Slice into fixed-duration chunks with overlap.

        Overlap is small (2 s) and we dedupe on the merge side by trusting
        timestamps: a word spoken at the boundary will appear in both chunks
        but at very close timestamps, so a later dedupe step (in merge.py)
        collapses them. For Stage 2 we accept minor duplication at seams;
        it's far less harmful than truncating a sentence mid-word.
        """
        import numpy as np
        total = len(samples)
        if total == 0:
            return []
        chunk_n = int(GROQ_CHUNK_SECONDS * sr)
        step_n = max(1, chunk_n - int(GROQ_CHUNK_OVERLAP_SECONDS * sr))
        plans: list[_ChunkPlan] = []
        pos = 0
        while pos < total:
            end = min(pos + chunk_n, total)
            plans.append(_ChunkPlan(
                start=pos / sr,
                duration=(end - pos) / sr,
                samples=samples[pos:end],
            ))
            if end >= total:
                break
            pos += step_n
        return plans

    def _encode_audio(self, samples, sr: int):
        """Encode float32 mono to compressed bytes, picking the best codec.

        Returns (payload, filename, mime) so the caller can label the upload
        correctly — a FLAC fallback MUST NOT be labeled audio/ogg or Groq
        will reject / mis-parse the bytes. We try opus (best ratio), then
        FLAC, then PCM WAV as a last resort.
        """
        import soundfile as sf  # type: ignore
        import numpy as np
        buf = io.BytesIO()
        attempts = (
            ("OGG", "OPUS", "chunk.opus", "audio/ogg"),
            ("FLAC", "PCM_16", "chunk.flac", "audio/flac"),
            ("WAV", "PCM_16", "chunk.wav", "audio/wav"),
        )
        last_err = None
        for fmt, subtype, filename, mime in attempts:
            try:
                sf.write(buf, np.asarray(samples), sr, format=fmt, subtype=subtype)
                return buf.getvalue(), filename, mime
            except Exception as exc:  # codec unsupported by this libsndfile build
                last_err = exc
                buf.seek(0)
                buf.truncate(0)
        raise GroqError(f"Не удалось закодировать аудио ни в один формат: {last_err}")

    def _transcribe_one(self, client, payload: bytes, params: TranscribeParams,
                        filename: str, mime: str) -> list[Segment]:
        """POST one chunk with retry on 429/5xx, parse segments."""
        last_exc: Optional[Exception] = None
        for attempt in range(GROQ_MAX_RETRIES):
            try:
                resp = client.audio.transcriptions.create(
                    model=self.model,
                    # filename + mime must match the actual codec of `payload`
                    # or Groq rejects / mis-parses the upload.
                    file=(filename, payload, mime),
                    response_format="verbose_json",
                    timestamps="segment",
                    language=params.language_for("groq") or None,
                    temperature=params.temperatures[0],
                )
                return self._parse(resp)
            except Exception as exc:
                last_exc = exc
                if not self._is_retryable(exc):
                    # Non-retryable (4xx etc.): surface immediately.
                    raise
                if attempt == GROQ_MAX_RETRIES - 1:
                    # Retryable but out of attempts: break to the GroqError.
                    break
                backoff = min(2 ** attempt, 32)
                log.warning("groq: retry %d/%d после %s (%.1fs)", attempt + 1,
                            GROQ_MAX_RETRIES, type(exc).__name__, backoff)
                time.sleep(backoff)
        raise GroqError(f"Groq исчерпал попытки ({GROQ_MAX_RETRIES}): {last_exc}")

    def _is_retryable(self, exc: Exception) -> bool:
        """Decide if an exception is worth retrying (rate-limit / transient)."""
        # groq SDK raises groq.RateLimitError and APIStatusError with .status_code.
        status = getattr(exc, "status_code", None)
        if status is not None:
            return status == 429 or 500 <= int(status) < 600
        name = type(exc).__name__.lower()
        return "timeout" in name or "connection" in name or "temporar" in name

    def _parse(self, resp) -> list[Segment]:
        """Convert Groq verbose_json response into Segments (chunk-local times)."""
        segs = []
        for s in getattr(resp, "segments", []) or []:
            text = (getattr(s, "text", "") or "").strip()
            if not text:
                continue
            segs.append(Segment(
                start=float(getattr(s, "start", 0.0)),
                end=float(getattr(s, "end", 0.0)),
                text=text,
                confidence=None,  # Groq doesn't expose per-segment confidence
            ))
        return segs


def _norm(text: str) -> str:
    """Lowercase + collapse whitespace, for fuzzy text comparison."""
    return " ".join((text or "").lower().split())


def _dedupe_overlap(segments: list, overlap: float) -> list:
    """Drop duplicate segments produced inside the chunk overlap window.

    Adjacent chunks share an `overlap`-second tail/head, so a phrase spoken
    at a seam is transcribed twice at nearly identical timestamps. We treat
    two segments as the same utterance when:
      - their start times are within `overlap` seconds, AND
      - their normalized text is equal, OR
      - one fully contains the other AND the shorter text is at least 6 words
        (avoids "да" swallowing "да нет, наверное" and similar short-prefix
        false matches).
    """
    if not segments:
        return segments
    out: list = []
    for seg in segments:
        if out:
            prev = out[-1]
            same_time = abs(seg.start - prev.start) <= overlap + 0.25
            n_seg = _norm(seg.text)
            n_prev = _norm(prev.text)
            same_text = n_seg == n_prev
            # Substring match only counts when the shorter side is meaningful
            # (>= 6 words). Otherwise short common fragments would eat real
            # distinct segments.
            words_seg = len(n_seg.split())
            words_prev = len(n_prev.split())
            short_words = min(words_seg, words_prev)
            contained = (
                short_words >= 6
                and (n_seg in n_prev or n_prev in n_seg)
            )
            if same_time and (same_text or contained):
                # Keep the more complete / higher-confidence version.
                if (seg.confidence or 0) > (prev.confidence or 0) or len(seg.text) > len(prev.text):
                    out[-1] = seg
                continue
        out.append(seg)
    return out
