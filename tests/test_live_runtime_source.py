from __future__ import annotations

from pathlib import Path

import config


ROOT = Path(__file__).resolve().parents[1]


def test_native_runtime_pins_upstream_and_implements_protocol():
    cmake = (ROOT / "live-runtime" / "CMakeLists.txt").read_text(encoding="utf-8")
    source = (ROOT / "live-runtime" / "src" / "main.cpp").read_text(encoding="utf-8")

    assert "856d7c10a1a864b900e066b7c9801edf373f5148" in cmake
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


def test_native_runtime_supports_offline_context_and_delayload():
    source = (ROOT / "live-runtime" / "src" / "main.cpp").read_text(encoding="utf-8")
    cmake = (ROOT / "live-runtime" / "CMakeLists.txt").read_text(encoding="utf-8")

    # begin() must accept an optional right-context parameter validated
    # against the values Nemotron 3.5 was trained for.
    assert '"context_right"' in source
    assert "att_context_right" in source
    for value in ("0", "3", "6", "13"):
        assert f"== {value}" in source
    # The loader must be delayloaded so loader-less machines still start
    # and fall back to the strict CPU backend.
    assert "/DELAYLOAD:vulkan-1.dll" in cmake
    assert "delayimp" in cmake


def test_live_runtime_version_is_livefix2():
    assert config.LIVE_RUNTIME_VERSION == (
        "transcribe-cpp-0.2.0-856d7c1-protocol-1-livefix2"
    )
