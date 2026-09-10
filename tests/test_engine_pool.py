"""Engine-pool residency helpers.

A warmed WhisperX engine holds device memory for the whole session. The pool
grew two small readers so the live path can report that residency and the engine
switch can give it back.
"""
from __future__ import annotations

import sys
import threading

from transcribe import engine_pool


def _reset() -> None:
    engine_pool.clear_engine_cache()


def test_has_cached_reports_per_engine_residency():
    _reset()
    try:
        assert engine_pool.has_cached("local") is False

        engine_pool._engine_cache[("local", "small")] = object()
        engine_pool._engine_cache[("groq", "")] = object()

        assert engine_pool.has_cached("local") is True
        assert engine_pool.has_cached("groq") is True
        assert engine_pool.has_cached("nemotron") is False
    finally:
        _reset()


def test_release_local_engines_drops_only_local(monkeypatch):
    _reset()
    monkeypatch.setattr(engine_pool, "_reclaim_device_memory", lambda: None)
    local = object()
    groq = object()
    engine_pool._engine_cache[("local", "small")] = local
    engine_pool._engine_cache[("groq", "")] = groq
    engine_pool._operation_locks[id(local)] = (local, threading.RLock())
    engine_pool._operation_locks[id(groq)] = (groq, threading.RLock())
    try:
        assert engine_pool.release_local_engines() == 1

        assert engine_pool.has_cached("local") is False
        assert engine_pool.has_cached("groq") is True
        assert id(local) not in engine_pool._operation_locks
        assert id(groq) in engine_pool._operation_locks
    finally:
        _reset()


def test_release_local_engines_without_residency_is_a_noop(monkeypatch):
    _reset()
    calls = []
    monkeypatch.setattr(
        engine_pool, "_reclaim_device_memory", lambda: calls.append(True)
    )

    assert engine_pool.release_local_engines() == 0

    assert calls == [], "no engine was dropped, so nothing to reclaim"


def test_reclaim_tolerates_a_missing_torch(monkeypatch):
    # The frozen CPU build ships without torch; a reclaim attempt there must be
    # a no-op rather than an exception during a configuration change.
    monkeypatch.setitem(sys.modules, "torch", None)

    engine_pool._reclaim_device_memory()
