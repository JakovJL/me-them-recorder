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


def test_live_runtime_version_is_livefix4():
    assert config.LIVE_RUNTIME_VERSION == (
        "transcribe-cpp-0.2.3-63a44d9-protocol-1-livefix4"
    )


def test_native_runtime_pins_explicit_simd_tier():
    # livefix4 exists to ship measured SIMD: the conservative floor alone
    # produced a zero-SIMD binary (measured ~4x slower strict-CPU streaming,
    # docs/testing/2026-10-16-nemotron-performance.md). These flags must stay
    # explicit — never -march/native, never AVX512, and the CPU floor has no
    # runtime dispatch, so the artifact requires an AVX2-capable CPU.
    cmake = (ROOT / "live-runtime" / "CMakeLists.txt").read_text(encoding="utf-8")

    assert "set(TRANSCRIBE_X86_CONSERVATIVE ON CACHE BOOL" in cmake
    for flag in ("GGML_AVX", "GGML_AVX2", "GGML_FMA", "GGML_F16C",
                 "GGML_BMI2", "GGML_SSE42"):
        assert f"set({flag} ON CACHE BOOL" in cmake
    assert "set(GGML_NATIVE ON" not in cmake
    assert "set(GGML_AVX512" not in cmake
