"""Cloud transcription via Groq API (plan item 6).

Groq caps a single request at ~25 MB / ~30 min. We don't trust the network
with hour-long files in one shot, so we:

1. Run a robust, window-adaptive energy VAD pass to find speech spans, then
   pack nearby spans into continuous ~GROQ_CHUNK_SECONDS chunks. Long speech
   spans use a small overlap so boundaries never split a word.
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
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from config import (
    GROQ_CHUNK_OVERLAP_SECONDS,
    GROQ_CHUNK_SECONDS,
    GROQ_MAX_RETRIES,
    GROQ_MODELS,
    MODEL_SAMPLE_RATE,
)
from audio.preprocess import robust_normalize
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
    samples: object  # zero-copy np.ndarray view, normalized just before upload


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
        stage: Optional[Callable[[str], None]] = None,
    ) -> list[Segment]:
        # ``stage`` is accepted for interface parity with the local engines.
        # The cloud engine has no model-loading phase, but it does report the
        # start of each bounded upload so the UI does not leave the previous
        # completed-chunk percentage on screen during a long request.
        api_key = os.environ.get("GROQ_API_KEY")
        if not api_key:
            raise GroqError(
                "Groq API key не задан. Введите его в приложении и нажмите "
                "«Сохранить ключи» или переключите движок на локальный."
            )
        client = self._make_client(api_key)

        samples, sr = self._load_mono(audio_path)
        return self._transcribe_samples(
            client, samples, sr, params, progress, stage=stage,
        )

    def transcribe_array(
        self,
        samples,
        sample_rate: int,
        params: TranscribeParams,
        progress: Optional[Callable[[int, int], None]] = None,
        stage: Optional[Callable[[str], None]] = None,
    ):
        """Transcribe an in-memory mono float32 buffer.

        Used by the live-transcription path so a ~60 s chunk bypasses the
        file decode (``_load_mono``) and goes straight to VAD + upload. The
        chunk's local timestamps start at 0; the caller is responsible for
        offsetting segments onto the session timeline.

        ``stage`` is accepted for interface parity and unused (no local
        model to load for a cloud engine).
        """
        import numpy as np

        api_key = os.environ.get("GROQ_API_KEY")
        if not api_key:
            raise GroqError(
                "Groq API key не задан. Введите его в приложении и нажмите "
                "«Сохранить ключи» или переключите движок на локальный."
            )
        client = self._make_client(api_key)
        # The pipeline's preprocess step keeps live audio at 16 kHz float32,
        # but accept any input and normalize defensively.
        arr = np.asarray(samples, dtype=np.float32)
        return self._transcribe_samples(
            client, arr, int(sample_rate), params, progress, stage=stage,
        )

    def _transcribe_samples(
        self,
        client,
        samples,
        sr: int,
        params: TranscribeParams,
        progress: Optional[Callable[[int, int], None]] = None,
        stage: Optional[Callable[[str], None]] = None,
    ) -> list[Segment]:
        """Shared VAD → chunk → upload → merge body for file and array input."""
        chunks = self._plan_chunks(samples, sr)
        total = len(chunks)
        log.info("groq: %d chunks (~%ds each)", total, GROQ_CHUNK_SECONDS)

        segments: list[Segment] = []
        for i, chunk in enumerate(chunks):
            if stage is not None:
                # A single Groq request can take minutes for a long meeting
                # (and retries make it longer). Mark that interval as active
                # work instead of leaving the previous chunk's percentage
                # looking frozen.
                stage("transcribing")
            normalized = robust_normalize(chunk.samples)
            payload, filename, mime = self._encode_audio(normalized, sr)
            chunk_segs = self._transcribe_one(
                client, payload, params, filename, mime,
                fallback_duration=chunk.duration,
            )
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
        # The SDK itself appends /openai/v1 to its default API origin.
        # Passing https://api.groq.com/openai/v1 as base_url would therefore
        # produce /openai/v1/openai/v1/audio/transcriptions and a 404.
        return Groq(api_key=api_key)

    def _load_mono(self, path: Path):
        import soundfile as sf  # type: ignore
        import numpy as np
        from audio.preprocess import preprocess

        data, sr = sf.read(str(path), dtype="float32", always_2d=True)
        # Loopback devices can emit tiny non-zero dither even when no system
        # audio is present.  Peak-normalizing that noise would turn it into a
        # loud, billable cloud request and can provoke hallucinations.
        peak = float(np.max(np.abs(data))) if data.size else 0.0
        if peak < 1e-4:  # below -80 dBFS: effectively digital silence
            return np.zeros(0, dtype=np.float32), MODEL_SAMPLE_RATE
        # VAD must see the original dynamic range. A single clipped click can
        # otherwise dominate whole-file peak normalization and hide quiet
        # speech. Each selected upload window is normalized independently.
        prepared = preprocess(data, sr, target_sr=MODEL_SAMPLE_RATE, normalize=False)
        return prepared.samples, prepared.sample_rate

    def _plan_chunks(self, samples, sr: int) -> list[_ChunkPlan]:
        """Find speech and pack it into continuous, timestamp-safe windows.

        Every window begins near real speech, avoiding Groq's tendency to
        anchor an utterance at zero after a long silent lead-in. Nearby spans
        remain in one continuous slice (including their real gaps), which
        preserves local timestamps and avoids one API request per sentence.
        """
        import numpy as np

        total = len(samples)
        # A missing capture channel is persisted as a meeting-length silent
        # WAV so the two files retain a shared timeline.  Do not turn that
        # placeholder into billable cloud requests.
        if total == 0 or not np.any(samples):
            return []

        spans = self._vad_spans(samples, sr)
        if not spans:
            return []

        pad = 0.30
        total_s = total / sr
        expanded: list[tuple[float, float]] = []
        for speech_start, speech_end in spans:
            start = max(0.0, speech_start - pad)
            end = min(total_s, speech_end + pad)
            # A continuous speech region can itself exceed the API window.
            while end - start > GROQ_CHUNK_SECONDS:
                split_end = start + GROQ_CHUNK_SECONDS
                expanded.append((start, split_end))
                start = split_end - GROQ_CHUNK_OVERLAP_SECONDS
            expanded.append((start, end))

        grouped: list[tuple[float, float]] = []
        for start, end in expanded:
            if grouped and end - grouped[-1][0] <= GROQ_CHUNK_SECONDS:
                grouped[-1] = (grouped[-1][0], max(grouped[-1][1], end))
            else:
                grouped.append((start, end))

        plans: list[_ChunkPlan] = []
        for start, end in grouped:
            seg = samples[int(round(start * sr)):int(round(end * sr))]
            plans.append(_ChunkPlan(
                start=start,
                duration=end - start,
                samples=seg,
            ))
        return plans

    def _vad_spans(
        self,
        samples,
        sr: int,
        frame_ms: int = 20,
        merge_gap_s: float = 0.35,
        min_span_s: float = 0.4,
    ) -> list[tuple[float, float]]:
        """Return ``[(start, end), ...]`` speech spans (seconds) via energy VAD.

        Each 60-second analysis window uses a low percentile as its noise floor
        and the 99.5th percentile as a robust ceiling. A single clipped click
        therefore cannot raise the threshold for an hour-long recording. Gaps
        shorter than ``merge_gap_s`` are bridged; short impulses are dropped.
        """
        import numpy as np

        if samples.size == 0:
            return []
        frame = max(1, int(sr * frame_ms / 1000))
        n = len(samples) // frame
        if n == 0:
            return []

        frames = samples[:n * frame].reshape(n, frame)
        energies = np.sqrt(
            np.einsum(
                "ij,ij->i",
                frames,
                frames,
                dtype=np.float64,
                optimize=True,
            ) / frame
        )

        if float(energies.max()) < 1e-4:
            return []  # effectively silent

        speech = np.zeros(n, dtype=bool)
        window_frames = max(1, int(60.0 * sr / frame))
        for window_start in range(0, n, window_frames):
            window_end = min(n, window_start + window_frames)
            window = energies[window_start:window_end]
            floor = float(np.percentile(window, 10))
            ceiling = float(np.percentile(window, 99.5))
            if ceiling < 1e-4:
                continue
            dynamic = ceiling - floor
            if dynamic <= 1e-6:
                threshold = max(1e-4, floor * 0.5)
            else:
                threshold = max(1e-4, floor + 0.10 * dynamic)
            speech[window_start:window_end] = window > threshold

        idx = np.where(speech)[0]
        if idx.size == 0:
            return []

        gap_frames = max(1, int(merge_gap_s * sr / frame))
        spans: list[tuple[int, int]] = []
        start = prev = int(idx[0])
        for k in idx[1:]:
            if k - prev > gap_frames:
                spans.append((start, prev + 1))
                start = int(k)
            prev = int(k)
        spans.append((start, prev + 1))

        out: list[tuple[float, float]] = []
        for (a, b) in spans:
            s = a * frame / sr
            e = b * frame / sr
            if e - s >= min_span_s:
                out.append((s, e))
        return out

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

    def _transcribe_one(
        self,
        client,
        payload: bytes,
        params: TranscribeParams,
        filename: str,
        mime: str,
        fallback_duration: float = 0.0,
    ) -> list[Segment]:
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
                    # Groq's Python SDK accepts a list here.  `timestamps`
                    # is not a valid argument and makes the request fail
                    # locally before any audio reaches the API.
                    timestamp_granularities=["segment"],
                    language=params.language_for("groq") or None,
                    temperature=params.temperatures[0],
                    prompt=params.initial_prompt or None,
                )
                return self._parse(resp, fallback_duration=fallback_duration)
            except Exception as exc:
                last_exc = exc
                if not self._is_retryable(exc):
                    # Non-retryable (4xx etc.): surface immediately as
                    # GroqError — the documented failure contract of this
                    # module — carrying the API status in the message
                    # instead of a raw SDK exception type.
                    status = getattr(exc, "status_code", None)
                    if status is not None:
                        raise GroqError(
                            f"Groq API отклонил запрос ({int(status)}): {exc}"
                        ) from exc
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

    def _parse(self, resp, fallback_duration: float = 0.0) -> list[Segment]:
        """Convert Groq verbose_json response into Segments (chunk-local times)."""
        language = _response_field(resp, "language", None)
        segs = []
        raw_segments = _response_field(resp, "segments", []) or []
        for s in raw_segments:
            # groq==1.5.0 models only the top-level `text` field. Extra
            # verbose_json fields are retained, but nested segments remain
            # plain dictionaries rather than typed SDK objects.
            text = (_response_field(s, "text", "") or "").strip()
            if not text:
                continue
            segs.append(Segment(
                start=float(_response_field(s, "start", 0.0)),
                end=float(_response_field(s, "end", 0.0)),
                text=text,
                confidence=None,  # Groq doesn't expose per-segment confidence
                language=language,
            ))
        if not segs:
            # Older SDK/API combinations may expose only the aggregate text
            # even when verbose_json was requested. Returning it is better
            # than incorrectly telling the user that nothing was recognized.
            text = (_response_field(resp, "text", "") or "").strip()
            if text:
                segs.append(Segment(0.0, fallback_duration, text, confidence=None, language=language))
        return segs


def _norm(text: str) -> str:
    """Lowercase + collapse whitespace, for fuzzy text comparison."""
    return " ".join((text or "").lower().split())


def _response_field(value, name: str, default=None):
    """Read a Groq response field from an SDK model or raw JSON mapping."""
    if isinstance(value, Mapping):
        return value.get(name, default)
    return getattr(value, name, default)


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
