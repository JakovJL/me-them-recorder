"""Pipeline orchestration: tie mode (Call/Room) to engine (local/groq).

For Stage 2 only the transcription half runs; diarization (Room mode) lands
in Stage 3. In Call mode the channel identity *is* the speaker, so the
pipeline emits finalized me/them Segments immediately.
"""
from __future__ import annotations

import logging
from contextlib import nullcontext
from pathlib import Path
from typing import Callable, Optional

from transcribe.params import TranscribeParams
from transcribe.types import DiarizationFailure, Segment

log = logging.getLogger(__name__)


def transcribe_call(
    me_wav: Path,
    them_wav: Path,
    engine_key: str,
    params: TranscribeParams,
    progress: Optional[Callable[[int, int], None]] = None,
    engine_model: Optional[str] = None,
    engine: Optional[object] = None,
) -> list[Segment]:
    """Call mode: transcribe mic + loopback, tag by channel.

    Both source tracks are transcribed independently, then their segments are
    merged on the shared timeline and labeled me/them by source. No diarization
    needed — the device split is already the speaker split.

    Progress is reported per-phase to avoid mixing units: WhisperX reports
    segment counts while Groq reports chunk counts, and offsetting one by the
    other produces nonsense. Instead we tell the UI which phase we're in
    (1 of 2, then 2 of 2) and let the engine's own (done, total) describe
    intra-phase progress. The phase counter is strictly monotonic.
    """
    phase = 0
    shared_engine = engine
    engine = engine if engine is not None else _create_engine(engine_key, engine_model)

    def run_phase(path: Path, label: str) -> list[Segment]:
        nonlocal phase
        cb = None
        if progress is not None:
            phase_index = phase

            def cb(done: int, total: int) -> None:
                # Scale each engine-specific phase into a monotonic pair
                # without pretending their progress units are comparable.
                progress(
                    phase_index * 1000 + done,
                    (phase_index + 1) * 1000 + total,
                )

        segs = engine.transcribe(path, params, progress=cb)
        for segment in segs:
            segment.speaker = label
        phase += 1
        return segs

    if shared_engine is not None:
        from transcribe.engine_pool import engine_operation
        operation = engine_operation(engine)
    else:
        operation = nullcontext()
    with operation:
        me_segments = run_phase(me_wav, "me")
        them_segments = run_phase(them_wav, "them")

    merged = me_segments + them_segments
    merged.sort(key=lambda s: s.start)
    return merged


def transcribe_room(
    mono_wav: Path,
    engine_key: str,
    params: TranscribeParams,
    progress: Optional[Callable[[int, int], None]] = None,
    with_diarization: bool = True,
    max_speakers: Optional[int] = None,
    engine_model: Optional[str] = None,
    engine: Optional[object] = None,
) -> list[Segment]:
    """Room mode: transcribe one mic stream and (optionally) diarize.

    Source Local uses WhisperX align+diarize. Frozen Local Runtime and Groq
    transcribe first, then run pyannote separately and fuse via diarize.merge.

    Set with_diarization=False for a plain transcript (used by tests and by
    a future "no speaker split" option).

    Segments are returned with RAW pyannote labels ("SPEAKER_00", "unknown"),
    NOT me/them. The caller applies diarize.assign.assign_me_them when it
    wants the default mapping — typically after the user has had a chance to
    override it in the remap dialog. Keeping raw labels here is what makes
    manual reassignment reversible.
    """
    if not with_diarization:
        if engine is not None:
            return engine.transcribe(mono_wav, params, progress=progress)
        return _run_engine(
            engine_key, mono_wav, params, progress,
            engine_model=engine_model,
        )

    if engine_key == "local":
        # Source/dev runs use WhisperX's combined aligned path. Published
        # Local Runtime v3 predates the corrected WhisperX assignment call, so
        # reuse its already-supported ``transcribe`` + ``diarize`` protocol
        # methods and merge by timestamp instead of requiring a runtime rebuild.
        shared_engine = engine
        engine = engine or _create_engine("local", engine_model)
        if shared_engine is not None:
            from transcribe.engine_pool import engine_operation
            operation = engine_operation(engine)
        else:
            operation = nullcontext()
        with operation:
            from runtime_manager import use_external_runtime

            if use_external_runtime():
                segments = engine.transcribe(mono_wav, params, progress=progress)
                from local_runtime_client import (
                    LocalRuntimeWorkerError,
                    runtime_diarize,
                )
                from diarize import merge as merge_mod

                try:
                    turns = runtime_diarize(
                        mono_wav,
                        max_speakers=max_speakers,
                    )
                except LocalRuntimeWorkerError as exc:
                    raise DiarizationFailure(str(exc), segments) from exc
                merge_mod.merge(segments, turns)
                return segments
            return engine.align_and_diarize(
                mono_wav, params, progress=progress, max_speakers=max_speakers,
            )

    # Groq: transcribe first, then fuse with a separate pyannote pass.
    segments = _run_engine(
        engine_key, mono_wav, params, progress,
        engine_model=engine_model,
    )
    from diarize import pyannote_diar, merge as merge_mod
    from local_runtime_client import LocalRuntimeWorkerError
    try:
        from runtime_manager import use_external_runtime

        if use_external_runtime():
            from local_runtime_client import runtime_diarize

            turns = runtime_diarize(mono_wav, max_speakers=max_speakers)
        else:
            turns = pyannote_diar.diarize(mono_wav, max_speakers=max_speakers)
        merge_mod.merge(segments, turns)
    except (pyannote_diar.DiarizationError, LocalRuntimeWorkerError) as exc:
        log.warning("room: diarization failed (%s); keeping transcript unlabeled", exc)
        raise DiarizationFailure(str(exc), segments) from exc
    return segments


def _run_engine(
    engine_key: str,
    audio_path: Path,
    params: TranscribeParams,
    progress: Optional[Callable[[int, int], None]],
    engine_model: Optional[str] = None,
) -> list[Segment]:
    engine = _create_engine(engine_key, engine_model)
    return engine.transcribe(audio_path, params, progress=progress)


def _create_engine(engine_key: str, engine_model: Optional[str] = None):
    if engine_key == "local":
        from runtime_manager import use_external_runtime

        if use_external_runtime():
            from local_runtime_client import LocalRuntimeEngine

            engine = LocalRuntimeEngine(model_size=engine_model) if engine_model else LocalRuntimeEngine()
        else:
            from transcribe.whisperx_engine import WhisperXEngine

            engine = WhisperXEngine(model_size=engine_model) if engine_model else WhisperXEngine()
    elif engine_key == "groq":
        from transcribe.groq_engine import GroqEngine
        engine = GroqEngine(model=engine_model) if engine_model else GroqEngine()
    else:
        raise ValueError(f"Неизвестный движок: {engine_key!r}")
    return engine
