"""Two-channel coordinator for transcribe.cpp cache-aware streaming."""
from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

import numpy as np

from audio.preprocess import resample_linear
from config import MODEL_SAMPLE_RATE
from live_runtime_client import LiveRuntimeClient, LiveRuntimeWorkerError
from transcribe.types import Segment

BATCH_MS = 320
BATCH_SAMPLES = MODEL_SAMPLE_RATE * BATCH_MS // 1000
# R=0 makes the native encoder run every 80 ms, overscheduling small GPU/CPU
# jobs across two channels. The trained R=13 mode uses 1120-ms encoder steps
# with 1040 ms lookahead, reducing encoder dispatch overhead.
LIVE_CONTEXT_RIGHT = 13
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
# made the me channel visibly lag behind them. A deeper pause also flushes
# an already-committed short buffer. Native terminal words still need the
# live gate's decoder finalization below; silence alone never commits them.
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
# Conservative live silence-gate floor (RAW PCM16, opt-in live only): −60 dBFS
# with a 4x peak guard. Deliberately far below ``_VOICE_RMS`` (which stays
# the pause/onset detector when the gate is off): quiet speech must always
# reopen the gate, while digital silence and very low room tone stay gated
# so a silent channel pays no native inference until it speaks.
_LIVE_GATE_FLOOR_RMS = 32768.0 * (10.0 ** (-60.0 / 20.0))
_LIVE_GATE_PEAK = _LIVE_GATE_FLOOR_RMS * 4.0
# Quiet batches retained as pre-roll (2 x 320 ms = 640 ms) and the minimum
# trailing quiet fed after every speech batch (6 x 320 ms = 1920 ms).
_LIVE_GATE_PREROLL_BATCHES = 2
_LIVE_GATE_TRAILING_BATCHES = 6
# One shared read-only batch of digital silence: capture gaps advance the
# gated cursor in whole batches and keep these as pre-roll (never mutated).
_SILENT_BATCH = np.zeros(BATCH_SAMPLES, dtype=np.int16)
_SILENT_BATCH.setflags(write=False)


def _is_live_gate_quiet(batch: np.ndarray) -> bool:
    """Whether a 16 kHz PCM16 batch is quiet enough to gate (live only)."""
    if batch.size == 0:
        return True
    flat = np.asarray(batch, dtype=np.float32).reshape(-1)
    if flat.size == 0:
        return True
    rms = float(np.sqrt(np.mean(flat ** 2)))
    if rms > _LIVE_GATE_FLOOR_RMS:
        return False
    peak = float(np.max(np.abs(flat))) if flat.size else 0.0
    return peak <= _LIVE_GATE_PEAK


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
    fed_ms: float = 0.0
    # Cumulative *loud* audio fed so far, and the value it had when the
    # recognizer last produced text. Their difference is "how much loud sound
    # got no words": speech the model could not read, but just as well music,
    # ringing or noise. It goes to the log and is never shown as lag.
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
    # --- opt-in live silence gate (default off for offline replay) --------
    # Original captured/processed cursor in ms (advances for every consumed
    # batch, including skipped quiet). ``fed_ms`` stays the compressed native
    # input counter (advances only for batches actually fed). Their difference
    # is the total skipped quiet; ``fed_orig_starts``/``fed_durations`` map
    # every fed batch back onto the true session timeline.
    orig_ms: float = 0.0
    gate_open: bool = False
    trailing_quiet_batches: int = 0
    preroll: list[tuple[np.ndarray, float]] = field(default_factory=list)
    fed_orig_starts: list[float] = field(default_factory=list)
    fed_durations: list[float] = field(default_factory=list)
    native_input_base_ms: float = 0.0
    native_text_prefix: str = ""
    decoder_finalized: bool = False
    quiet_unchanged_updates: int = 0
    # Original position where the current turn began, at the end of a real
    # pause: every word said before it has its line.
    settled_ms: float = 0.0


class StreamingCoordinator:
    """Own one model and two independent ``me`` / ``them`` stream states."""

    def __init__(
        self,
        client: LiveRuntimeClient,
        emit: Callable[[dict], None],
        *,
        generation: int,
        clock: Callable[[], float] = time.monotonic,
        enable_live_gate: bool = False,
    ) -> None:
        self.client = client
        self.emit = emit
        self.generation = generation
        self.clock = clock
        # Offline replay retains its continuous decoder. Only the live
        # worker opts into skipping quiet and finalizing individual turns.
        self._live_gate = bool(enable_live_gate)
        self._language_locale: str | None = None
        self._context_right = 0
        self._started_at = clock()
        self._states = {"me": _StreamState(), "them": _StreamState()}
        self._segments: list[Segment] = []
        self._lock = threading.RLock()
        self._active = False
        # Longest run of loud sound without words, over both streams.
        self._wordless_peak_ms = 0.0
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

    def lag_seconds(
        self, *, elapsed: float | None = None,
        capture_ends: dict[str, float] | None = None,
    ) -> float:
        """Captured audio the recognizer has not processed yet.

        The recognizer runs synchronously inside ``feed``: when a batch
        returns, its text covers the audio handed over so far. The text is
        behind by everything *captured but not yet fed* — on a slow CPU each
        synchronous feed takes longer than the audio it consumes, the drain
        loop falls behind the capture clock, and the text for a batch arrives
        when that audio is already tens of seconds old. That distance is
        ``capture end - processed position``, and a micro partial update
        cannot zero it.

        Loud sound that got no words is processed audio, not lag: counting it
        made music or ringing read as half a minute of delay (BUG-123). The
        log has it apart, as ``wordless_peak_seconds``.

        ``elapsed`` is the recording clock in seconds (pause-excluded, the
        session's own timeline). Live callers also pass each stream's newest
        captured chunk end in ``capture_ends``: WASAPI can stop delivering
        chunks while output is idle, so its compact capture cursor freezes
        and must not be compared with an advancing session clock. The cursor
        is capped at ``elapsed`` to retain pause semantics. Callers without
        capture cursors keep the injected recording-clock fallback.
        The worst *started* stream
        wins: a call is only as live as its slower channel, a never-started
        channel contributes nothing, and quiet audio consumed by the live
        gate advances the processed cursor honestly so skipping silence never
        fabricates lag.
        """
        if elapsed is None:
            elapsed = self.clock() - self._started_at
        worst = 0.0
        with self._lock:
            for channel, state in self._states.items():
                if state.timeline_start is None:
                    # Never-started channels (no audio consumed yet) are not
                    # behind; the old max(fed edges) hid a lagging THEM behind
                    # a caught-up ME, so each started channel is measured on
                    # its own capture-clock backlog.
                    continue
                processed_s = (state.timeline_start or 0.0) + state.orig_ms / 1000.0
                captured_s = elapsed
                if capture_ends is not None:
                    captured_s = min(elapsed, capture_ends.get(channel, elapsed))
                backlog_s = max(0.0, captured_s - processed_s)
                pending_s = state.pending.size / MODEL_SAMPLE_RATE
                # ``pending`` is already inside the backlog gap; the max keeps
                # unfed audio visible even if a caller passes a skewed clock.
                # In-flight native audio (already removed from ``pending``
                # but still inside the synchronous ``feed`` call) cannot be
                # observed here — the same lock guards both — so it is never
                # counted as already processed: ``orig_ms``/``fed_ms`` advance
                # only around the actual native call (see ``feed``).
                worst = max(worst, backlog_s, pending_s)
        return worst

    def progress(self) -> dict[str, tuple[float, float]]:
        """``{channel: (processed, settled)}``, in seconds of the recording.

        ``processed`` is the sound the recognizer has seen. Up to ``settled``
        all of it is in finished lines: a real pause closed the decoder's turn,
        and nothing was said until there. In between there may be words that
        have no line yet. A channel that got no sound is not listed.
        """
        with self._lock:
            result = {}
            for channel, state in self._states.items():
                if state.timeline_start is None:
                    continue
                open_turn = state.gate_open or not self._live_gate
                settled_ms = state.settled_ms if open_turn else state.orig_ms
                result[channel] = (
                    state.timeline_start + state.orig_ms / 1000.0,
                    state.timeline_start + settled_ms / 1000.0,
                )
            return result

    def open_lines(self) -> list[Segment]:
        """The words on screen that have no finished line yet, a line a channel.

        For a Stop that does not wait for the recognizer: what the reader has
        already seen is kept. Only the newest word can still be cut short.
        """
        with self._lock:
            lines = []
            for channel, state in self._states.items():
                text = (state.buffer_text + state.unstable_text).strip()
                if not text:
                    continue
                origin_ms = state.run_voiced_start_ms
                if state.buffer_text.strip():
                    origin_ms = state.buffer_origin_ms
                base = state.timeline_start or 0.0
                start = max(state.last_segment_end, base + (origin_ms or 0.0) / 1000.0)
                end = max(start, base + state.last_voiced_end_ms / 1000.0)
                lines.append(Segment(start, end, text, speaker=channel))
            return lines

    @property
    def wordless_peak_seconds(self) -> float:
        """The longest run of loud sound the recognizer gave no words for."""
        return self._wordless_peak_ms / 1000.0

    def start(
        self, model_path, *, backend: str, language: str, context_right: int = 0
    ) -> None:
        locale = LANGUAGE_LOCALES.get(language)
        if locale is None:
            raise ValueError(f"unsupported streaming language: {language}")
        self._language_locale = locale
        self._context_right = context_right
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

    def _map_fed_to_orig(self, state: _StreamState, input_ms: int) -> float:
        """Map a native (compressed) ``input_ms`` back onto the true timeline.

        When the live gate is off the mapping is the identity (every batch
        is fed, so ``orig`` == ``fed``). When it is on, each fed batch
        remembers the original captured offset it came from; skipped quiet
        never enters the table, so arbitrarily long gaps stay collapsed in
        the native counter but land on true session time here. Never counts
        pre-roll twice: replayed batches map to the offsets they were first
        retained at, not to a second copy.
        """
        if not self._live_gate:
            return float(max(0, input_ms))
        if not state.fed_orig_starts:
            return 0.0
        target = max(0, int(input_ms))
        # Current native input is the common case. Resolve it in constant
        # time instead of rebuilding the complete meeting's feed table.
        if target >= state.fed_ms:
            return float(state.fed_orig_starts[-1]) + float(state.fed_durations[-1])
        # The native pointer is monotonic and almost always the current total,
        # so search backwards: the common case resolves in one step even for
        # hour-long tables.
        cumulative = 0.0
        totals: list[float] = []
        for duration in state.fed_durations:
            cumulative += float(duration)
            totals.append(cumulative)
        for index in range(len(totals) - 1, -1, -1):
            start_fed = totals[index] - float(state.fed_durations[index])
            if target >= start_fed:
                offset = target - start_fed
                return float(state.fed_orig_starts[index]) + offset
        return float(state.fed_orig_starts[0])

    def _note_voiced_batch(
        self, state: _StreamState, orig_start_ms: float, duration_ms: float,
        *, is_voiced: bool, loud: bool,
    ) -> None:
        """Update onset/pause/loudness bookkeeping for one fed batch.

        Positions are always true-timeline (original) offsets: when the gate
        is off ``orig`` == ``fed`` so this is byte-identical to the old
        ``fed_ms``-based bookkeeping. When the gate is on, ``is_voiced`` uses
        the conservative live floor (not ``_VOICE_RMS``) so quiet speech that
        reopened the gate still owns its onset and its last-voiced cap.
        ``loud`` retains the stronger speech threshold: low-level room noise
        may deserve inference without being evidence of missing words.
        Retained quiet pre-roll is never voiced, so it never becomes backlog.
        """
        if is_voiced:
            if state.voiced_start_ms is None:
                state.voiced_start_ms = float(orig_start_ms)
            if (
                state.run_voiced_start_ms is None
                or state.silence_ms >= _PAUSE_MS
            ):
                state.run_voiced_start_ms = float(orig_start_ms)
            state.silence_ms = 0.0
            state.pause_flush_done = False
            state.last_voiced_end_ms = float(orig_start_ms) + float(duration_ms)
            if loud:
                state.voiced_ms += float(duration_ms)
        else:
            state.silence_ms += float(duration_ms)

    def _maybe_pause_flush(self, stream_id: str, result: dict) -> None:
        state = self._states[stream_id]
        units = _buffer_units(state.buffer_text)
        if (
            state.silence_ms >= _PAUSE_MS
            and state.buffer_text
            and units
            and not state.pause_flush_done
            and (
                units >= _MIN_PAUSE_WORDS
                or state.silence_ms >= _PAUSE_DEEP_MS
            )
        ):
            state.pause_flush_done = True
            fallback_ms = int(result.get("input_ms") or 0) or int(state.fed_ms)
            self._apply_result(
                stream_id,
                {
                    "committed": state.committed_text,
                    "unstable": state.unstable_text,
                    "input_ms": fallback_ms,
                },
                force=True,
            )

    def _feed_native_batch(
        self,
        stream_id: str,
        state: _StreamState,
        batch: np.ndarray,
        orig_start_ms: float,
        *,
        is_voiced: bool,
        advance_original: bool = True,
        pause_flush: bool = True,
    ) -> None:
        # Only a returned native call has processed this audio. Keeping the
        # counters behind an in-flight call also makes reentrant diagnostics
        # honest; the coordinator lock alone cannot provide that guarantee.
        previous_text = (state.committed_text, state.unstable_text)
        result = self._native_result(state, self.client.feed(stream_id, batch))
        duration_ms = batch.size * 1000.0 / MODEL_SAMPLE_RATE
        loud = is_voiced
        if self._live_gate and is_voiced:
            # The conservative gate floor preserves quiet speech, but cannot
            # distinguish it from room tone.
            rms = float(np.sqrt(np.mean(batch.astype(np.float32) ** 2)))
            loud = rms >= _VOICE_RMS
        self._note_voiced_batch(
            state, orig_start_ms, duration_ms, is_voiced=is_voiced, loud=loud,
        )
        state.fed_ms += duration_ms
        if self._live_gate:
            state.fed_orig_starts.append(float(orig_start_ms))
            state.fed_durations.append(duration_ms)
        if advance_original:
            state.orig_ms = float(orig_start_ms) + duration_ms
        self._apply_result(stream_id, result)
        self._wordless_peak_ms = max(
            self._wordless_peak_ms, state.voiced_ms - state.text_voiced_ms,
        )
        if pause_flush:
            self._maybe_pause_flush(stream_id, result)
        if self._live_gate:
            if not is_voiced and previous_text == (
                state.committed_text, state.unstable_text,
            ):
                state.quiet_unchanged_updates += 1
            else:
                state.quiet_unchanged_updates = 0

    def _native_result(self, state: _StreamState, result: dict) -> dict:
        if not self._live_gate:
            return result
        return {
            **result,
            "committed": state.native_text_prefix + str(result.get("committed") or ""),
            "input_ms": state.native_input_base_ms + float(result.get("input_ms") or 0),
        }

    def _reopen_decoder(self, stream_id: str, state: _StreamState) -> None:
        if state.decoder_finalized:
            self.client.begin(
                stream_id, self._language_locale,
                context_right=self._context_right or None,
            )
            state.decoder_finalized = False
            state.quiet_unchanged_updates = 0

    def _finish_decoder_turn(self, stream_id: str, state: _StreamState) -> None:
        # The installed runtime only commits a word when a later whitespace
        # boundary appears. Its final word can remain tentative forever even
        # across quiet feeds. Finalize the actual decoder after a deep pause
        # and agreeing hypotheses instead of inventing a local commitment.
        result = self._native_result(state, self.client.finalize(stream_id))
        self._apply_result(stream_id, result, force=True)
        prefix = state.committed_text
        if prefix and not prefix[-1].isspace():
            prefix += " "
        state.native_text_prefix = prefix
        state.native_input_base_ms = state.fed_ms
        state.decoder_finalized = True
        state.gate_open = False
        state.quiet_unchanged_updates = 0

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
            self._consume_pending(stream_id, state)

    def feed_gap(self, stream_id: str, seconds: float) -> None:
        """Advance one stream over audio the capture never delivered.

        Capture re-anchors a stream after lost audio (idle loopback, dropped
        input buffers) and leaves the missing span as a gap between chunks.
        Positions here are counted from consumed audio, so without this the
        gap would vanish and every later line would land that much too early.
        The gap is processed as digital silence through the normal batch
        path — it ends an utterance and finalizes the decoder exactly like
        real quiet — but while the live gate is closed whole quiet batches
        only advance the cursor, so a long gap costs no inference and no
        large allocation. A stream that has not been fed yet has no cursor
        to move; its first ``feed`` anchors it at the real start instead.
        """
        if stream_id not in self._states:
            raise ValueError("stream_id must be me or them")
        remaining = int(round(max(0.0, float(seconds)) * MODEL_SAMPLE_RATE))
        if remaining <= 0:
            return
        with self._lock:
            if not self._active:
                return
            state = self._states[stream_id]
            if state.timeline_start is None:
                return
            while remaining > 0:
                if (
                    self._live_gate
                    and not state.gate_open
                    and state.pending.size == 0
                    and remaining >= BATCH_SAMPLES
                ):
                    # Same result as feeding these zero batches one by one
                    # with the gate closed: the cursor advances and only the
                    # newest batches stay as pre-roll.
                    whole = remaining // BATCH_SAMPLES
                    first_start = float(state.orig_ms)
                    state.orig_ms += whole * float(BATCH_MS)
                    kept = min(whole, _LIVE_GATE_PREROLL_BATCHES)
                    state.preroll.extend(
                        (_SILENT_BATCH, first_start + (whole - kept + i) * float(BATCH_MS))
                        for i in range(kept)
                    )
                    del state.preroll[:-_LIVE_GATE_PREROLL_BATCHES]
                    remaining -= whole * BATCH_SAMPLES
                    continue
                take = min(remaining, BATCH_SAMPLES - state.pending.size)
                state.pending = np.concatenate(
                    (state.pending, np.zeros(take, dtype=np.int16))
                )
                remaining -= take
                self._consume_pending(stream_id, state)
                if (
                    self._live_gate
                    and state.gate_open
                    and state.trailing_quiet_batches
                    >= 2 * _LIVE_GATE_TRAILING_BATCHES
                ):
                    # Real quiet closes the turn once the decoder stops
                    # changing; a minutes-long gap must not keep paying
                    # inference while it waits for that, so close it here.
                    self._finish_decoder_turn(stream_id, state)

    def _consume_pending(self, stream_id: str, state: _StreamState) -> None:
        """Process every whole batch buffered in ``state.pending``."""
        while state.pending.size >= BATCH_SAMPLES:
            batch = state.pending[:BATCH_SAMPLES]
            state.pending = state.pending[BATCH_SAMPLES:]
            if not self._live_gate:
                orig_start = float(state.orig_ms)
                rms = float(
                    np.sqrt(np.mean(batch.astype(np.float32) ** 2))
                )
                self._feed_native_batch(
                    stream_id, state, batch, orig_start,
                    is_voiced=rms >= _VOICE_RMS,
                )
                continue
            # --- opt-in live gate ------------------------------------
            # Conservative RAW floor: quiet needs both low RMS and low
            # peak; anything above either reopens the gate (occasional mic
            # speech and quiet speech below the old _VOICE_RMS still get
            # through, while digital silence never pays inference).
            is_quiet = _is_live_gate_quiet(batch)
            orig_start = float(state.orig_ms)
            if not state.gate_open:
                if is_quiet:
                    # Closed: retain bounded pre-roll, advance the honest
                    # original cursor, never touch the native stream.
                    state.orig_ms += float(BATCH_MS)
                    state.preroll.append((batch.copy(), orig_start))
                    if len(state.preroll) > _LIVE_GATE_PREROLL_BATCHES:
                        del state.preroll[0]
                    continue
                # Speech while closed: open and replay the retained quiet
                # in original order before the speech itself.
                self._reopen_decoder(stream_id, state)
                state.settled_ms = orig_start
                state.gate_open = True
                state.trailing_quiet_batches = 0
                for pr_batch, pr_orig in list(state.preroll):
                    self._feed_native_batch(
                        stream_id, state, pr_batch, float(pr_orig),
                        is_voiced=False, advance_original=False,
                    )
                state.preroll.clear()
            # Gate is open here (was open, or just opened above).
            if is_quiet:
                self._feed_native_batch(
                    stream_id, state, batch, orig_start, is_voiced=False,
                )
                state.trailing_quiet_batches += 1
                if (
                    state.trailing_quiet_batches >= _LIVE_GATE_TRAILING_BATCHES
                    and state.quiet_unchanged_updates >= 3
                ):
                    self._finish_decoder_turn(stream_id, state)
                continue
            # Speech while open: always fed; trailing quiet restarts.
            self._feed_native_batch(
                stream_id, state, batch, orig_start, is_voiced=True,
            )
            state.trailing_quiet_batches = 0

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
            # The recognizer answered for everything loud it has been fed.
            state.text_voiced_ms = state.voiced_ms
        input_ms = max(0, int(result.get("input_ms") or 0))
        if self._live_gate:
            # Native ``input_ms`` counts compressed fed audio; segments must
            # land on the true session timeline (original captured positions
            # for every actual feed, replayed pre-roll, residual, finalize).
            input_ms = int(round(self._map_fed_to_orig(state, input_ms)))
        if suffix:
            if not state.buffer_text.strip():
                if self._live_gate:
                    # A delayed stable suffix can arrive after a prior pause
                    # flush. It must get its own flush opportunity, otherwise
                    # an unresolved tail keeps the gate open indefinitely.
                    state.pause_flush_done = False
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

    def _finalize_stream_gated(self, stream_id: str, state: _StreamState) -> None:
        """Stop-time drain for one gated stream (lock already held).

        Never drops voiced audio: a residual partial containing speech (or a
        non-empty committed/unstable tail that still needs its stable-prefix
        flush) is always fed, with retained pre-roll replayed first in
        original order. A completely quiet stream finalizes empty without
        decoding its retained noise. Skipped quiet advances the honest
        original cursor but never enters the fed→orig table, so onsets and
        last-voiced caps stay on the true session timeline.
        """
        residual = state.pending
        residual_ms = (
            float(residual.size) * 1000.0 / float(MODEL_SAMPLE_RATE)
            if residual.size
            else 0.0
        )
        if residual.size:
            is_quiet_residual = _is_live_gate_quiet(residual)
            needs_text = bool(
                state.buffer_text.strip() or state.unstable_text.strip()
            )
            if not is_quiet_residual or needs_text:
                if not is_quiet_residual:
                    self._reopen_decoder(stream_id, state)
                    for pr_batch, pr_orig in state.preroll:
                        self._feed_native_batch(
                            stream_id, state, pr_batch, float(pr_orig),
                            is_voiced=False, advance_original=False,
                            pause_flush=False,
                        )
                state.preroll.clear()
                state.pending = np.zeros(0, dtype=np.int16)
                # Keep the residual and finalize result together so a native
                # closing word split across them still becomes one line.
                self._feed_native_batch(
                    stream_id, state, residual, float(state.orig_ms),
                    is_voiced=not is_quiet_residual, pause_flush=False,
                )
            else:
                state.orig_ms += float(residual_ms)
                state.pending = np.zeros(0, dtype=np.int16)
        state.preroll.clear()
        if state.decoder_finalized:
            return
        result = self._native_result(state, self.client.finalize(stream_id))
        self._apply_result(stream_id, result, force=True)

    def finalize(self) -> list[Segment]:
        with self._lock:
            if not self._active:
                return list(self._segments)
            try:
                for stream_id, state in self._states.items():
                    if self._live_gate:
                        self._finalize_stream_gated(stream_id, state)
                        continue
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
