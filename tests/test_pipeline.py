from __future__ import annotations

from pathlib import Path

import pytest

from transcribe import pipeline
from transcribe.params import default_params
from transcribe.types import Segment


def test_call_reuses_one_engine_for_both_channels(monkeypatch):
    class FakeEngine:
        def __init__(self):
            self.calls = []

        def transcribe(self, path, params, progress=None, stage=None):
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


def test_call_forwards_stage_to_engine(monkeypatch):
    """A cold engine's loading_model phase flows through transcribe_call.

    The pipeline announces the transcribing phase before each channel; the
    engine reports loading_model while the cold model loads and transcribing
    again once it is in memory. A warmed engine (second channel) stays silent
    on the load label.
    """
    class FakeEngine:
        def __init__(self):
            self.loaded = False

        def transcribe(self, path, params, progress=None, stage=None):
            if not self.loaded:
                self.loaded = True
                if stage is not None:
                    stage("loading_model")
            if stage is not None:
                stage("transcribing")
            return [Segment(0.0, 1.0, path.stem)]

    stages: list[str] = []
    pipeline.transcribe_call(
        Path("me.wav"), Path("them.wav"), "local", default_params("en"),
        stage=stages.append, engine=FakeEngine(),
    )

    assert stages == [
        "transcribing",  # pipeline: phase 0 (mic)
        "loading_model", "transcribing",  # cold engine loads once
        "transcribing",  # pipeline: phase 1 (system audio)
        "transcribing",  # warm engine: no load label
    ], stages


def test_online_transcribes_mic_and_diarizes_system_channel(monkeypatch):
    class FakeEngine:
        def __init__(self):
            self.calls = []

        def transcribe(self, path, params, progress=None, stage=None):
            self.calls.append(path)
            return [Segment(0.0, 1.0, path.stem)]

    engine = FakeEngine()
    captured = {}

    def fake_room(path, engine_key, params, progress, max_speakers, shared, **kwargs):
        captured.update(
            path=path,
            engine_key=engine_key,
            max_speakers=max_speakers,
            engine=shared,
        )
        return [Segment(1.0, 2.0, "remote", speaker="SPEAKER_00")]

    monkeypatch.setattr(pipeline, "_room_segments", fake_room)
    result = pipeline.transcribe_online(
        Path("me.wav"),
        Path("them.wav"),
        "groq",
        default_params("en"),
        max_speakers=10,
        engine=engine,
    )

    assert engine.calls == [Path("me.wav")]
    assert captured == {
        "path": Path("them.wav"),
        "engine_key": "groq",
        "max_speakers": 10,
        "engine": engine,
    }
    assert [(segment.text, segment.speaker) for segment in result] == [
        ("me", "me"),
        ("remote", "SPEAKER_00"),
    ]


def test_online_diarization_failure_keeps_remote_text_as_them(monkeypatch):
    class FakeEngine:
        def transcribe(self, path, params, progress=None, stage=None):
            return [Segment(0.0, 1.0, "me")]

    def fail_room(*_args, **_kwargs):
        raise pipeline.DiarizationFailure(
            "worker failed",
            [Segment(1.0, 2.0, "remote")],
        )

    monkeypatch.setattr(pipeline, "_room_segments", fail_room)
    with pytest.raises(pipeline.DiarizationFailure) as failure:
        pipeline.transcribe_online(
            Path("me.wav"),
            Path("them.wav"),
            "local",
            default_params("en"),
            engine=FakeEngine(),
        )

    assert [(segment.text, segment.speaker) for segment in failure.value.segments] == [
        ("me", "me"),
        ("remote", "them"),
    ]


def test_online_no_remote_boundaries_falls_back_to_them(monkeypatch):
    class FakeEngine:
        def transcribe(self, path, params, progress=None, stage=None):
            return [Segment(0.0, 1.0, "me")]

    monkeypatch.setattr(
        pipeline,
        "_room_segments",
        lambda *_args, **_kwargs: [
            Segment(1.0, 2.0, "remote", speaker="unknown"),
        ],
    )
    result = pipeline.transcribe_online(
        Path("me.wav"),
        Path("them.wav"),
        "local",
        default_params("en"),
        engine=FakeEngine(),
    )

    assert [(segment.text, segment.speaker) for segment in result] == [
        ("me", "me"),
        ("remote", "them"),
    ]


def test_room_uses_injected_or_created_local_engine(monkeypatch):
    class FakeEngine:
        def __init__(self):
            self.calls = []
            self.transcribe_calls = []

        def align_and_diarize(self, path, params, progress=None, max_speakers=None, stage=None):
            self.calls.append((path, max_speakers))
            return [Segment(0.0, 1.0, "room", speaker="SPEAKER_00")]

        def transcribe(self, path, params, progress=None, stage=None):
            self.transcribe_calls.append(path)
            return [Segment(0.0, 1.0, "runtime room")]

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

    created = FakeEngine()
    monkeypatch.setattr(pipeline, "_create_engine", lambda *_: created)
    pipeline.transcribe_room(
        Path("room-created.wav"),
        "local",
        default_params("en"),
        max_speakers=2,
        engine_model="medium",
    )
    assert created.calls == [(Path("room-created.wav"), 2)]

    import local_runtime_client
    import runtime_manager
    from diarize.merge import SpeakerTurn

    monkeypatch.setattr(runtime_manager, "use_external_runtime", lambda: True)
    runtime_hints = {}
    monkeypatch.setattr(
        local_runtime_client,
        "runtime_diarize",
        lambda path, **kwargs: (
            runtime_hints.update(kwargs)
            or [SpeakerTurn(0.0, 1.0, "SPEAKER_01")]
        ),
    )
    runtime_engine = FakeEngine()
    runtime_result = pipeline.transcribe_room(
        Path("room-runtime.wav"),
        "local",
        default_params("en"),
        max_speakers=2,
        engine=runtime_engine,
    )
    assert runtime_engine.transcribe_calls == [Path("room-runtime.wav")]
    assert runtime_hints["max_speakers"] == 2
    assert runtime_result[0].speaker == "SPEAKER_01"

    monkeypatch.setattr(
        local_runtime_client,
        "runtime_diarize",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            local_runtime_client.LocalRuntimeWorkerError("worker failed")
        ),
    )
    monkeypatch.setattr(
        pipeline,
        "_run_engine",
        lambda *_args, **_kwargs: [Segment(0.0, 1.0, "groq")],
    )

    with pytest.raises(pipeline.DiarizationFailure) as failure:
        pipeline.transcribe_room(
            Path("room-groq.wav"), "groq", default_params("en")
        )
    assert [segment.text for segment in failure.value.segments] == ["groq"]
