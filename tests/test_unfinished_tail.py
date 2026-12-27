"""A fast Stop while recognition is behind: the rest of the text follows (BUG-122).

Interview and Ghost stop at once: the live engine is retired and only the lines
it had committed are saved. Recognition that had fallen behind used to lose
everything it had not reached, without a word about it. Now Stop notes where the
text of each channel ends, and the deferred queue recognizes the rest from the
saved audio once nothing else needs the engine.
"""
from __future__ import annotations

import json
import threading
from types import SimpleNamespace

import numpy as np
import pytest

import gui.web_api as web_api
import gui.webapi.deferred_passes as deferred_passes
import output
from gui.web_api import WebApi
from gui.webapi.admission import Action
from gui.webapi.deferred_passes import with_tail
from test_deferred_passes import _ManualThread, _run_started
from test_ghost_recording_stop import _ghost_api, _wait_for
from transcribe.offline import OfflineDecodeError
from transcribe.streaming import BATCH_MS, BATCH_SAMPLES, StreamingCoordinator
from transcribe.types import Segment

STEM = "meeting_nemotron"
BATCH_S = BATCH_MS / 1000.0
LOUD = np.full(BATCH_SAMPLES, 3000, dtype=np.int16)
QUIET = np.zeros(BATCH_SAMPLES, dtype=np.int16)


# ------------------------------------------------- where the text of a channel ends
class _Recognizer:
    """Adds a word for every loud batch; keeps the last one until a pause."""

    def __init__(self) -> None:
        self.words: dict[str, list[str]] = {}
        self.count = 0

    def hello(self): ...
    def load_model(self, _path, _backend): return {}
    def unload_model(self): ...

    def begin(self, stream, _language, context_right=None):
        self.words[stream] = []

    def _view(self, stream, *, final):
        words = self.words[stream]
        done = words if final else words[:-1]
        rest = [] if final else words[-1:]
        return {"committed": "".join(f"{w} " for w in done), "unstable": "".join(rest), "input_ms": 0}

    def feed(self, stream, samples):
        if int(np.abs(samples).max()) >= 300:
            self.count += 1
            self.words[stream].append(f"w{self.count}")
        return self._view(stream, final=False)

    def finalize(self, stream):
        return self._view(stream, final=True)


def _live(tmp_path) -> StreamingCoordinator:
    coordinator = StreamingCoordinator(_Recognizer(), lambda _event: None, generation=1, enable_live_gate=True)
    coordinator.start(tmp_path / "model.gguf", backend="auto", language="ru")
    return coordinator


def _feed(coordinator, channel, *batches, at=0.0):
    for batch in batches:
        coordinator.feed(channel, batch, 16_000, timeline_start=at)


def test_progress_is_empty_before_any_audio(tmp_path):
    assert _live(tmp_path).progress() == {}


def test_a_real_pause_settles_everything_said_before_it(tmp_path):
    live = _live(tmp_path)
    _feed(live, "me", *[LOUD] * 5, *[QUIET] * 12)  # said, and the turn closed
    _feed(live, "me", *[LOUD] * 4)  # words again, still being recognized

    processed, settled = live.progress()["me"]

    assert processed == pytest.approx(21 * BATCH_S)
    assert settled == pytest.approx(17 * BATCH_S), "the pause, not the newest audio"
    before = [line for line in live.segments if line.start < settled]
    assert " ".join(line.text for line in before).split() == ["w1", "w2", "w3", "w4", "w5"]
    assert all(line.end < settled for line in before)


def test_lines_after_the_pause_never_start_before_it(tmp_path):
    live = _live(tmp_path)
    _feed(live, "me", *[LOUD] * 5, *[QUIET] * 12, *[LOUD] * 40)

    _processed, settled = live.progress()["me"]
    late = [line for line in live.segments if "w6" in line.text or "w20" in line.text]

    assert late and all(line.start >= settled - 1e-6 for line in late)


def test_quiet_keeps_settling_and_speech_without_a_pause_does_not(tmp_path):
    live = _live(tmp_path)
    _feed(live, "them", *[QUIET] * 50, at=12.5)
    talk_began = 12.5 + 50 * BATCH_S
    assert live.progress()["them"] == pytest.approx((talk_began, talk_began))

    _feed(live, "them", *[LOUD] * 100, at=12.5)
    processed, settled = live.progress()["them"]
    assert processed == pytest.approx(talk_began + 100 * BATCH_S)
    assert settled == pytest.approx(talk_began), "no pause since: nothing after it is certain"


def test_words_on_screen_become_a_line_of_their_own(tmp_path):
    live = _live(tmp_path)
    _feed(live, "them", *[LOUD] * 5, *[QUIET] * 12, at=2.0)
    assert live.open_lines() == [], "the pause finished the first sentence"

    _feed(live, "them", *[LOUD] * 4, at=2.0)
    (line,) = live.open_lines()

    assert (line.speaker, line.text) == ("them", "w6 w7 w8 w9"), "the newest word is there too"
    assert line.start == pytest.approx(2.0 + 17 * BATCH_S) == pytest.approx(live.progress()["them"][1])
    assert line.end == pytest.approx(2.0 + 21 * BATCH_S)


def test_a_single_tentative_word_is_kept_with_its_place(tmp_path):
    live = _live(tmp_path)
    _feed(live, "me", *[QUIET] * 10, LOUD)
    (line,) = live.open_lines()
    assert line.text == "w1" and line.start == pytest.approx(10 * BATCH_S)


# ------------------------------------------------------------------ joining the texts
def _line(start, end, text, speaker="me", name=None):
    return Segment(start, end, text, speaker=speaker, speaker_name=name)


def test_the_rest_replaces_the_lines_after_the_last_pause():
    saved = [
        _line(0, 2, "a"), _line(1, 3, "b", "them"), _line(10, 12, "c"),
        _line(20.0, 21, "half a sen"), _line(30, 31, "d", "them"),
    ]
    rest = [_line(20.2, 22, "half a sentence"), _line(40, 41, "e"), _line(33, 34, "f", "them")]

    joined = with_tail(saved, rest, {"me": 20.0, "them": 32.0})

    assert [line.text for line in joined] == ["a", "b", "c", "half a sentence", "d", "f", "e"]


def test_a_channel_without_a_rest_is_left_alone():
    saved = [_line(0, 2, "a"), _line(50, 52, "b", "them")]
    assert [line.text for line in with_tail(saved, [_line(8, 9, "c")], {"me": 5.0})] == ["a", "c", "b"]


def test_saved_lines_stay_when_the_second_look_finds_nothing_there():
    saved = [_line(0, 2, "a"), _line(20, 22, "quiet words")]
    # Nothing at all, and nothing in the stretch the saved line covers.
    assert [line.text for line in with_tail(saved, [], {"me": 20.0})] == ["a", "quiet words"]
    assert [line.text for line in with_tail(saved, [_line(60, 61, "later")], {"me": 20.0})] == [
        "a", "quiet words", "later",
    ]


# ------------------------------------------------------------------------------- Stop
def _stream(end):
    return SimpleNamespace(lock=threading.Lock(), chunks=[SimpleNamespace(t_start=0.0, t_end=end)] if end else [])


class _Engine:
    """What Stop asks the retired live engine for."""

    def __init__(self, progress, lines) -> None:
        self.progress = lambda: progress
        self.segments = list(lines)
        self.open = []

    def open_lines(self):
        return self.open


def _interview(monkeypatch, tmp_path, *, progress, captured=600.0, saving=True, lines=None):
    api, paths, retired = _ghost_api(monkeypatch, tmp_path, saving=saving)
    api._live_segments = lines if lines is not None else [
        _line(1.0, 2.0, "the first line", "them"),
        _line(3.0, 5.0, "my answer"),
        _line(231.0, 232.0, "cut in the mid", "them"),
    ]
    api._them_name = "Anna"
    api.session.mic = SimpleNamespace(stream=_stream(captured))
    api.session.loopback = SimpleNamespace(stream=_stream(captured))
    api._streaming_coordinator = None if progress is None else _Engine(progress, api._live_segments)
    api._deferred_kick = lambda: None  # the tests pump the queue by hand
    api._emit_meeting_history = lambda: None
    api.reopened = []
    api.load_meeting = lambda stem, refresh: api.reopened.append(stem) or {"ok": refresh}
    api.engine_runs = []
    api.rest = [_line(230.9, 233.5, "cut in the middle", "them"), _line(590.0, 598.0, "goodbye")]

    def fake_engine(**kwargs):
        api.engine_runs.append(kwargs)
        return [Segment(s.start, s.end, s.text, speaker=s.speaker) for s in api.rest], None

    api._run_pass_engine = fake_engine
    monkeypatch.setattr("audio.io.save_session", lambda *_a, **_k: paths)
    return api


BEHIND = {"me": (240.0, 200.0), "them": (238.0, 230.5)}
BEHIND_RESUME = {"me": 200.0, "them": 230.5}


def _stop(api):
    result = api.stop_recording()
    assert result["ok"], result
    _wait_for(lambda: not api._recording_saves_snapshot())


def _pump(api, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(threading, "Thread", _ManualThread)
        _ManualThread.started = []
        api._deferred_pump()
        _run_started()


def _saved():
    return output.load_saved_meeting(STEM, web_api.OUTPUT_DIR)


def _marked() -> bool:
    return _saved()["transcription"].get("incomplete", False)


def test_a_stop_far_behind_queues_the_rest(monkeypatch, tmp_path):
    api = _interview(monkeypatch, tmp_path, progress=BEHIND)
    _stop(api)

    (row,) = api._deferred_snapshot()
    assert (row["stem"], row["state"], row["cause"]) == (STEM, "queued", "tail")
    assert api._deferred_items()[0]["resume_from"] == BEHIND_RESUME
    assert _marked(), "the text on disk says that its end is missing"
    assert not _saved()["draft"], "what is there stays a usable text"
    assert not api._admit(Action.ANALYZE_TRANSCRIPT).ok, "a summary would miss the end"
    assert api._admit(Action.START_RECORDING).ok


@pytest.mark.parametrize("progress", [
    {"me": (599.4, 590.0), "them": (598.6, 0.0)},  # it kept up
    None,  # nothing measures it: no streaming engine
])
def test_a_stop_that_kept_up_leaves_nothing_to_finish(monkeypatch, tmp_path, progress):
    api = _interview(monkeypatch, tmp_path, progress=progress)
    _stop(api)

    assert api._deferred_snapshot() == []
    assert not _marked()


def test_a_line_recognized_while_stop_runs_is_kept(monkeypatch, tmp_path):
    """Its event is refused (the generation is over), and the place to resume
    from lies behind it: only the engine's own list still has it."""
    api = _interview(monkeypatch, tmp_path, progress=BEHIND)
    published = list(api._live_segments)
    api._streaming_coordinator.segments = [*published, _line(190.0, 195.0, "just in time")]
    _stop(api)
    assert "just in time" in [line.text for line in _saved()["segments"]]

    _pump(api, monkeypatch)
    assert [line.text for line in _saved()["segments"]].count("just in time") == 1


@pytest.mark.parametrize("slow, other", [("me", "them"), ("them", "me")])
def test_one_slow_channel_is_enough_and_only_open_ends_are_resumed(monkeypatch, tmp_path, slow, other):
    progress = {other: (600.0, 600.0), slow: (500.0, 480.0)}
    api = _interview(monkeypatch, tmp_path, progress=progress)
    _stop(api)
    assert api._deferred_items()[0]["resume_from"] == {slow: 480.0}


def test_sound_the_engine_never_reached_is_recognized_from_its_start(monkeypatch, tmp_path):
    api = _interview(monkeypatch, tmp_path, progress={}, captured=9.0, lines=[])
    _stop(api)
    assert api._deferred_items()[0]["resume_from"] == {"me": 0.0, "them": 0.0}
    assert _saved()["draft"], "no text yet"

    api.rest = [_line(1.0, 2.0, "all of it")]
    _pump(api, monkeypatch)

    assert [line.text for line in _saved()["segments"]] == ["all of it"]
    assert not _saved()["draft"] and not _marked()


def test_a_stop_in_mid_sentence_keeps_the_words_on_screen(monkeypatch, tmp_path):
    api = _interview(monkeypatch, tmp_path, progress={"me": (599.4, 590.0), "them": (599.4, 599.4)})
    api._streaming_coordinator.open = [_line(596.0, 599.0, "see you on Tues")]
    _stop(api)

    assert [line.text for line in _saved()["segments"]][-1] == "see you on Tues"
    assert api._deferred_snapshot() == [] and not _marked(), "nothing was left behind"


def test_the_rest_replaces_the_words_that_were_on_screen(monkeypatch, tmp_path):
    api = _interview(monkeypatch, tmp_path, progress=BEHIND)
    api._streaming_coordinator.open = [_line(233.0, 236.0, "and then", "them")]
    api.rest = [_line(230.9, 236.5, "cut in the middle and then it went on", "them")]
    _stop(api)
    assert _saved()["segments"][-1].text == "and then"

    _pump(api, monkeypatch)
    assert _saved()["segments"][-1].text == "cut in the middle and then it went on"
    assert len(_saved()["segments"]) == 3


def test_a_repeated_stop_still_knows_where_the_text_ends(monkeypatch, tmp_path):
    """The device would not close; by the second try the live worker is gone."""
    api = _interview(monkeypatch, tmp_path, progress=BEHIND)
    close = api.session.stop
    api.session.stop = lambda: (_ for _ in ()).throw(OSError("device busy"))
    assert not api.stop_recording()["ok"]
    api._streaming_coordinator = None

    api.session.stop = close
    _stop(api)

    assert api._deferred_items()[0]["resume_from"] == BEHIND_RESUME and _marked()


def test_an_abandoned_stop_never_lends_its_text_to_another_recording(monkeypatch, tmp_path):
    api = _interview(monkeypatch, tmp_path, progress=BEHIND)
    api._streaming_coordinator.segments = [_line(1.0, 2.0, "another conversation")]
    close = api.session.stop
    api.session.stop = lambda: (_ for _ in ()).throw(OSError("device busy"))
    assert not api.stop_recording()["ok"]

    # That recording was discarded; the next one has no streaming engine.
    first = api.session
    api.session = SimpleNamespace(**{**vars(first), "stop": close})
    api._streaming_coordinator = None
    _stop(api)

    assert "another conversation" not in [line.text for line in _saved()["segments"]]
    assert api._deferred_snapshot() == [] and not _marked()


def test_the_page_never_sees_a_short_text_as_final(monkeypatch, tmp_path):
    api = _interview(monkeypatch, tmp_path, progress=BEHIND)
    _stop(api)
    kinds = [event["kind"] for event in api.poll()]
    assert kinds.index("deferred_passes") < kinds.index("done")


def test_a_recording_that_is_not_saved_has_no_rest(monkeypatch, tmp_path):
    api = _interview(monkeypatch, tmp_path, progress=BEHIND, saving=False)
    api._ephemeral_stems = {STEM}
    assert api.stop_recording()["ok"]
    assert api._deferred_snapshot() == []


def test_a_failed_live_engine_still_leaves_a_draft(monkeypatch, tmp_path):
    api = _interview(monkeypatch, tmp_path, progress=BEHIND)
    api._live_failed = True
    _stop(api)
    assert api._deferred_snapshot() == [] and _saved()["draft"]


# --------------------------------------------------------------------------- the pass
def test_the_rest_is_added_to_the_saved_text(monkeypatch, tmp_path):
    api = _interview(monkeypatch, tmp_path, progress=BEHIND)
    _stop(api)
    before = json.loads((web_api.OUTPUT_DIR / f"{STEM}.meta.json").read_text(encoding="utf-8"))
    _pump(api, monkeypatch)

    (run,) = api.engine_runs
    assert run["engine_key"] == "nemotron" and run["engine_model"] == api.settings.live_streaming_model
    assert set(run["wavs"]) == {"me", "them"}
    # A little earlier than the pause ends, so no first sound is cut off.
    assert run["start_at"] == {"me": pytest.approx(199.36), "them": pytest.approx(229.86)}

    saved = _saved()
    assert [(line.speaker, line.text) for line in saved["segments"]] == [
        ("them", "the first line"), ("me", "my answer"),
        ("them", "cut in the middle"), ("me", "goodbye"),
    ]
    assert {line.speaker_name for line in saved["segments"] if line.speaker == "them"} == {"Anna"}
    assert saved["transcription"]["quality"] == "quick", "Improve stays on offer"
    assert "incomplete" not in saved["transcription"] and not saved["draft"]
    after = json.loads((web_api.OUTPUT_DIR / f"{STEM}.meta.json").read_text(encoding="utf-8"))
    assert after["saved_at"] == before["saved_at"], "the meeting keeps its place in history"
    assert api._deferred_snapshot() == [] and api.reopened == [STEM]


def test_the_open_meeting_is_refreshed_in_place(monkeypatch, tmp_path):
    api = _interview(monkeypatch, tmp_path, progress=BEHIND)
    api.load_meeting = WebApi.load_meeting.__get__(api)
    read = output.load_saved_meeting
    monkeypatch.setattr(
        output, "load_saved_meeting",
        lambda stem, out_dir=None: read(stem, out_dir or web_api.OUTPUT_DIR),
    )
    _stop(api)
    api.poll()
    _pump(api, monkeypatch)

    events = {event["kind"]: event["payload"] for event in api.poll()}
    assert events["done"][1][-1]["text"] == "goodbye"
    assert events["done"][3]["refresh"] is True and events["meeting_loaded"]["refresh"] is True

    assert api.load_meeting(STEM)["ok"]  # the reader opens it from History
    events = {event["kind"]: event["payload"] for event in api.poll()}
    assert not events["done"][3]["refresh"] and "refresh" not in events["meeting_loaded"]


def test_the_interview_session_gets_the_same_lines(monkeypatch, tmp_path):
    api = _interview(monkeypatch, tmp_path, progress=BEHIND)
    _stop(api)
    output.write_interview_session(STEM, {
        "profile": {"target": "x"}, "history": [],
        "segments": [{"start": 1.0, "end": 2.0, "text": "the first line", "speaker": "them"}],
    })
    _pump(api, monkeypatch)

    session = output.load_interview_session(STEM, web_api.OUTPUT_DIR)
    assert [item["text"] for item in session["segments"]][-1] == "goodbye"
    assert len(session["segments"]) == 4 and session["profile"] == {"target": "x"}


def test_the_rest_waits_for_the_audio_to_be_saved(monkeypatch, tmp_path):
    api = _interview(monkeypatch, tmp_path, progress=BEHIND)
    release = threading.Event()
    paths = {"me": str(tmp_path / f"{STEM}_me.wav"), "them": str(tmp_path / f"{STEM}_them.wav")}
    monkeypatch.setattr("audio.io.save_session", lambda *_a, **_k: release.wait(3) and paths)
    try:
        assert api.stop_recording()["ok"]
        api._deferred_pump()
        assert api.engine_runs == [] and api._deferred_snapshot()[0]["state"] == "queued"
    finally:
        release.set()
    _wait_for(lambda: not api._recording_saves_snapshot())
    _pump(api, monkeypatch)
    assert len(api.engine_runs) == 1


def test_a_new_recording_goes_first_and_the_rest_follows(monkeypatch, tmp_path):
    api = _interview(monkeypatch, tmp_path, progress=BEHIND)
    monkeypatch.setattr(deferred_passes, "_PREEMPT_JOIN_SECONDS", 0.01)
    _stop(api)
    starts = []

    def interrupted(**kwargs):
        api.engine_runs.append(kwargs)
        if len(api.engine_runs) == 1:
            assert api.start_recording()["ok"]  # while the rest is being recognized
        return [Segment(s.start, s.end, s.text, speaker=s.speaker) for s in api.rest], None

    api._run_pass_engine = interrupted
    api._start_recording = lambda _speakers=None: starts.append(True) or {"ok": True}
    _pump(api, monkeypatch)

    assert starts == [True]
    assert _marked() and len(_saved()["segments"]) == 3, "the interrupted pass wrote nothing"
    assert api._deferred_items()[0]["resume_from"] == BEHIND_RESUME

    _pump(api, monkeypatch)
    assert not _marked() and _saved()["segments"][-1].text == "goodbye"


def test_an_interrupted_pass_is_no_failure(monkeypatch, tmp_path):
    """The cancel reaches the decoder through its progress callback, and the
    decoder wraps whatever that raises: a pass that goes back to the queue
    used to announce that it could not finish the text (BUG-126)."""
    api = _interview(monkeypatch, tmp_path, progress=BEHIND)
    _stop(api)
    del api._run_pass_engine  # the real one, down to the decoder

    def decode(_paths, _model, _language, *, start_at, progress, cancel):
        progress(0.1)
        api.cancel_deferred_pass(STEM)
        try:
            progress(0.2)
        except Exception as exc:
            raise OfflineDecodeError(f"offline decode failed: {exc}") from exc

    monkeypatch.setattr("transcribe.offline.decode_recording", decode)
    _pump(api, monkeypatch)

    assert api._deferred_snapshot() == []
    assert not [event for event in api.poll() if event["kind"] == "warn"]


def test_cancel_keeps_the_text_and_the_mark(monkeypatch, tmp_path):
    api = _interview(monkeypatch, tmp_path, progress=BEHIND)
    _stop(api)
    assert api.cancel_deferred_pass(STEM)["cancelled"]
    _pump(api, monkeypatch)
    assert api.engine_runs == [] and len(_saved()["segments"]) == 3
    assert _marked(), "the page keeps saying that the end is missing"


def test_missing_audio_is_reported_and_keeps_the_text(monkeypatch, tmp_path):
    api = _interview(monkeypatch, tmp_path, progress=BEHIND)
    _stop(api)
    (tmp_path / f"{STEM}_them.wav").unlink()
    _pump(api, monkeypatch)

    warnings = [event["payload"]["key"] for event in api.poll() if event["kind"] == "warn"]
    assert "warn.deferredPassFailed" in warnings
    assert _marked() and len(_saved()["segments"]) == 3


def test_a_glossary_applies_to_the_new_lines(monkeypatch, tmp_path):
    api = _interview(monkeypatch, tmp_path, progress=BEHIND)
    api.settings.glossary_auto_apply = True
    api._meeting_glossary = [{"term": "Kubernetes", "variants": ["cooper netties"]}]
    api.rest = [_line(590.0, 598.0, "we run cooper netties")]
    _stop(api)
    _pump(api, monkeypatch)
    assert _saved()["segments"][-1].text == "we run Kubernetes"


# --------------------------------------------------------------- the mark on the text
def test_the_mark_survives_a_re_save_and_leaves_with_a_full_pass():
    def save(quality, **extra):
        output.save_transcription_metadata(STEM, quality, "streaming", "m", "ru", engine="nemotron", **extra)
        return _saved()["transcription"].get("incomplete", False)

    output.write_both([_line(0, 1, "a")], stem=STEM)
    assert save("quick") is False
    assert save("quick", incomplete=True) is True
    assert save("quick") is True, "a renamed speaker or an applied glossary finishes nothing"
    assert save("quick", incomplete=False) is False
    assert save("quick", incomplete=True) is True
    assert save("improved") is False, "Improve recognized the whole recording"
    assert save("quick") is False


def test_history_rows_carry_the_mark():
    output.write_both([_line(0, 1, "a")], stem=STEM)
    output.save_transcription_metadata(STEM, "quick", "streaming", "m", "ru", incomplete=True)
    (row,) = output.list_saved_meetings()
    assert row["transcription"]["incomplete"] is True
