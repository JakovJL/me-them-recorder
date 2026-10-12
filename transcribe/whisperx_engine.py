"""Local transcription via WhisperX (plan item 7).

WhisperX = faster-whisper (CTranslate2) + wav2vec2 forced alignment +
optional pyannote diarization, all in one pipeline. We use it for the local
engine because alignment gives word-level timestamps that make the later
me/them assignment far more precise.

VRAM strategy (item 7):
- Default compute_type = int8_float16 (fits 4 GB GPUs comfortably).
- Before loading we probe free VRAM via torch.cuda.mem_get_info when CUDA is
  available; if free VRAM is too low (< ~2.5 GB) we fall back to int8 on CPU
  so the app degrades gracefully instead of OOM-ing.
- Device/compute decisions are logged so the user can see what was chosen.
"""
from __future__ import annotations

import gc
import logging
import os
import threading
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable, Optional

from config import DEFAULT_COMPUTE_TYPE, DEFAULT_WHISPER_MODEL, MODELS_CACHE
from transcribe.params import TranscribeParams
from transcribe.silence import prepare_speech_feed, remap_segment
from transcribe.types import DiarizationFailure, Segment

log = logging.getLogger(__name__)

# Conservative floor: medium at int8_float16 needs ~2 GB; leave headroom.
MIN_VRAM_BYTES = 2 * 1024 ** 3

# pyannote community-1 peaks around 3 GB of VRAM (weights + per-chunk
# activations). When the hot ASR model plus the alignment model leave less
# than this free, Windows WDDM silently pages the diarizer into shared system
# memory — measured ~8x slower on a 4 GB GPU (24.7 min vs 2.9 min for a
# 25-minute track). Below this floor the fused pass drops the auxiliary
# residency before pyannote and re-warms the ASR model afterwards.
DIARIZATION_MIN_FREE_BYTES = 4 * 1024 ** 3

# pyannote checkpoint configs (speaker-diarization-3.1 and community-1 alike)
# ship embedding/segmentation batch sizes of 32, tuned for big desktop GPUs.
# On a small card those batches alone push the diarizer past dedicated VRAM
# into WDDM shared memory, where cuDNN cannot create engines at all ("GET
# was unable to find an engine to execute this computation") — observed as
# dedicated 4/4 GB plus shared 8/8 GB filled on a 4 GB laptop GPU before the
# pass died. Cap the batches on devices with little total VRAM; the stage is
# small next to the spill it prevents.
DIARIZATION_LOW_VRAM_TOTAL_BYTES = 6 * 1024 ** 3
DIARIZATION_LOW_VRAM_BATCH_CAP = 8
_DIARIZATION_BATCH_ATTRS = ("embedding_batch_size", "segmentation_batch_size")


def apply_diarization_batch_caps(
    pipeline: object, total_vram_bytes: "int | None"
) -> "list[tuple[str, int, int]]":
    """Cap pyannote batch sizes on small GPUs.

    Returns the applied changes as ``(attr, old, new)`` so the caller can
    log them; an empty list means nothing needed capping (big GPU, CPU
    device, or a pipeline without the attributes).
    """
    if total_vram_bytes is None:
        return []
    if total_vram_bytes > DIARIZATION_LOW_VRAM_TOTAL_BYTES:
        return []
    changes: "list[tuple[str, int, int]]" = []
    for attr in _DIARIZATION_BATCH_ATTRS:
        current = getattr(pipeline, attr, None)
        if isinstance(current, int) and current > DIARIZATION_LOW_VRAM_BATCH_CAP:
            setattr(pipeline, attr, DIARIZATION_LOW_VRAM_BATCH_CAP)
            changes.append((attr, current, DIARIZATION_LOW_VRAM_BATCH_CAP))
    return changes


@dataclass
class DeviceChoice:
    """Where the model will run, decided at load time."""

    device: str          # "cuda" | "cpu"
    compute_type: str    # e.g. "int8_float16", "int8"
    reason: str          # human-friendly explanation for the log


def pick_device(prefer_compute: str = DEFAULT_COMPUTE_TYPE) -> DeviceChoice:
    """Decide device + compute type from available hardware.

    Tries CUDA first; if CUDA is missing or VRAM is below MIN_VRAM_BYTES,
    falls back to CPU with int8. The decision is logged and returned so the
    GUI can surface it.
    """
    try:
        import torch  # type: ignore
    except ImportError:  # pragma: no cover - torch missing in test env
        return DeviceChoice("cpu", "int8", "torch не установлен — CPU/int8")

    if not torch.cuda.is_available():
        return DeviceChoice("cpu", "int8", "CUDA недоступен — CPU/int8")

    try:
        free, _total = torch.cuda.mem_get_info()
    except Exception:  # mem_get_info unsupported on some drivers
        free = MIN_VRAM_BYTES  # assume OK and let CUDA raise if not

    if free < MIN_VRAM_BYTES:
        log.warning(
            "whisperx: мало VRAM (%.1f GB free < %.1f GB), fallback на CPU/int8",
            free / 1024 ** 3, MIN_VRAM_BYTES / 1024 ** 3,
        )
        return DeviceChoice(
            "cpu", "int8",
            f"мало VRAM ({free / 1024 ** 3:.1f} GB) — CPU/int8",
        )
    return DeviceChoice("cuda", prefer_compute, f"CUDA OK — {prefer_compute}")


class WhisperXEngine:
    """Lazy WhisperX wrapper.

    Models are heavy; we defer loading until the first transcribe() call so
    importing this module (e.g. for tests) doesn't pull torch + CUDA.
    """

    def __init__(
        self,
        model_size: str = DEFAULT_WHISPER_MODEL,
        compute_type: str = DEFAULT_COMPUTE_TYPE,
        models_cache: Path = MODELS_CACHE,
    ) -> None:
        self.model_size = model_size
        self.compute_type = compute_type
        self.models_cache = models_cache
        self._device_choice: Optional[DeviceChoice] = None
        self._model = None
        self._align_model_cache: dict[str, object] = {}
        # Serializes first-call model loading so concurrent first-callers
        # (live worker + post-stop worker) share a single whisperx.load_model
        # instead of racing into a double CUDA init that OOMs/segfaults.
        self._model_lock = threading.Lock()

    def release_auxiliary_models(self) -> None:
        """Release operation-scoped alignment/diarization CUDA memory.

        The process-wide engine pool deliberately keeps the CTranslate2 ASR
        model hot.  Wav2Vec2 alignment and pyannote are different: retaining
        either after an Online/Room pass leaves too little transient VRAM for
        the next ASR encoder allocation on a 4 GB GPU.  Alignment models are
        reachable through ``_align_model_cache``; pyannote is operation-local
        and becomes collectible when the pipeline calls this method after the
        fused operation unwinds.

        Cleanup is best-effort and must never replace a transcription result
        (or its original error) with an allocator-maintenance failure.
        """
        cached_align_models = len(self._align_model_cache)
        self._align_model_cache.clear()
        gc.collect()

        device = self._device_choice
        if device is None or device.device != "cuda":
            return
        try:
            import torch  # type: ignore

            torch.cuda.empty_cache()
        except Exception:  # noqa: BLE001
            log.warning(
                "whisperx: could not release auxiliary CUDA cache",
                exc_info=True,
            )
            return
        if cached_align_models:
            log.info(
                "whisperx: released %d cached alignment model(s) from CUDA",
                cached_align_models,
            )

    def _empty_cuda_cache(self) -> None:
        """Drop Python references and return cached allocations to the driver."""
        gc.collect()
        try:
            import torch  # type: ignore

            torch.cuda.empty_cache()
        except Exception:  # noqa: BLE001 - cleanup must never break a pass
            log.debug("whisperx: cuda cache cleanup failed", exc_info=True)

    def _free_vram_bytes(self) -> Optional[int]:
        """Free CUDA memory in bytes, or None when CUDA is not in use."""
        if self.device_choice.device != "cuda":
            return None
        try:
            import torch  # type: ignore

            return int(torch.cuda.mem_get_info()[0])
        except Exception:  # noqa: BLE001 - probing must never break a pass
            return None

    def _unload_asr_model(self) -> None:
        """Drop the hot CTranslate2 model so pyannote can own the device.

        CTranslate2 models cannot migrate between devices, so releasing the
        reference (and the allocator cache) is the only way to return their
        VRAM; ``_ensure_model`` reloads the pipeline on the next use.
        """
        with self._model_lock:
            self._model = None
        self._empty_cuda_cache()

    def _release_for_diarization(self) -> bool:
        """Free ASR + alignment residency before pyannote when VRAM is tight.

        Returns True when the ASR model was unloaded and must be re-warmed.
        With enough free VRAM the pass is left untouched.
        """
        free = self._free_vram_bytes()
        if free is None or free >= DIARIZATION_MIN_FREE_BYTES:
            return False
        log.info(
            "whisperx: only %.1f GB VRAM free before diarization; releasing "
            "ASR and alignment models so pyannote stays on the device",
            free / 1024 ** 3,
        )
        self.release_auxiliary_models()
        self._unload_asr_model()
        return True

    def _rewarm_asr_model(self, params: TranscribeParams) -> None:
        """Best-effort reload of the hot ASR model after diarization."""
        try:
            self._ensure_model(params)
        except Exception:  # noqa: BLE001 - the next pass can reload on demand
            log.warning(
                "whisperx: could not re-warm the ASR model after diarization",
                exc_info=True,
            )

    @property
    def device_choice(self) -> DeviceChoice:
        if self._device_choice is None:
            # Keep every downloaded component (Whisper, VAD, alignment) in
            # the project cache. WhisperX otherwise writes its VAD model to
            # ~/.cache/torch, which breaks portable/restricted installs.
            from model_manager import configure_model_cache_environment

            configure_model_cache_environment(self.models_cache)
            self._device_choice = pick_device(self.compute_type)
            log.info("whisperx: %s", self._device_choice.reason)
        return self._device_choice

    def _ensure_model(
        self,
        params: TranscribeParams,
        stage: Optional[Callable[[str], None]] = None,
        phase: str = "transcribing",
    ) -> None:
        """Load the WhisperX model exactly once, reporting the load phase.

        Loading medium on CPU takes tens of seconds; without an event the UI
        would keep showing the previous phase ("Transcribing…") while the
        user stares at a motionless shimmer. When ``stage`` is given and the
        model is actually cold, emit ``loading_model`` before the load and
        the caller's ``phase`` (default "transcribing"; "diarizing" for the
        fused align+diarize entry) once it is in memory, so the UI always
        lands on a truthful phase and never gets stuck on the load label.
        Both emissions happen under ``_model_lock`` so a racing first-caller
        can never interleave its own phase events between them.
        """
        if self._model is not None:
            return
        with self._model_lock:
            if self._model is not None:
                return
            if stage is not None:
                stage("loading_model")
            # Set caches before importing WhisperX: its import chain
            # initializes Transformers and may otherwise touch the
            # user-wide HF cache.
            from model_manager import configure_model_cache_environment

            configure_model_cache_environment(self.models_cache)
            import whisperx  # type: ignore
            dc = self.device_choice
            asr_options = {
                "beam_size": params.beam_size,
                "temperatures": list(params.temperatures),
                "condition_on_previous_text": params.condition_on_previous_text,
                "no_speech_threshold": params.no_speech_threshold,
                "compression_ratio_threshold": params.compression_ratio_threshold,
                "log_prob_threshold": params.log_prob_threshold,
            }
            self._model = whisperx.load_model(
                self.model_size,
                device=dc.device,
                compute_type=dc.compute_type,
                download_root=str(self.models_cache),
                language=params.language_for("local"),
                asr_options=asr_options,
                # Deliberate WhisperX/Silero-compatible settings; VAD removes
                # non-speech before segmentation in the audited pipeline.
                vad_options={"vad_onset": 0.5, "vad_offset": 0.363},
                local_files_only=True,
            )
            if stage is not None:
                stage(phase)

    def transcribe(
        self,
        audio_path: Path,
        params: TranscribeParams,
        progress: Optional[Callable[[int, int], None]] = None,
        stage: Optional[Callable[[str], None]] = None,
    ) -> list[Segment]:
        """Transcribe a supported source-audio file into Segments.

        The file is gated on RAW levels (``transcribe.silence``): peak-
        normalizing a quiet track first adds up to +30 dB, lifting room noise
        above any silence floor until Whisper's decoder hallucinates a fluent
        speaker across minutes of silence (the α.280 bug class). Only the
        spans that clear the adaptive floor are normalized and fed, and the
        decoded timestamps are mapped back onto the true timeline. A flat
        silent track returns an honest empty transcript.

        `progress(done_segments, total_segments_or_unknown)` is called as
        segments are produced; total may be 0 if unknown. `stage` reports
        coarse pipeline phases (``loading_model`` while a cold model loads,
        then ``transcribing``).
        """
        self._ensure_model(params, stage=stage)
        from audio.io import load_audio_mono

        raw = load_audio_mono(audio_path, normalize=False)
        prepared = prepare_speech_feed(raw) if raw.size else None
        if prepared is None:
            return []
        audio, span_map = prepared
        return self._transcribe_audio(
            audio, params, progress=progress, span_map=span_map
        )

    def transcribe_array(
        self,
        samples: "np.ndarray",
        params: TranscribeParams,
        progress: Optional[Callable[[int, int], None]] = None,
        stage: Optional[Callable[[str], None]] = None,
    ) -> list[Segment]:
        """Transcribe an in-memory float32 numpy buffer.

        ``samples`` must be mono float32 (any sample rate that WhisperX's
        internal resampler accepts — typically 16 kHz). Use this for live
        transcription, where the audio already lives in memory and a
        round-trip through a WAV file would be pure overhead.

        The buffer is peak-normalized as one piece: the file entry point
        normalizes per gated speech span instead (see ``transcribe``), while
        short live windows have no track context to gate against.
        """
        self._ensure_model(params, stage=stage)
        import numpy as np
        from audio.preprocess import robust_normalize

        audio = robust_normalize(np.asarray(samples, dtype=np.float32))
        return self._transcribe_audio(audio, params, progress=progress)

    def _transcribe_audio(
        self,
        audio: "np.ndarray",
        params: TranscribeParams,
        progress: Optional[Callable[[int, int], None]] = None,
        span_map: Optional[list[tuple[float, float, float]]] = None,
    ) -> list[Segment]:
        """Shared inference body for file- and array-based transcription.

        Both public entry points converge here: the only difference is where
        the raw audio came from. The model must already be loaded. When the
        caller gated a file into concatenated speech spans, ``span_map``
        moves the decoded timestamps back onto the true timeline.
        """
        result = self._transcribe_model(audio, params)

        # The recognizer reports the detected language (or the forced one);
        # keep it on the segments so analysis can pin its output language
        # instead of trusting the LLM's guess.
        language = result.get("language") or params.language_for("local")
        segments: list[Segment] = []
        for seg in result.get("segments", []):
            text = (seg.get("text") or "").strip()
            if not text:
                continue
            segments.append(
                Segment(
                    start=float(seg["start"]),
                    end=float(seg["end"]),
                    text=text,
                    confidence=_avg_logprob_as_conf(seg.get("avg_logprob")),
                    language=language,
                )
            )
        if span_map is not None:
            for segment in segments:
                remap_segment(segment, span_map)
        if progress is not None:
            progress(len(segments), 0)
        return segments

    def _transcribe_model(
        self,
        audio: "np.ndarray",
        params: TranscribeParams,
    ):
        """Run the loaded WhisperX pipeline with the requested language mode."""
        language = params.language_for("local")
        self._reset_cached_tokenizer(language)
        # WhisperX 3.3.1's FasterWhisperPipeline.transcribe() accepts the
        # language but not faster-whisper's per-call ``initial_prompt``
        # keyword. The prompt is part of the pipeline's TranscriptionOptions,
        # so replace that immutable options object just for this call. This
        # also keeps the in-process source path consistent with the packaged
        # Local Runtime worker, and the original options are restored even if
        # inference raises.
        if params.initial_prompt:
            options = getattr(self._model, "options", None)
            if options is not None and hasattr(options, "initial_prompt"):
                try:
                    self._model.options = replace(
                        options, initial_prompt=params.initial_prompt,
                    )
                except (TypeError, ValueError):
                    # A preserved/alternate WhisperX wrapper may expose an
                    # options object that is not a dataclass. Omitting the
                    # optional prompt is safer than crashing live capture.
                    log.debug(
                        "whisperx: pipeline options do not support initial_prompt",
                        exc_info=True,
                    )
                else:
                    try:
                        return self._model.transcribe(audio, language=language)
                    finally:
                        self._model.options = options
        return self._model.transcribe(audio, language=language)

    def _reset_cached_tokenizer(self, language: Optional[str]) -> None:
        """Discard a WhisperX tokenizer that cannot be reused safely.

        faster-whisper stores ``Tokenizer.task`` as a numeric token ID after
        construction. WhisperX 3.3.1 mistakenly reuses that integer as the
        string task name when it rebuilds a tokenizer for a different language,
        which raises ``ValueError: '<id>' is not a valid task``. Letting
        WhisperX take its fresh-tokenizer path keeps the task name valid while
        retaining the heavy model in memory.

        Auto detection also needs a fresh tokenizer for each independent input;
        otherwise the language detected for one Call channel or live window is
        silently inherited by the next one.
        """
        tokenizer = getattr(self._model, "tokenizer", None)
        if tokenizer is None:
            return
        current_language = getattr(tokenizer, "language_code", None)
        if language is None or current_language != language:
            log.debug(
                "whisperx: resetting tokenizer language %s -> %s",
                current_language or "<unknown>",
                language or "<auto>",
            )
            self._model.tokenizer = None

    # -- alignment + diarization (Room mode, local path) ------------------
    def align_and_diarize(
        self,
        audio_path: Path,
        params: TranscribeParams,
        progress: Optional[Callable[[int, int], None]] = None,
        max_speakers: Optional[int] = None,
        stage: Optional[Callable[[str], None]] = None,
    ) -> list[Segment]:
        """Transcribe + forced-align + diarize in one pass (Room mode, local).

        Returns Segments with word-level-tight timestamps and a pyannote
        speaker label on each. The me/them mapping itself is applied later
        by diarize.assign.assign_me_them — this method only attaches the
        raw pyannote label (e.g. "SPEAKER_00").

        ``stage`` reports ``loading_model`` while a cold model loads; the
        engine emits ``diarizing`` itself right before pyannote starts, so the
        stage never covers the system-track transcription/alignment. On GPUs
        where the ASR + alignment residency would push pyannote into shared
        system memory (4 GB class), the pass releases both before diarization
        and re-warms the ASR model afterwards.

        The file is gated on RAW levels exactly like ``transcribe``: only
        speech spans that clear the adaptive floor are normalized and fed,
        alignment and diarization both see the same span-concatenated audio,
        and the final timestamps are mapped back onto the true timeline. A
        flat silent track returns an honest empty transcript.
        """
        self._ensure_model(params, stage=stage)
        import whisperx  # type: ignore

        from audio.io import load_audio_mono

        raw = load_audio_mono(audio_path, normalize=False)
        prepared = prepare_speech_feed(raw) if raw.size else None
        if prepared is None:
            return []
        audio, span_map = prepared
        result = self._transcribe_model(audio, params)

        # Forced alignment tightens segment boundaries to word level and is
        # what makes diarization fusion accurate. Model language is the
        # detected/forced language of the transcript.
        lang = result.get("language") or params.language_for("local") or "en"
        align_model, meta = self._get_align_model(lang)
        try:
            aligned = whisperx.align(
                result["segments"], align_model, meta, audio,
                device=self.device_choice.device,
                return_char_alignments=False,
            )
        except Exception as exc:
            log.warning("whisperx: align failed (%s), using unaligned segments", exc)
            aligned = result

        # Diarization uses only the managed local cache. The token is needed
        # for the explicit download, not for later offline inference.
        diarization_error: Exception | None = None
        diarize_pipeline = None
        rewarm_asr = False
        if stage is not None:
            stage("diarizing")
        try:
            rewarm_asr = self._release_for_diarization()
            diarize_pipeline = self._get_diarizer()
            if diarize_pipeline is not None:
                try:
                    diar_kwargs = {}
                    if max_speakers is not None:
                        diar_kwargs["max_speakers"] = max_speakers
                    diar_segments = diarize_pipeline(audio, **diar_kwargs)
                    assigned = whisperx.assign_word_speakers(diar_segments, aligned)
                    merged = assigned["segments"]
                except Exception as exc:
                    log.warning(
                        "whisperx: diarize failed (%s), keeping the transcript unlabeled",
                        exc,
                        exc_info=True,
                    )
                    diarization_error = exc
                    merged = aligned["segments"]
            else:
                diarization_error = RuntimeError("managed pyannote pipeline is unavailable")
                merged = aligned["segments"]
        finally:
            # pyannote must be gone before the ASR reload, or the reload would
            # spill into shared memory the same way the diarizer did.
            diarize_pipeline = None
            self._empty_cuda_cache()
            if rewarm_asr:
                self._rewarm_asr_model(params)

        segments: list[Segment] = []
        for seg in merged:
            text = (seg.get("text") or "").strip()
            if not text:
                continue
            speaker = seg.get("speaker")  # pyannote label, e.g. "SPEAKER_00"
            segments.append(Segment(
                start=float(seg.get("start", 0.0)),
                end=float(seg.get("end", 0.0)),
                text=text,
                speaker=speaker,
                confidence=_avg_logprob_as_conf(seg.get("avg_logprob")),
                language=lang,
            ))
        for segment in segments:
            remap_segment(segment, span_map)
        if progress is not None:
            progress(len(segments), 0)
        if diarization_error is not None:
            raise DiarizationFailure(str(diarization_error), segments) from diarization_error
        return segments

    def _get_align_model(self, lang: str):
        """Load (and cache) the wav2vec2 alignment model for a language."""
        import whisperx  # type: ignore
        if lang in self._align_model_cache:
            return self._align_model_cache[lang]
        log.info("whisperx: loading align model for lang=%s", lang)
        model, meta = whisperx.load_align_model(
            language_code=lang, device=self.device_choice.device,
            model_dir=str(self.models_cache),
        )
        self._align_model_cache[lang] = (model, meta)
        return model, meta

    def _get_diarizer(self):
        """Load the app-managed pyannote diarization pipeline.

        Returns None if the managed pyannote bundle is unavailable; callers
        handle the missing case gracefully.
        """
        token = os.environ.get("HF_TOKEN") or None
        from model_manager import (
            configure_model_cache_environment,
            is_pyannote_downloaded,
            offline_hf,
        )

        if not is_pyannote_downloaded(self.models_cache):
            log.warning("whisperx: managed pyannote model missing — diarization skipped")
            return None
        configure_model_cache_environment(self.models_cache)
        try:
            import inspect
            import torch  # type: ignore
            from pyannote.audio import Pipeline  # type: ignore

            with offline_hf(self.models_cache / "hub"):
                # pyannote 4 renamed use_auth_token -> token; pick the kwarg
                # the installed version actually accepts (a TypeError retry
                # would mask the real error with a bogus-kwarg message).
                params = inspect.signature(Pipeline.from_pretrained).parameters
                token_kwarg = "token" if "token" in params else "use_auth_token"
                model = Pipeline.from_pretrained(
                    "pyannote/speaker-diarization-3.1",
                    cache_dir=self.models_cache / "hub",
                    **{token_kwarg: token},
                )
            if model is None:
                raise RuntimeError("pyannote returned no pipeline")
            model.to(torch.device(self.device_choice.device))
            if self.device_choice.device == "cuda":
                total_vram: "int | None"
                try:
                    total_vram = torch.cuda.get_device_properties(
                        torch.cuda.current_device()
                    ).total_memory
                except Exception:  # noqa: BLE001 - probing must not break the load
                    total_vram = None
                for attr, old, new in apply_diarization_batch_caps(model, total_vram):
                    log.info(
                        "whisperx: capped %s %d -> %d for low-VRAM GPU "
                        "(%.1f GB total)",
                        attr, old, new, (total_vram or 0) / 1024 ** 3,
                    )
            # whisperx 3.8.6 removed DiarizationPipeline from the top-level
            # namespace (it lives in whisperx.diarize and its __call__ expects
            # pyannote 4's DiarizeOutput). Own thin wrapper here instead: it
            # unwraps the v4 result via _DiarizeOutputAdapter and produces the
            # exact DataFrame contract assign_word_speakers consumes on both
            # whisperx lines (3.3.1 and 3.8.6), offline and dependency-free.
            return _ManagedDiarizer(model, self.device_choice.device)
        except Exception as exc:
            log.warning("whisperx: diarizer load failed (%s)", exc)
            return None

class _DiarizeOutputAdapter:
    """Normalize pyannote 3.x/4.x pipeline results for our wrapper.

    On pyannote 4 the pipeline returns a ``DiarizeOutput`` whose turn source
    is ``exclusive_speaker_diarization``; unwrap it here so the runtime and
    the worker never disagree about the result shape. Bare Annotations (3.x)
    pass through unchanged.
    """

    def __init__(self, pipeline: object) -> None:
        self._pipeline = pipeline

    def __call__(self, audio: object, **kwargs: object) -> object:
        output = self._pipeline(audio, **kwargs)
        return (
            output.exclusive_speaker_diarization
            if hasattr(output, "exclusive_speaker_diarization")
            else output
        )


class _ManagedDiarizer:
    """Call the managed pyannote pipeline and shape the result for whisperx.

    whisperx's own diarization wrapper expects pyannote 4's DiarizeOutput and
    hides the cache_dir behind its constructor, so the engine builds speaker
    turns from the app-managed offline pipeline itself. The result mirrors
    what ``whisperx.diarize.DiarizationPipeline.__call__`` returns on both
    supported whisperx lines: a pandas DataFrame with one row per speaker
    turn (``segment``/``label``/``speaker``/``start``/``end``), which
    ``assign_word_speakers`` consumes unchanged.
    """

    def __init__(self, pipeline: object, device: str) -> None:
        self._pipeline = _DiarizeOutputAdapter(pipeline)
        self._device = device

    def __call__(self, audio: object, max_speakers: Optional[int] = None) -> object:
        import numpy as np
        import pandas as pd
        import torch

        kwargs = {"max_speakers": max_speakers} if max_speakers is not None else {}
        # pyannote accepts a path or a Mapping; the engine hands us the mono
        # 16 kHz float array that whisperx's wrapper used to reshape itself.
        if isinstance(audio, np.ndarray):
            audio = {
                "waveform": torch.from_numpy(audio[None, :]),
                "sample_rate": 16000,
            }
        annotation = self._pipeline(audio, **kwargs)
        turns = list(annotation.itertracks(yield_label=True))
        frame = pd.DataFrame(
            turns, columns=["segment", "label", "speaker"]
        )
        if frame.empty:
            frame["start"] = pd.Series(dtype="float64")
            frame["end"] = pd.Series(dtype="float64")
            return frame
        frame["start"] = frame["segment"].apply(lambda x: x.start)
        frame["end"] = frame["segment"].apply(lambda x: x.end)
        return frame


def _avg_logprob_as_conf(avg_logprob: Optional[float]) -> Optional[float]:
    """Map avg_logprob (negative, ~ -1..0) to a rough [0,1] confidence.

    Linear mapping with a floor: logprob 0 → 1.0, logprob -1 → ~0.37, very
    negative → ~0. Good enough for a UI hint, not a calibration.
    """
    if avg_logprob is None:
        return None
    import math
    return max(0.0, min(1.0, math.exp(avg_logprob)))
