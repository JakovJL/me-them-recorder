"""Pipeline orchestration: tie mode (Call/Room/Online) to engine (local/groq).

In Call mode the channel identity *is* the speaker, so the pipeline emits
finalized me/them Segments immediately. Room mode transcribes one stream and
fuses pyannote speaker labels. Online mode is a hybrid: the mic channel is the
local user ("me") while the system-audio channel is diarized so each remote
participant gets a numbered identity.
"""
from __future__ import annotations

import logging
from contextlib import contextmanager, nullcontext
from pathlib import Path
from typing import Callable, Optional

from transcribe.params import TranscribeParams
from transcribe.types import DiarizationFailure, Segment

log = logging.getLogger(__name__)

# A Call/Online track whose windows never reach speech-level energy is treated
# as silent. Whisper is prone to hallucinating short phrases ("Obrigado.",
# "Thank you.") on near-silent tracks — the live streaming draft VAD-gates
# such tracks, so the full-source improve pass must behave the same way
# instead of inventing lines that were never spoken.
_SILENCE_WINDOW_SECONDS = 1.0
# Match the capture-health boundary: quieter sustained material is already
# reported as weak, while anything above this floor remains potentially usable
# after the engine's bounded normalization and must not be discarded here.
_SILENCE_FLOOR_DBFS = -50.0
_SILENCE_MIN_RATIO = 0.01      # >= 1% of 1-second windows above the floor
_SILENCE_MIN_SPEECH_SECONDS = 5.0  # ...or at least this much total speech


@contextmanager
def _engine_operation_scope(engine: object, *, shared: bool):
    """Serialize a full engine pass and bound its auxiliary GPU lifetime.

    The cached WhisperX engine keeps its CTranslate2 ASR model hot, but
    alignment/pyannote allocations must not survive between Online/Room
    operations on 4 GB GPUs.  Releasing before the pass handles state retained
    by older runs; releasing in ``finally`` also covers cancellation, CUDA OOM,
    and diarization failures.
    """
    if shared:
        from transcribe.engine_pool import engine_operation

        operation = engine_operation(engine)
    else:
        operation = nullcontext()
    release_auxiliary = getattr(engine, "release_auxiliary_models", None)
    with operation:
        if callable(release_auxiliary):
            release_auxiliary()
        try:
            yield
        finally:
            if callable(release_auxiliary):
                release_auxiliary()


def _release_external_diarization_runtime(engine: object | None = None) -> None:
    """Terminate the published Local Runtime after a GPU diarization pass.

    Local Runtime v3 predates operation-scoped auxiliary cleanup and caches
    pyannote inside its persistent worker.  Ending that worker is the only
    backward-compatible way for the lightweight app to return its CUDA memory
    without rebuilding the multi-gigabyte runtime.  A future request starts a
    fresh worker and reloads the ASR model normally.
    """
    try:
        from local_runtime_client import shutdown_runtime_client

        shutdown_runtime_client()
    except Exception:  # noqa: BLE001
        log.warning(
            "pipeline: could not release Local Runtime after diarization",
            exc_info=True,
        )
    mark_released = getattr(engine, "runtime_released", None)
    if callable(mark_released):
        mark_released()


def track_has_speech(path: Path) -> bool:
    """True when ``path`` contains audible speech-like energy.

    The check runs on the raw signal (no peak normalization, which would
    amplify quiet room tone up to speech level) and counts 1-second windows
    whose RMS exceeds a conservative floor. Unreadable files count as speech
    so the engine surfaces the real decode error instead of silently
    dropping a track.
    """
    try:
        from audio.io import load_audio_mono
        from config import MODEL_SAMPLE_RATE
        import numpy as np

        samples = load_audio_mono(path, normalize=False)
    except Exception:
        return True
    if samples is None or samples.size == 0:
        return False
    window = max(1, int(round(MODEL_SAMPLE_RATE * _SILENCE_WINDOW_SECONDS)))
    full_count = samples.size // window
    if full_count == 0:
        return True  # shorter than one window — leave the decision to ASR
    frames = samples[: full_count * window].reshape(full_count, window)
    rms = np.sqrt(np.mean(np.square(frames.astype(np.float32)), axis=1))
    remainder = samples[full_count * window :]
    if remainder.size:
        tail_rms = np.sqrt(np.mean(np.square(remainder.astype(np.float32))))
        rms = np.append(rms, tail_rms)
    count = int(rms.size)
    floor = 10.0 ** (_SILENCE_FLOOR_DBFS / 20.0)
    speech_windows = int(np.count_nonzero(rms > floor))
    return (
        speech_windows / count >= _SILENCE_MIN_RATIO
        or speech_windows >= _SILENCE_MIN_SPEECH_SECONDS
    )


def transcribe_call(
    me_wav: Path,
    them_wav: Path,
    engine_key: str,
    params: TranscribeParams,
    progress: Optional[Callable[[int, int], None]] = None,
    stage: Optional[Callable[[str], None]] = None,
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
        if not track_has_speech(path):
            log.info(
                "pipeline: %s track has no audible speech (%s); skipping "
                "transcription to avoid hallucinated lines",
                label, Path(path).name,
            )
            phase += 1
            return []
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

        if stage is not None:
            stage("transcribing")
        segs = engine.transcribe(path, params, progress=cb, stage=stage)
        for segment in segs:
            segment.speaker = label
        phase += 1
        return segs

    with _engine_operation_scope(engine, shared=shared_engine is not None):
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
    stage: Optional[Callable[[str], None]] = None,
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
            return engine.transcribe(
                mono_wav, params, progress=progress, stage=stage,
            )
        return _run_engine(
            engine_key, mono_wav, params, progress,
            engine_model=engine_model,
            stage=stage,
        )

    shared_engine = engine
    if engine_key == "local":
        engine = engine or _create_engine(engine_key, engine_model)
    with _engine_operation_scope(engine, shared=shared_engine is not None):
        return _room_segments(
            mono_wav, engine_key, params, progress, max_speakers, engine,
            engine_model=engine_model,
            stage=stage,
        )


def transcribe_online(
    me_wav: Path,
    them_wav: Path,
    engine_key: str,
    params: TranscribeParams,
    progress: Optional[Callable[[int, int], None]] = None,
    stage: Optional[Callable[[str], None]] = None,
    max_speakers: Optional[int] = None,
    engine_model: Optional[str] = None,
    engine: Optional[object] = None,
) -> list[Segment]:
    """Online meeting: mic = local user, system audio = diarized remote voices.

    The mic channel is transcribed and tagged ``me`` unchanged (the user's own
    voice is not played back through the system output, so the mic is its only
    source). The system channel runs the Room machinery, so remote participants
    come back with RAW pyannote labels that the caller numbers via
    ``diarize.assign.assign_speaker_ids`` — ``me`` keeps its role and is never
    numbered.

    When the system channel cannot be split (diarization error, or pyannote
    found no usable speaker boundaries), its segments degrade to the plain
    ``them`` role — the classic Call output. A hard error additionally raises
    ``DiarizationFailure`` carrying the merged transcript so the UI can warn
    without losing any text; the silent no-boundaries case is left for the
    caller's ``warn.diarizationNoSpeakers`` check.
    """
    shared_engine = engine
    engine = engine if engine is not None else _create_engine(engine_key, engine_model)

    phase = 0

    def phase_progress() -> Optional[Callable[[int, int], None]]:
        if progress is None:
            return None
        phase_index = phase

        def cb(done: int, total: int) -> None:
            progress(phase_index * 1000 + done, (phase_index + 1) * 1000 + total)

        return cb

    with _engine_operation_scope(engine, shared=shared_engine is not None):
        if stage is not None:
            stage("transcribing")
        if not track_has_speech(me_wav):
            log.info(
                "pipeline: mic track has no audible speech (%s); skipping "
                "transcription to avoid hallucinated lines",
                Path(me_wav).name,
            )
            me_segments = []
        else:
            me_segments = engine.transcribe(
                me_wav, params, progress=phase_progress(), stage=stage,
            )
        for segment in me_segments:
            segment.speaker = "me"
        phase += 1
        try:
            if not track_has_speech(them_wav):
                log.info(
                    "pipeline: system track has no audible speech (%s); "
                    "skipping transcription and diarization to avoid "
                    "hallucinated remote speakers",
                    Path(them_wav).name,
                )
                them_segments = []
            else:
                them_segments = _room_segments(
                    them_wav, engine_key, params, phase_progress(), max_speakers, engine,
                    engine_model=engine_model,
                    stage=stage,
                )
        except DiarizationFailure as exc:
            for segment in exc.segments:
                if not segment.speaker or segment.speaker == "unknown":
                    segment.speaker = "them"
            merged = me_segments + list(exc.segments)
            merged.sort(key=lambda s: s.start)
            raise DiarizationFailure(str(exc), merged) from exc

    if them_segments and not any(
        segment.speaker and segment.speaker != "unknown"
        for segment in them_segments
    ):
        for segment in them_segments:
            segment.speaker = "them"

    merged = me_segments + them_segments
    merged.sort(key=lambda s: s.start)
    return merged


def _room_segments(
    mono_wav: Path,
    engine_key: str,
    params: TranscribeParams,
    progress: Optional[Callable[[int, int], None]],
    max_speakers: Optional[int],
    engine: Optional[object],
    engine_model: Optional[str] = None,
    stage: Optional[Callable[[str], None]] = None,
) -> list[Segment]:
    """Room core: transcribe one stream and fuse diarization labels.

    Assumes the engine is already created and, when it is a shared pool
    engine, that the caller already holds its operation lease. Raises
    ``DiarizationFailure`` with the unlabeled transcript when speaker
    separation cannot run.
    """
    if engine_key == "local":
        # Source/dev runs use WhisperX's combined aligned path. Published
        # Local Runtime v3 predates the corrected WhisperX assignment call, so
        # reuse its already-supported ``transcribe`` + ``diarize`` protocol
        # methods and merge by timestamp instead of requiring a runtime rebuild.
        from runtime_manager import use_external_runtime

        if use_external_runtime():
            if stage is not None:
                stage("transcribing")
            segments = engine.transcribe(
                mono_wav, params, progress=progress, stage=stage,
            )
            from local_runtime_client import (
                LocalRuntimeWorkerError,
                runtime_diarize,
            )
            from diarize import merge as merge_mod

            try:
                if stage is not None:
                    stage("diarizing")
                turns = runtime_diarize(
                    mono_wav,
                    max_speakers=max_speakers,
                )
            except LocalRuntimeWorkerError as exc:
                raise DiarizationFailure(str(exc), segments) from exc
            finally:
                _release_external_diarization_runtime(engine)
            merge_mod.merge(segments, turns)
            return segments
        # WhisperX's fused path both aligns and separates speakers in one pass;
        # there is no granular diarization progress to report, so flip to the
        # diarizing stage before it starts.
        if stage is not None:
            stage("diarizing")
        return engine.align_and_diarize(
            mono_wav, params, progress=progress, max_speakers=max_speakers,
            stage=stage,
        )

    # Groq: transcribe first, then fuse with a separate pyannote pass.
    if stage is not None:
        stage("transcribing")
    if engine is None:
        segments = _run_engine(
            engine_key, mono_wav, params, progress,
            engine_model=engine_model,
            stage=stage,
        )
    else:
        segments = engine.transcribe(
            mono_wav, params, progress=progress, stage=stage,
        )
    from diarize import pyannote_diar, merge as merge_mod
    from local_runtime_client import LocalRuntimeWorkerError
    try:
        from runtime_manager import use_external_runtime

        if stage is not None:
            stage("diarizing")
        if use_external_runtime():
            from local_runtime_client import runtime_diarize

            try:
                turns = runtime_diarize(mono_wav, max_speakers=max_speakers)
            finally:
                _release_external_diarization_runtime(engine)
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
    stage: Optional[Callable[[str], None]] = None,
) -> list[Segment]:
    engine = _create_engine(engine_key, engine_model)
    return engine.transcribe(audio_path, params, progress=progress, stage=stage)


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
    elif engine_key == "native":
        from live_model_manager import DEFAULT_NATIVE_MODEL
        from transcribe.native_engine import NativeOfflineEngine

        engine = NativeOfflineEngine(engine_model or DEFAULT_NATIVE_MODEL)
    else:
        raise ValueError(f"Неизвестный движок: {engine_key!r}")
    return engine
