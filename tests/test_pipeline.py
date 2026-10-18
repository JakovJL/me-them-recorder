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


def test_online_bounds_auxiliary_gpu_models_to_one_operation(monkeypatch):
    events = []

    class FakeEngine:
        def release_auxiliary_models(self):
            events.append("release")

        def transcribe(self, path, params, progress=None, stage=None):
            events.append("transcribe")
            return [Segment(0.0, 1.0, "me")]

    def fake_room(*_args, **_kwargs):
        events.append("diarize")
        return [Segment(1.0, 2.0, "remote", speaker="SPEAKER_00")]

    monkeypatch.setattr(pipeline, "_room_segments", fake_room)
    pipeline.transcribe_online(
        Path("me.wav"),
        Path("them.wav"),
        "local",
        default_params("en"),
        engine=FakeEngine(),
    )

    assert events == ["release", "transcribe", "diarize", "release"]


def test_online_releases_auxiliary_gpu_models_after_cuda_failure():
    releases = []

    class FailingEngine:
        def release_auxiliary_models(self):
            releases.append(True)

        def transcribe(self, path, params, progress=None, stage=None):
            raise RuntimeError("CUDA failed with error out of memory")

    with pytest.raises(RuntimeError, match="out of memory"):
        pipeline.transcribe_online(
            Path("me.wav"),
            Path("them.wav"),
            "local",
            default_params("en"),
            engine=FailingEngine(),
        )

    assert releases == [True, True]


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
    runtime_shutdowns = []
    monkeypatch.setattr(
        local_runtime_client,
        "shutdown_runtime_client",
        lambda: runtime_shutdowns.append(True),
    )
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
    assert runtime_shutdowns == [True]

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
    assert runtime_shutdowns == [True, True]


def test_room_fused_stage_is_owned_by_the_engine():
    """The pipeline must not label a fused pass as diarizing before the engine
    has even started transcribing: the engine emits the stage itself once ASR
    and alignment are done."""
    stages = []

    class FakeEngine:
        def release_auxiliary_models(self):
            pass

        def align_and_diarize(self, path, params, progress=None, max_speakers=None, stage=None):
            return [Segment(0.0, 1.0, "room", speaker="SPEAKER_00")]

    pipeline.transcribe_room(
        Path("room.wav"),
        "local",
        default_params("en"),
        engine=FakeEngine(),
        stage=stages.append,
    )

    assert stages == []


def _write_audio(path: Path, samples) -> Path:
    import numpy as np
    import soundfile as sf

    sf.write(str(path), np.asarray(samples, dtype=np.float32), 16_000)
    return path


def test_track_has_speech_classifies_quiet_tracks_as_silent(tmp_path):
    """Near-silent tracks (the incident mic channel) must be skipped."""
    import numpy as np

    silent = _write_audio(
        tmp_path / "silent.wav", np.zeros(16_000 * 30, dtype=np.float32)
    )
    assert pipeline.track_has_speech(silent) is False

    rng = np.random.default_rng(0)
    room_tone = _write_audio(
        tmp_path / "room-tone.wav", rng.normal(0, 0.002, 16_000 * 30)
    )
    assert pipeline.track_has_speech(room_tone) is False

    t = np.arange(16_000 * 30) / 16_000.0
    speech = _write_audio(
        tmp_path / "speech.wav", 0.05 * np.sin(2 * np.pi * 220 * t)
    )
    assert pipeline.track_has_speech(speech) is True

    # Capture health accepts speech down to -50 dBFS.  A quiet but usable
    # voice around -45 dBFS must reach Whisper too instead of being silently
    # dropped by a stricter prefilter.
    quiet_speech = _write_audio(
        tmp_path / "quiet-speech.wav", 0.008 * np.sin(2 * np.pi * 220 * t)
    )
    assert pipeline.track_has_speech(quiet_speech) is True

    # A track that is mostly silence but contains a few seconds of real
    # speech is kept: the absolute floor protects short utterances.
    mix = np.zeros(16_000 * 60, dtype=np.float32)
    mix[10_000:15_000] = 0.05 * np.sin(2 * np.pi * 220 * (np.arange(5_000) / 16_000.0))
    assert pipeline.track_has_speech(_write_audio(tmp_path / "mix.wav", mix)) is True

    # Do not trim away a final partial window: a short closing reply can be
    # the only speech on an otherwise silent channel.
    tail = np.zeros(16_000 * 2 + 8_000, dtype=np.float32)
    tail[-8_000:] = 0.05 * np.sin(2 * np.pi * 220 * (np.arange(8_000) / 16_000.0))
    assert pipeline.track_has_speech(_write_audio(tmp_path / "tail.wav", tail)) is True


def test_track_has_speech_fails_open_and_admits_short_tracks(monkeypatch, tmp_path):
    """The coarse preflight must not swallow a track it cannot read: the
    engine has to surface the real decode error. A sub-second track is left
    to the ASR decision, while an empty decode is an honest silence."""
    import numpy as np

    assert pipeline.track_has_speech(tmp_path / "missing.wav") is True

    short = _write_audio(tmp_path / "short.wav", np.zeros(8_000, dtype=np.float32))
    assert pipeline.track_has_speech(short) is True

    monkeypatch.setattr(
        "audio.io.load_audio_mono",
        lambda path, normalize=False: np.zeros(0, dtype=np.float32),
    )
    assert pipeline.track_has_speech(short) is False


def test_call_skips_silent_track_but_transcribes_the_other(tmp_path):
    """Improve must not invent "Obrigado."-style lines for a silent mic."""
    import numpy as np

    silent = _write_audio(tmp_path / "me.wav", np.zeros(16_000 * 5, dtype=np.float32))
    t = np.arange(16_000 * 5) / 16_000.0
    loud = _write_audio(
        tmp_path / "them.wav", 0.1 * np.sin(2 * np.pi * 440 * t)
    )

    class FakeEngine:
        def __init__(self):
            self.calls = []

        def transcribe(self, path, params, progress=None, stage=None):
            self.calls.append(path)
            return [Segment(0.0, 1.0, path.stem)]

    engine = FakeEngine()
    result = pipeline.transcribe_call(
        silent, loud, "local", default_params("en"), engine=engine,
    )

    assert engine.calls == [loud]
    assert [segment.speaker for segment in result] == ["them"]


def test_online_skips_silent_mic_track(monkeypatch, tmp_path):
    import numpy as np

    silent = _write_audio(tmp_path / "me.wav", np.zeros(16_000 * 5, dtype=np.float32))
    t = np.arange(16_000 * 5) / 16_000.0
    loud = _write_audio(
        tmp_path / "them.wav", 0.1 * np.sin(2 * np.pi * 440 * t)
    )

    class FakeEngine:
        def __init__(self):
            self.calls = []

        def transcribe(self, path, params, progress=None, stage=None):
            self.calls.append(path)
            return [Segment(0.0, 1.0, path.stem)]

    captured = {}

    def fake_room(path, engine_key, params, progress, max_speakers, shared, **kwargs):
        captured["path"] = path
        return [Segment(0.0, 1.0, "remote", speaker="SPEAKER_00")]

    monkeypatch.setattr(pipeline, "_room_segments", fake_room)
    result = pipeline.transcribe_online(
        silent, loud, "groq", default_params("en"), engine=FakeEngine(),
    )

    assert captured["path"] == loud
    assert [segment.speaker for segment in result] == ["SPEAKER_00"]


def test_online_skips_silent_system_track(monkeypatch, tmp_path):
    """Online mode must not hallucinate remote speakers from digital silence."""
    import numpy as np

    t = np.arange(16_000 * 5) / 16_000.0
    loud = _write_audio(
        tmp_path / "me.wav", 0.1 * np.sin(2 * np.pi * 440 * t)
    )
    silent = _write_audio(
        tmp_path / "them.wav", np.zeros(16_000 * 5, dtype=np.float32)
    )

    class FakeEngine:
        def transcribe(self, path, params, progress=None, stage=None):
            return [Segment(0.0, 1.0, path.stem)]

    def unexpected_room(*_args, **_kwargs):
        raise AssertionError("silent system audio must not enter ASR/diarization")

    monkeypatch.setattr(pipeline, "_room_segments", unexpected_room)
    result = pipeline.transcribe_online(
        loud, silent, "local", default_params("en"), engine=FakeEngine(),
    )

    assert [(segment.speaker, segment.text) for segment in result] == [
        ("me", "me")
    ]


def test_create_engine_native_returns_native_offline_engine():
    from transcribe.native_engine import NativeOfflineEngine
    from transcribe.pipeline import _create_engine

    engine = _create_engine("native", "parakeet-tdt-0.6b-v2-Q8_0")
    assert isinstance(engine, NativeOfflineEngine)
    assert engine.model_id == "parakeet-tdt-0.6b-v2-Q8_0"


def test_create_engine_native_defaults_to_the_catalog_default():
    from live_model_manager import DEFAULT_NATIVE_MODEL
    from transcribe.pipeline import _create_engine

    engine = _create_engine("native")
    assert engine.model_id == DEFAULT_NATIVE_MODEL


def test_probe_cloud_accepts_native_engine():
    from transcribe.fallback import probe_cloud

    assert probe_cloud("native").ok is True


def test_probe_cloud_groq_requires_key(monkeypatch):
    from transcribe.fallback import probe_cloud

    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    probe = probe_cloud("groq")
    assert probe.ok is False
    assert probe.message == {"key": "error.groqKeyMissing", "params": {}}


def test_probe_cloud_groq_region_blocked(monkeypatch):
    from transcribe import fallback

    monkeypatch.setenv("GROQ_API_KEY", "test")
    monkeypatch.setattr(fallback, "_http_probe", lambda key: 403)
    probe = fallback.probe_cloud("groq")
    assert probe.ok is False
    assert probe.message == {"key": "error.cloudRegionBlocked", "params": {}}


def test_probe_cloud_groq_bad_key(monkeypatch):
    from transcribe import fallback

    monkeypatch.setenv("GROQ_API_KEY", "test")
    monkeypatch.setattr(fallback, "_http_probe", lambda key: 401)
    probe = fallback.probe_cloud("groq")
    assert probe.ok is False
    assert probe.message == {"key": "error.cloudKeyRejected", "params": {}}


def test_probe_cloud_groq_ok_on_200(monkeypatch):
    from transcribe import fallback

    monkeypatch.setenv("GROQ_API_KEY", "test")
    monkeypatch.setattr(fallback, "_http_probe", lambda key: 200)
    assert fallback.probe_cloud("groq").ok is True


def test_probe_cloud_groq_transient_5xx_does_not_block(monkeypatch):
    from transcribe import fallback

    monkeypatch.setenv("GROQ_API_KEY", "test")
    monkeypatch.setattr(fallback, "_http_probe", lambda key: 503)
    assert fallback.probe_cloud("groq").ok is True


def test_probe_cloud_groq_connection_error(monkeypatch):
    from transcribe import fallback

    monkeypatch.setenv("GROQ_API_KEY", "test")

    def _down(key):
        raise OSError("no route to host")

    monkeypatch.setattr(fallback, "_http_probe", _down)
    probe = fallback.probe_cloud("groq")
    assert probe.ok is False
    assert probe.message == {"key": "error.cloudUnreachable", "params": {}}


# --- final-pass fragment merging ---------------------------------------------
# The final pass inherits Whisper's native segmentation (often a fragment per
# 2-4 s); the live/quick transcript flushes at sentence boundaries. The merge
# step restores sentence-level lines so the improved transcript reads like the
# quick one the user already accepted.


def test_merge_fragments_joins_mid_sentence_fragments():
    segments = [
        Segment(0.0, 2.0, "Ну ладно,", speaker="them"),
        Segment(2.1, 3.5, "не важно.", speaker="them"),
    ]

    merged = pipeline.merge_fragments(segments)

    assert len(merged) == 1
    assert merged[0].start == 0.0
    assert merged[0].end == 3.5
    assert merged[0].text == "Ну ладно, не важно."


def test_merge_fragments_joins_across_sentence_ends():
    """A quick 30 s chunk carries several sentences, so punctuation alone
    must not break a line."""
    segments = [
        Segment(0.0, 2.0, "Короче.", speaker="them"),
        Segment(2.0, 3.0, "Так, смотрите.", speaker="them"),
    ]

    merged = pipeline.merge_fragments(segments)

    assert len(merged) == 1
    assert merged[0].text == "Короче. Так, смотрите."


def test_merge_fragments_breaks_at_pause():
    segments = [
        Segment(0.0, 2.0, "Первая часть", speaker="them"),
        Segment(2.9, 4.0, "вторая часть", speaker="them"),
    ]

    assert len(pipeline.merge_fragments(segments)) == 2


def test_merge_fragments_never_crosses_speakers():
    segments = [
        Segment(0.0, 2.0, "Моя реплика", speaker="me"),
        Segment(2.1, 4.0, "Их реплика", speaker="them"),
    ]

    assert len(pipeline.merge_fragments(segments)) == 2


def test_merge_fragments_caps_at_thirty_seconds():
    segments = [
        Segment(index * 10.0, index * 10.0 + 9.9, f"часть {index}", speaker="them")
        for index in range(4)
    ]

    merged = pipeline.merge_fragments(segments)

    assert [round(segment.end - segment.start, 1) for segment in merged] == [29.9, 9.9]
    assert merged[0].text == "часть 0 часть 1 часть 2"
    assert merged[1].text == "часть 3"


def test_merge_fragments_confidence_is_duration_weighted():
    segments = [
        Segment(0.0, 1.0, "короткая", speaker="them", confidence=0.2),
        Segment(1.0, 3.0, "длинная", speaker="them", confidence=0.8),
    ]

    merged = pipeline.merge_fragments(segments)

    assert len(merged) == 1
    assert merged[0].confidence == pytest.approx((0.2 * 1 + 0.8 * 2) / 3)


def test_merge_fragments_does_not_mutate_input():
    first = Segment(0.0, 2.0, "фрагмент", speaker="them")
    second = Segment(2.1, 3.0, "продолжение", speaker="them")

    pipeline.merge_fragments([first, second])

    assert first.text == "фрагмент"
    assert first.end == 2.0
    assert second.text == "продолжение"


def test_call_final_pass_merges_engine_fragments():
    class FakeEngine:
        def transcribe(self, path, params, progress=None, stage=None):
            return [
                Segment(0.0, 1.0, "Раз", speaker=None),
                Segment(1.1, 2.0, "два", speaker=None),
            ]

    result = pipeline.transcribe_call(
        Path("me.wav"), Path("them.wav"), "groq", default_params("en"),
        engine=FakeEngine(),
    )

    assert [(segment.speaker, segment.text) for segment in result] == [
        ("me", "Раз два"),
        ("them", "Раз два"),
    ]
