"""Pipeline orchestration: tie mode (Call/Room) to engine (local/groq).

For Stage 2 only the transcription half runs; diarization (Room mode) lands
in Stage 3. In Call mode the channel identity *is* the speaker, so the
pipeline emits finalized me/them Segments immediately.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from transcribe.params import TranscribeParams
from transcribe.types import Segment

log = logging.getLogger(__name__)


@dataclass
class EngineHandle:
    """A prepared, ready-to-call engine instance plus its display name."""

    key: str                       # "local" | "groq"
    label: str
    needs_cloud: bool


def transcribe_call(
    me_wav: Path,
    them_wav: Path,
    engine_key: str,
    params: TranscribeParams,
    progress: Optional[Callable[[int, int], None]] = None,
    engine_model: Optional[str] = None,
) -> list[Segment]:
    """Call mode: transcribe mic + loopback, tag by channel.

    Both WAVs are transcribed independently, then their segments are merged
    on the shared timeline and labeled me/them by source. No diarization
    needed — the device split is already the speaker split.

    Progress is reported per-phase to avoid mixing units: WhisperX reports
    segment counts while Groq reports chunk counts, and offsetting one by the
    other produces nonsense. Instead we tell the UI which phase we're in
    (1 of 2, then 2 of 2) and let the engine's own (done, total) describe
    intra-phase progress. The phase counter is strictly monotonic.
    """
    state = {"phase": 0}
    engine = _create_engine(engine_key, engine_model)

    def wrap_cb() -> Optional[Callable[[int, int], None]]:
        if progress is None:
            return None

        def cb(done: int, total: int) -> None:
            # Encode phase as the high word so the UI sees a monotonic,
            # unit-consistent value: phase index in the numerator's high bits.
            # We pass (phase, done, total) and let the UI format it; but the
            # GUI's signature is (done, total), so we synthesize a monotonic
            # pair by scaling the phase into the denominator.
            phase = state["phase"]
            # Denominator grows by 1000 per phase; numerator = phase*1000 +
            # done. This keeps ordering without claiming false precision.
            progress(phase * 1000 + done, (phase + 1) * 1000 + total)
        return cb

    def run_phase(path: Path, label: str) -> list[Segment]:
        cb = wrap_cb()
        segs = engine.transcribe(path, params, progress=cb)
        for segment in segs:
            segment.speaker = label
        state["phase"] += 1
        return segs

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
) -> list[Segment]:
    """Room mode: transcribe one mic stream and (optionally) diarize.

    Local path uses WhisperX align+diarize (one pipeline, no manual merge).
    Groq path transcribes then runs pyannote separately and fuses via
    diarize.merge.

    Set with_diarization=False for a plain transcript (used by tests and by
    a future "no speaker split" option).

    Segments are returned with RAW pyannote labels ("SPEAKER_00", "unknown"),
    NOT me/them. The caller applies diarize.assign.assign_me_them when it
    wants the default mapping — typically after the user has had a chance to
    override it in the remap dialog. Keeping raw labels here is what makes
    manual reassignment reversible.
    """
    if not with_diarization:
        return _run_engine(
            engine_key, mono_wav, params, progress, label_prefix=None,
            engine_model=engine_model,
        )

    if engine_key == "local":
        # Single pass: align_and_diarize transcribes + aligns + diarizes.
        # Skipping the separate _run_engine avoids transcribing twice.
        from transcribe.whisperx_engine import WhisperXEngine
        engine = WhisperXEngine(model_size=engine_model) if engine_model else WhisperXEngine()
        return engine.align_and_diarize(
            mono_wav, params, progress=progress, max_speakers=max_speakers,
        )

    # Groq: transcribe first, then fuse with a separate pyannote pass.
    segments = _run_engine(
        engine_key, mono_wav, params, progress, label_prefix=None,
        engine_model=engine_model,
    )
    from diarize import pyannote_diar, merge as merge_mod
    try:
        turns = pyannote_diar.diarize(mono_wav, max_speakers=max_speakers)
        merge_mod.merge(segments, turns)
    except pyannote_diar.DiarizationError as exc:
        log.warning("room: diarization skipped (%s)", exc)
    return segments


def _run_engine(
    engine_key: str,
    audio_path: Path,
    params: TranscribeParams,
    progress: Optional[Callable[[int, int], None]],
    label_prefix: Optional[str],
    engine_model: Optional[str] = None,
) -> list[Segment]:
    engine = _create_engine(engine_key, engine_model)
    segments = engine.transcribe(audio_path, params, progress=progress)
    if label_prefix is not None:
        for s in segments:
            s.speaker = label_prefix
    return segments


def _create_engine(engine_key: str, engine_model: Optional[str] = None):
    if engine_key == "local":
        from transcribe.whisperx_engine import WhisperXEngine
        engine = WhisperXEngine(model_size=engine_model) if engine_model else WhisperXEngine()
    elif engine_key == "groq":
        from transcribe.groq_engine import GroqEngine
        engine = GroqEngine(model=engine_model) if engine_model else GroqEngine()
    else:
        raise ValueError(f"Неизвестный движок: {engine_key!r}")
    return engine
