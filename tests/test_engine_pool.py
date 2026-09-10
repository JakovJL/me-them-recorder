"""Engine-pool residency helpers.

A warmed WhisperX engine holds device memory for the whole session. The pool
grew two small readers so the live path can report that residency and the engine
switch can give it back.
"""
from __future__ import annotations

import gc
import sys
import threading
import weakref
from types import SimpleNamespace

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


def test_release_reclaims_after_dropping_references(monkeypatch):
    """The reclaim runs only once the pool let go of the dropped engines.

    ``torch.cuda.empty_cache()`` returns only memory whose allocations were
    already released, so a reclaim invoked while the ``dropped`` list still
    holds the only references cannot do what its docstring promises.
    """
    class _Engine:
        pass

    _reset()
    engine = _Engine()
    ref = weakref.ref(engine)
    engine_pool._engine_cache[("local", "small")] = engine
    del engine
    seen: list[bool] = []

    def reclaim():
        gc.collect()
        seen.append(ref() is None)

    monkeypatch.setattr(engine_pool, "_reclaim_device_memory", reclaim)
    try:
        assert engine_pool.release_local_engines() == 1

        assert seen == [True]
    finally:
        _reset()


def test_release_terminates_external_local_runtime(monkeypatch):
    """The frozen app keeps the model in a persistent worker, not in the pool.

    Dropping the proxy and clearing the app-process allocator frees nothing
    there; the worker must be stopped like the diarization path already does,
    or the device memory the switch promised to return is still held (and the
    user was told otherwise). The stop must not wait out an in-flight request
    (a cold load holds the client lock for minutes), hence the *soon* variant.
    """
    import runtime_manager

    _reset()
    monkeypatch.setattr(engine_pool, "_reclaim_device_memory", lambda: None)
    monkeypatch.setattr(runtime_manager, "use_external_runtime", lambda: True)
    monkeypatch.setattr(
        "local_runtime_client.get_runtime_client",
        lambda: SimpleNamespace(process_running=lambda: True),
    )
    shutdowns: list[bool] = []
    monkeypatch.setattr(
        "local_runtime_client.shutdown_runtime_client_soon",
        lambda: shutdowns.append(True),
    )
    marked: list[bool] = []
    engine = SimpleNamespace(runtime_released=lambda: marked.append(True))
    engine_pool._engine_cache[("local", "small")] = engine
    try:
        # One pooled engine plus the resident worker it lives in.
        assert engine_pool.release_local_engines() == 2

        assert shutdowns == [True]
        assert marked == [True]
    finally:
        _reset()


def test_release_terminates_a_resident_worker_with_an_empty_pool(monkeypatch):
    """A deleted model empties the pool while the worker still holds VRAM.

    ``model_manager.delete_model`` clears the pool without touching the worker,
    and a one-off improve pass starts the worker without pooling a proxy. A
    switch away from local must still stop it, so the shutdown keys on worker
    residency, not on "did this call pop a pool entry".
    """
    import runtime_manager

    _reset()
    monkeypatch.setattr(engine_pool, "_reclaim_device_memory", lambda: None)
    monkeypatch.setattr(runtime_manager, "use_external_runtime", lambda: True)
    monkeypatch.setattr(
        "local_runtime_client.get_runtime_client",
        lambda: SimpleNamespace(process_running=lambda: True),
    )
    shutdowns: list[bool] = []
    monkeypatch.setattr(
        "local_runtime_client.shutdown_runtime_client_soon",
        lambda: shutdowns.append(True),
    )
    try:
        assert engine_pool.release_local_engines() == 1

        assert shutdowns == [True]
    finally:
        _reset()


def test_release_keeps_an_in_process_engine_worker(monkeypatch):
    """Source runs own the engine in-process; there is no worker to terminate."""
    import runtime_manager

    _reset()
    monkeypatch.setattr(engine_pool, "_reclaim_device_memory", lambda: None)
    monkeypatch.setattr(runtime_manager, "use_external_runtime", lambda: False)
    shutdowns: list[bool] = []
    monkeypatch.setattr(
        "local_runtime_client.shutdown_runtime_client_soon",
        lambda: shutdowns.append(True),
    )
    engine_pool._engine_cache[("local", "small")] = object()
    try:
        assert engine_pool.release_local_engines() == 1

        assert shutdowns == []
    finally:
        _reset()


def test_reclaim_tolerates_a_missing_torch(monkeypatch):
    # The frozen CPU build ships without torch; a reclaim attempt there must be
    # a no-op rather than an exception during a configuration change.
    monkeypatch.setitem(sys.modules, "torch", None)

    engine_pool._reclaim_device_memory()
