"""Two-channel coordinator for transcribe.cpp cache-aware streaming."""
from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

import numpy as np

from audio.preprocess import resample_linear
from live_runtime_client import LiveRuntimeClient, LiveRuntimeWorkerError
from transcribe.types import Segment

MODEL_SAMPLE_RATE = 16_000
BATCH_MS = 320
BATCH_SAMPLES = MODEL_SAMPLE_RATE * BATCH_MS // 1000
LANGUAGE_LOCALES = {
    "en": "en-US",
    "es": "es-ES",
    "de": "de-DE",
    "fr": "fr-FR",
    "pt": "pt-BR",
    "ru": "ru-RU",
    "ja": "ja-JP",
    "zh": "zh-CN",
    "auto": "auto",
}

# The recognizer commits a stable-prefix hypothesis eagerly, often one word (or
# even a word fragment) at a time. Buffering committed deltas and flushing only
# at sentence boundaries turns those fragments into complete lines, so the live
# transcript reads the way competitors' do instead of a pile of single words.
_SENTENCE_END = re.compile(r"(?<=[.!?\u2026\u3002\uff01\uff1f])\s+")
_MAX_BUFFER_WORDS = 20
# Int16 RMS above this counts as voiced (~ -40 dBFS). Used to find the first
# speech onset and to break lines at real pauses instead of committing one
# endless unpunctuated run over background audio.
_VOICE_RMS = 300.0
_PAUSE_MS = 700.0
# A pause flush needs at least this many committed words; a shorter buffer is
# usually a recognizer fragment ("Hel") that must keep accumulating, not an
# utterance that ended.
_MIN_PAUSE_WORDS = 2
# ...but Call-mode local turns are routinely a single word ("yes", "ok"), and
# stranding them in the gray tail until the channel's next utterance (or Stop)
# made the me channel visibly lag behind them. A pause this much deeper than
# _PAUSE_MS flushes a short buffer too: by then several silent feeds have
# produced agreeing hypotheses, so a recognizer fragment that was still
# extending has already committed its completion.
_PAUSE_DEEP_MS = 1400.0
# The recognizer commits a stable prefix with a large, growing delay: on a
# slow CPU it can report ``input_ms`` tens of seconds ahead of the audio the
# committed words were actually spoken at, and everything still uncommitted
# arrives at ``finalize`` with ``input_ms`` = the whole stream. Mapping a
# segment's end to that inflated position stretches mid-recording speech all
# the way to the end of the recording. The coordinator knows where speech
# actually occurred (voiced batches it fed), so it caps ``end`` at the last
# voiced position plus this small tail for the recognizer's closing words.
_COMMIT_TAIL_PAD_S = 1.5


def _buffer_units(text: str) -> int:
    """Meaningful tokens in the buffer for fragment-size checks.

    Whitespace-separated words, except that CJK text rarely uses spaces: an
    unpunctuated Japanese/Chinese run would otherwise count as one "word"
    and never satisfy the pause flush or the max-buffer valve, buffering a
    whole meeting until ``finalize``. Count CJK characters as tokens.
    """
    words = text.split()
    if len(words) > 1:
        return len(words)
    if not words:
        return 0
    cjk = sum(1 for ch in words[0] if "\u4e00" <= ch <= "\u9fff")
    return max(cjk, 1)


def _partition_sentences(text: str) -> tuple[list[str], str]:
    """Split buffered committed text into finished sentences plus a partial tail.

    A chunk is finished when it ends with sentence-ending punctuation; the
    trailing unpunctuated part stays buffered until the recognizer commits its
    end or ``finalize`` flushes it.
    """
    complete: list[str] = []
    start = 0
    for match in _SENTENCE_END.finditer(text):
        sentence = text[start:match.start()].strip()
        if sentence:
            complete.append(sentence)
        start = match.end()
    return complete, text[start:]


@dataclass
class _StreamState:
    pending: np.ndarray = field(
        default_factory=lambda: np.zeros(0, dtype=np.int16)
    )
    committed_text: str = ""
    unstable_text: str = ""
    timeline_start: float | None = None
    last_segment_end: float = 0.0
    pending_committed: list[Segment] = field(default_factory=list)
    # Committed text since the last flushed sentence boundary, kept raw so
    # fragments that split a word rejoin exactly as the recognizer wrote them.
    buffer_text: str = ""
    # Cumulative input_ms fed to the recognizer (energy bookkeeping).
    fed_ms: int = 0
    # Cumulative *voiced* audio fed so far, and the value it had when the
    # recognizer last produced text. Both counters advance only on speech, so
    # their difference is "how much speech has no text yet" — a duration that
    # silence cannot inflate, whether the quiet came before or after the words.
    # Absolute stream positions cannot express this: they carry every silent
    # millisecond between the last text and the newest speech.
    voiced_ms: float = 0.0
    text_voiced_ms: float = 0.0
    # Input_ms position of the first voiced batch; the first segment starts
    # there rather than at the stream start so pre-speech silence does not
    # shift the merged me/them ordering.
    voiced_start_ms: float | None = None
    # Input_ms position where the current voiced run began (reset whenever
    # speech resumes after a real pause). A flushed line starts at the onset
    # of the speech that produced it, not at the channel's previous segment
    # end, so a line spoken long after the last one sorts where it was said.
    run_voiced_start_ms: float | None = None
    # Input_ms onset of the voiced run that produced the current buffer_text
    # (captured when the first committed delta lands in an empty buffer).
    buffer_origin_ms: float | None = None
    # Input_ms position just after the last voiced batch fed so far. A
    # delayed commit's end is capped at this (plus a small tail) because the
    # recognizer's ``input_ms`` at result time runs far ahead of where the
    # committed words were spoken.
    last_voiced_end_ms: float = 0.0
    # Consecutive unvoiced input_ms since the last voiced batch.
    silence_ms: float = 0.0
    # A pause long enough to end an utterance was already flushed once for
    # this silence run (re-armed when speech resumes).
    pause_flush_done: bool = False
    flushed_once: bool = False


class StreamingCoordinator:
    """Own one model and two independent ``me`` / ``them`` stream states."""

    def __init__(
        self,
        client: LiveRuntimeClient,
        emit: Callable[[dict], None],
        *,
        generation: int,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.client = client
        self.emit = emit
        self.generation = generation
        self.clock = clock
        self._started_at = clock()
        self._states = {"me": _StreamState(), "them": _StreamState()}
        self._segments: list[Segment] = []
        self._lock = threading.RLock()
        self._active = False
        # What ``load_model`` reported about the model it actually loaded
        # (backend + architecture). The runtime resolves ``auto`` itself, so
        # this is the only place that knows whether the live model ended up on
        # the GPU or fell back to the CPU — the difference between keeping up
        # with a call and falling permanently behind it.
        self.backend_info: dict = {}
        # The first recognizer result must be visible immediately; subsequent
        # updates are rate-limited to four per second. The budget is
        # per stream: the drain loop always feeds "me" before "them", so one
        # coordinator-wide timestamp would let me's refreshes starve them's
        # non-forced updates whenever both channels land in the same drain.
        self._last_emit: dict[str, float] = {
            "me": float("-inf"),
            "them": float("-inf"),
        }
        # Tail text last sent per stream. Feeds arrive continuously (silence
        # included), so an update whose committed list is empty and whose tail
        # is unchanged carries no information — skip crossing the bridge with
        # it instead of re-rendering the drawer several times a second.
        self._last_tail: dict[str, str] = {}

    @property
    def segments(self) -> list[Segment]:
        with self._lock:
            return list(self._segments)

    @property
    def model_backend(self) -> str:
        """Backend the runtime actually selected (``vulkan`` / ``cpu`` / "")."""
        return str(self.backend_info.get("backend") or "")

    def lag_seconds(self, *, elapsed: float | None = None) -> float:
        """How far the drawer's text is behind the recording clock.

        The recognizer runs synchronously inside ``feed``: when a batch
        returns, its text covers the audio handed over so far. What the old
        voiced-only metric missed is everything *captured but not yet fed* —
        on a slow CPU each synchronous feed takes longer than the audio it
        consumes, the drain loop falls behind the capture clock, and the text
        for a batch arrives when that audio is already tens of seconds old.
        That distance is ``elapsed - fed position``, the true backlog, and a
        micro partial update cannot zero it. ``stalled`` (voiced audio fed
        that produced no text at all) is added on top for a recognizer that
        answers nothing.

        ``elapsed`` is the recording clock in seconds (pause-excluded, the
        session's own timeline). Callers with a live session pass
        ``session.elapsed()``; the fallback is the injected monotonic clock
        so standalone tests stay deterministic. The worst stream wins: a call
        is only as live as its slower channel.
        """
        if elapsed is None:
            elapsed = self.clock() - self._started_at
        worst = 0.0
        with self._lock:
            # The newest audio position the recognizer has received. The
            # shared capture clock minus this position is the backlog both
            # channels are behind by; each stream's own start offset lives in
            # its timeline_start, so the max hides a late-opened stream
            # instead of counting its offset as lag.
            fed_edge = max(
                (state.timeline_start or 0.0) + state.fed_ms / 1000.0
                for state in self._states.values()
            )
            backlog_s = max(0.0, elapsed - fed_edge)
            for state in self._states.values():
                stalled_s = max(
                    0.0, state.voiced_ms - state.text_voiced_ms
                ) / 1000.0
                pending_s = state.pending.size / MODEL_SAMPLE_RATE
                # ``pending`` is already inside the backlog gap; the max keeps
                # unfed audio visible even if a caller passes a skewed clock.
                worst = max(
                    worst, backlog_s + stalled_s, pending_s + stalled_s
                )
        return worst

    def start(
        self, model_path, *, backend: str, language: str, context_right: int = 0
    ) -> None:
        locale = LANGUAGE_LOCALES.get(language)
        if locale is None:
            raise ValueError(f"unsupported streaming language: {language}")
        self.client.hello()
        loaded = self.client.load_model(model_path, backend)
        self.backend_info = dict(loaded) if isinstance(loaded, dict) else {}
        try:
            self.client.begin("me", locale, context_right=context_right or None)
            self.client.begin("them", locale, context_right=context_right or None)
        except Exception:
            self.client.unload_model()
            raise
        # The clock fallback starts counting after the model load: load time
        # is not audio backlog (the first drain collects the audio captured
        # during it in one go).
        self._started_at = self.clock()
        self._active = True

    @staticmethod
    def _mono_int16(samples: np.ndarray, source_rate: int) -> np.ndarray:
        value = np.asarray(samples)
        if value.ndim == 2:
            value = value.astype(np.float32).mean(axis=1)
        value = value.reshape(-1)
        if value.dtype != np.int16:
            if np.issubdtype(value.dtype, np.floating):
                peak = float(np.max(np.abs(value))) if value.size else 0.0
                if peak <= 1.5:
                    value = value * 32767.0
            value = np.clip(np.rint(value), -32768, 32767).astype(np.int16)
        if source_rate != MODEL_SAMPLE_RATE and value.size:
            resampled = resample_linear(
                value.astype(np.float32), source_rate, MODEL_SAMPLE_RATE
            )
            value = np.clip(np.rint(resampled), -32768, 32767).astype(np.int16)
        return value

    def feed(
        self,
        stream_id: str,
        samples: np.ndarray,
        source_rate: int,
        *,
        timeline_start: float,
    ) -> None:
        if stream_id not in self._states:
            raise ValueError("stream_id must be me or them")
        value = self._mono_int16(samples, source_rate)
        if value.size == 0:
            return
        with self._lock:
            if not self._active:
                return
            state = self._states[stream_id]
            if state.timeline_start is None:
                state.timeline_start = max(0.0, float(timeline_start))
                state.last_segment_end = state.timeline_start
            state.pending = np.concatenate((state.pending, value))
            while state.pending.size >= BATCH_SAMPLES:
                batch = state.pending[:BATCH_SAMPLES]
                state.pending = state.pending[BATCH_SAMPLES:]
                rms = float(
                    np.sqrt(np.mean(batch.astype(np.float32) ** 2))
                )
                if rms >= _VOICE_RMS:
                    if state.voiced_start_ms is None:
                        state.voiced_start_ms = state.fed_ms
                    if state.run_voiced_start_ms is None or state.silence_ms >= _PAUSE_MS:
                        # Speech resuming after a real pause starts a new
                        # utterance run (also the very first run).
                        state.run_voiced_start_ms = state.fed_ms
                    state.silence_ms = 0.0
                    state.pause_flush_done = False
                    state.last_voiced_end_ms = state.fed_ms + BATCH_MS
                    state.voiced_ms += BATCH_MS
                else:
                    state.silence_ms += BATCH_MS
                state.fed_ms += BATCH_MS
                result = self.client.feed(stream_id, batch)
                self._apply_result(stream_id, result)
                units = _buffer_units(state.buffer_text)
                if (
                    state.silence_ms >= _PAUSE_MS
                    and state.buffer_text
                    and units
                    and not state.pause_flush_done
                    and (
                        units >= _MIN_PAUSE_WORDS
                        # A much deeper pause is itself evidence the short
                        # buffer was the whole utterance, not a fragment.
                        or state.silence_ms >= _PAUSE_DEEP_MS
                    )
                ):
                    # A real speech gap ended the utterance: flush the text
                    # committed so far (including the recognizer's delayed
                    # commits that arrive during the silence) so the live
                    # transcript breaks into lines at pauses even when the
                    # recognizer never commits sentence punctuation.
                    state.pause_flush_done = True
                    self._apply_result(
                        stream_id,
                        {
                            "committed": state.committed_text,
                            "unstable": state.unstable_text,
                            "input_ms": int(result.get("input_ms") or 0)
                            or state.fed_ms,
                        },
                        force=True,
                    )

    def _apply_result(self, stream_id: str, result: dict, *, force: bool = False) -> None:
        state = self._states[stream_id]
        committed = str(result.get("committed") or "")
        unstable = str(result.get("unstable") or "")
        if committed.startswith(state.committed_text):
            suffix = committed[len(state.committed_text):]
        else:
            raise LiveRuntimeWorkerError(
                f"live runtime rewrote committed {stream_id} text"
            )
        produced_text = (
            committed != state.committed_text or unstable != state.unstable_text
        )
        state.committed_text = committed
        state.unstable_text = unstable
        if produced_text:
            # The recognizer answered for everything voiced it has been fed.
            state.text_voiced_ms = state.voiced_ms
        input_ms = max(0, int(result.get("input_ms") or 0))
        if suffix:
            if not state.buffer_text.strip():
                # The buffer's first delta: remember where the speech that
                # produced this run began so the flushed line starts there
                # even when the channel was silent for a long time before.
                state.buffer_origin_ms = (
                    state.run_voiced_start_ms
                    if state.run_voiced_start_ms is not None
                    else state.voiced_start_ms
                )
            # Keep the raw delta (whitespace included): "Hel" + "lo" must
            # rejoin as "Hello", not "Hel lo".
            state.buffer_text += suffix
        complete, state.buffer_text = _partition_sentences(state.buffer_text)
        if not complete and _buffer_units(state.buffer_text) >= _MAX_BUFFER_WORDS:
            # Safety valve for recognizers that skip punctuation: keep the
            # live view moving instead of buffering the whole meeting.
            complete, state.buffer_text = [state.buffer_text.strip()], ""
        if force and state.buffer_text:
            complete = complete + [state.buffer_text.strip()]
            state.buffer_text = ""
        if complete:
            start = state.last_segment_end
            origin_ms = state.buffer_origin_ms
            if origin_ms is None:
                origin_ms = state.voiced_start_ms
            if origin_ms is not None and origin_ms > 0:
                # Start the line at the speech onset of the run that produced
                # it, not at the previous segment's end: after a long silence
                # the stale end would sort the line far above the drawer's
                # live bottom.
                start = max(
                    start,
                    (state.timeline_start or 0.0) + origin_ms / 1000.0,
                )
            raw_end = (state.timeline_start or 0.0) + input_ms / 1000.0
            if state.last_voiced_end_ms > 0:
                # ``input_ms`` is where the recognizer's input pointer had
                # reached when it finally reported the text, which can be far
                # ahead of (or at finalize, the whole end of) the audio the
                # text was actually spoken at. Speech cannot extend past the
                # last voiced audio that was fed, so clamp to it.
                speech_end = (
                    (state.timeline_start or 0.0)
                    + state.last_voiced_end_ms / 1000.0
                    + _COMMIT_TAIL_PAD_S
                )
                raw_end = min(raw_end, speech_end)
            end = max(start, raw_end)
            total_chars = sum(len(chunk) for chunk in complete) or 1
            for chunk in complete:
                seg_end = start + (end - start) * len(chunk) / total_chars
                segment = Segment(start, seg_end, chunk, speaker=stream_id)
                self._segments.append(segment)
                state.pending_committed.append(segment)
                state.last_segment_end = seg_end
                start = seg_end
            state.flushed_once = True
            self._segments.sort(key=lambda item: (item.start, item.end))
        now = self.clock()
        live_tail = state.buffer_text + unstable
        if force or now - self._last_emit[stream_id] >= 0.25:
            self._last_emit[stream_id] = now
            if (
                force
                or state.pending_committed
                or live_tail != self._last_tail.get(stream_id)
            ):
                self._last_tail[stream_id] = live_tail
                # Native recognizers may move text from ``tentative`` to
                # ``committed`` before the coordinator has a sentence boundary.
                # Keep that buffered prefix in the gray live line *alongside* the
                # current tentative suffix.  Sending only ``unstable`` makes the
                # already-spoken prefix disappear for one or more updates; it
                # reappears later when the coordinator finally emits its durable
                # Segment.  The prefix remains replaceable here and is never
                # appended to transcript history until the normal flush path
                # below creates a Segment.
                self.emit({
                "generation": self.generation,
                "stream": stream_id,
                "committed": [
                    {
                        "start": item.start,
                        "end": item.end,
                        "speaker": item.speaker,
                        "text": item.text,
                    }
                    for item in state.pending_committed
                ],
                "unstable": (
                    {
                        "start": state.last_segment_end,
                        "speaker": stream_id,
                        "text": live_tail,
                    }
                    if live_tail
                    else None
                ),
            })
            state.pending_committed.clear()

    def finalize(self) -> list[Segment]:
        with self._lock:
            if not self._active:
                return list(self._segments)
            try:
                for stream_id, state in self._states.items():
                    if state.pending.size:
                        result = self.client.feed(stream_id, state.pending)
                        state.pending = np.zeros(0, dtype=np.int16)
                        # Not forced: the residual batch and the finalize
                        # result routinely complete the same closing word
                        # ("hello wor" + "ld."). Flushing them separately
                        # split the word across two segments and left the
                        # second zero-duration (both ends clamp to the same
                        # last-voiced cap). Buffer this partial result; the
                        # finalize flush below emits it as one line.
                        self._apply_result(stream_id, result)
                    result = self.client.finalize(stream_id)
                    self._apply_result(stream_id, result, force=True)
            finally:
                try:
                    self.client.unload_model()
                finally:
                    self._active = False
            self._segments.sort(key=lambda item: (item.start, item.end))
            return list(self._segments)

    def abort(self) -> None:
        with self._lock:
            if not self._active:
                return
            try:
                self.client.unload_model()
            finally:
                self._active = False
