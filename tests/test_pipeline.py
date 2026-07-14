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
            return [Segment(0.0, 1.0, path.stem)]

    engine = FakeEngine()
    created = []

    def create(engine_key, engine_model):
        created.append((engine_key, engine_model))
        return engine

    monkeypatch.setattr(pipeline, "_create_engine", create)
    result = pipeline.transcribe_call(
        Path("me.wav"), Path("them.wav"), "local", default_params("en"),
        engine_model="medium",
    )

    assert created == [("local", "medium")]
    assert engine.calls == [Path("me.wav"), Path("them.wav")]
    assert [segment.speaker for segment in result] == ["me", "them"]
