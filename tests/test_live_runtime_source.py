from __future__ import annotations

from pathlib import Path

import config


ROOT = Path(__file__).resolve().parents[1]
TARGET_COMMIT = "63a44d9239d610b3908e8a66b384924cd4a77217"


def test_native_runtime_pins_upstream_and_implements_protocol():
    cmake = (ROOT / "live-runtime" / "CMakeLists.txt").read_text(encoding="utf-8")
    source = (ROOT / "live-runtime" / "src" / "main.cpp").read_text(encoding="utf-8")

    assert TARGET_COMMIT in cmake
    assert "${transcribe_cpp_SOURCE_DIR}/include" in cmake
    for method in ("hello", "load_model", "begin", "feed", "finalize", "shutdown"):
        assert f'"{method}"' in source
    assert "transcribe_stream_get_text" in source
    assert "text.full_text" in source
    assert "kStableHypothesisCount" in source
    assert "transcribe_session_init" in source
    assert "kMaxLineBytes" in source


def test_build_script_runtime_version_matches_python_contract():
    script = (ROOT / "tools" / "build_live_runtime.ps1").read_text(encoding="utf-8")
    assert config.LIVE_RUNTIME_VERSION in script
    assert TARGET_COMMIT in script


def test_native_runtime_supports_offline_context_and_delayload():
    source = (ROOT / "live-runtime" / "src" / "main.cpp").read_text(encoding="utf-8")
    cmake = (ROOT / "live-runtime" / "CMakeLists.txt").read_text(encoding="utf-8")

    assert '"context_right"' in source
    assert "att_context_right" in source
    for value in ("0", "3", "6", "13"):
        assert f"== {value}" in source
    assert "/DELAYLOAD:vulkan-1.dll" in cmake
    assert "delayimp" in cmake


def test_native_runtime_exposes_offline_decode():
    source = (ROOT / "live-runtime" / "src" / "main.cpp").read_text(encoding="utf-8")

    for method in ("offline_begin", "offline_feed", "offline_run"):
        assert f'"{method}"' in source
    assert "transcribe_run(" in source
    assert "transcribe_full_text" in source
    assert "transcribe_n_segments" in source
    assert "transcribe_get_segment" in source
    assert '"offline"' in source  # hello capability
    assert "kMaxOfflineSamples" in source


def test_live_runtime_version_is_livefix3():
    assert config.LIVE_RUNTIME_VERSION == (
        "transcribe-cpp-0.2.3-63a44d9-protocol-1-livefix3"
    )
