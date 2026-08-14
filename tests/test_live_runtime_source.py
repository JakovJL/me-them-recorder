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
