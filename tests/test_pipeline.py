from __future__ import annotations

from pathlib import Path

from transcribe import pipeline
from transcribe.params import default_params
from transcribe.types import Segment


def test_call_reuses_one_engine_for_both_channels(monkeypatch):
    class FakeEngine:
        def __init__(self):
            self.calls = []

        def transcribe(self, path, params, progress=None):
            self.calls.append(path)
            if progress is not None:
                progress(1, 2)
            return [Segment(0.0, 1.0, path.stem)]

    engine = FakeEngine()
    created = []
    progress_events = []

    def create(engine_key, engine_model):
        created.append((engine_key, engine_model))
        return engine

    monkeypatch.setattr(pipeline, "_create_engine", create)
    result = pipeline.transcribe_call(
        Path("me.wav"), Path("them.wav"), "local", default_params("en"),
        progress=lambda done, total: progress_events.append((done, total)),
        engine_model="medium",
    )

    assert created == [("local", "medium")]
    assert engine.calls == [Path("me.wav"), Path("them.wav")]
    assert [segment.speaker for segment in result] == ["me", "them"]
    assert progress_events == [(1, 1002), (1001, 2002)]

    injected = FakeEngine()
    pipeline.transcribe_call(
        Path("me-2.wav"), Path("them-2.wav"), "local", default_params("en"),
        engine_model="medium", engine=injected,
    )
    assert created == [("local", "medium")]
    assert injected.calls == [Path("me-2.wav"), Path("them-2.wav")]


def test_room_uses_injected_prewarmed_local_engine():
    class FakeEngine:
        def __init__(self):
            self.calls = []

        def align_and_diarize(self, path, params, progress=None, max_speakers=None):
            self.calls.append((path, max_speakers))
            return [Segment(0.0, 1.0, "room", speaker="SPEAKER_00")]

    engine = FakeEngine()

    result = pipeline.transcribe_room(
        Path("room.wav"),
        "local",
        default_params("en"),
        max_speakers=3,
        engine_model="medium",
        engine=engine,
    )

    assert engine.calls == [(Path("room.wav"), 3)]
    assert result[0].speaker == "SPEAKER_00"
