"""Long-lived transcription engine cache (live transcription foundation).

The existing ``transcribe.pipeline._create_engine`` builds a fresh
``WhisperXEngine`` / ``GroqEngine`` on every call. That is fine for one-shot
post-stop transcription (you pay the model load once and unwind), but for
live transcription we feed the engine a new ~60 s window every minute. A
fresh WhisperX instance per chunk would reload the model on every iteration
(several seconds on an RTX 3050) and ruin the streaming latency budget.

This module owns a process-wide cache keyed by ``(engine_key, model)`` so
that:
  - the first live chunk warms the model,
  - every subsequent chunk reuses the hot instance,
  - ordinary post-stop transcription can opt-in to the same cache so users
    who retry a transcript don't pay the reload either.

The cache is intentionally module-level (not a class attribute on ``WebApi``)
because the engines are stateless from the caller's perspective and there is
no reason to tie their lifetime to one ``WebApi`` instance.
"""
from __future__ import annotations

import contextlib
import gc
import logging
import threading
from typing import Optional

log = logging.getLogger(__name__)

# Keyed by (engine_key, engine_model_or_empty). Engines are not thread-safe
# to construct or invoke simultaneously. The cache lock guards construction;
# an operation lock per engine serializes whole live/final calls without
# blocking the pywebview bridge thread.
_engine_cache: dict[tuple[str, str], object] = {}
_operation_locks: dict[int, tuple[object, threading.RLock]] = {}
_cache_lock = threading.Lock()


def get_engine(
    engine_key: str,
    engine_model: Optional[str] = None,
) -> object:
    """Return a cached engine for the given key, creating it on first use.

    The construction is delegated to ``transcribe.pipeline._create_engine`` so
    there is exactly one place that knows how engines map to classes. Cache
    misses are serialized; cache hits are lock-free.
    """
    cache_key = (engine_key, engine_model or "")
    cached = _engine_cache.get(cache_key)
    if cached is not None:
        return cached

    with _cache_lock:
        # Re-check inside the lock: another thread may have warmed the entry
        # while we were waiting.
        cached = _engine_cache.get(cache_key)
        if cached is not None:
            return cached

        # Imported lazily to avoid a circular import at module load time
        # (pipeline imports this module for the helper, conceptually).
        from transcribe.pipeline import _create_engine

        engine = _create_engine(engine_key, engine_model)
        _engine_cache[cache_key] = engine
        log.info("engine_pool: warmed %s/%s -> %r", engine_key, engine_model or "<default>", engine)
        return engine


@contextlib.contextmanager
def engine_operation(engine: object):
    """Serialize a complete logical operation on one cached engine.

    A live Call window transcribes both channels under one lease, and the
    post-stop full-source pass obtains the same lease. This prevents a Stop that
    short-grace-leaves a slow live worker from issuing concurrent CTranslate2
    inference or duplicate Groq requests on the shared engine.
    """
    key = id(engine)
    with _cache_lock:
        entry = _operation_locks.get(key)
        if entry is None or entry[0] is not engine:
            entry = (engine, threading.RLock())
            _operation_locks[key] = entry
        lock = entry[1]
    with lock:
        yield


def clear_engine_cache() -> None:
    """Drop all cached engines.

    Used by tests to isolate cases and by the GUI shutdown path if we ever
    need to reclaim VRAM explicitly. Existing references returned earlier
    remain valid; only future ``get_engine`` calls will rebuild.
    """
    with _cache_lock:
        _engine_cache.clear()
        _operation_locks.clear()


def has_cached(engine_key: str) -> bool:
    """Whether any model of this engine is currently resident in the pool."""
    with _cache_lock:
        return any(key[0] == engine_key for key in _engine_cache)


def release_local_engines() -> int:
    """Drop cached local engines and hand their device memory back.

    The pool keeps a warmed WhisperX engine for the whole session, and CUDA
    holds on to the memory it allocated for it. An engine that does not use
    that model — most visibly the Nemotron live runtime, which resolves its
    own ``auto`` backend — can then be pushed off the GPU by the residency it
    never asked for. Dropping the entry, terminating the persistent worker
    that actually owns the model in a frozen install, and clearing the
    allocator cache gives the device back. Returns the number of engines
    released.

    Only ``local`` entries are touched: Groq and the live runtime do not share
    this pool, and a later Whisper pass rebuilds on demand through the same
    ``get_engine`` path. Returns the number of engines released; a running
    external worker counts as one, because its model is what actually holds
    the device memory.
    """
    with _cache_lock:
        keys = [key for key in _engine_cache if key[0] == "local"]
        dropped = [_engine_cache.pop(key) for key in keys]
        # The comprehension keeps its loop variable out of this frame: a
        # leftover ``engine`` name would keep the last dropped object alive
        # through the reclaim.
        for lock_key in [id(engine) for engine in dropped]:
            _operation_locks.pop(lock_key, None)
    external = _release_external_local_runtime(dropped)
    if not dropped and not external:
        return 0
    count = len(dropped) + external
    # Reclaim only after the references are gone: gc.collect() cannot collect
    # objects ``dropped`` still points at, and empty_cache() cannot return
    # allocations that were never released.
    del dropped
    _reclaim_device_memory()
    return count


def _release_external_local_runtime(engines: list[object]) -> int:
    """Stop the frozen build's persistent Local Runtime worker.

    Under ``use_external_runtime()`` the pooled entry is a thin proxy; the
    WhisperX model lives in a long-lived subprocess. Dropping the proxy and
    calling ``torch.cuda.empty_cache()`` in this process frees nothing there,
    so the worker must be stopped — exactly what the diarization cleanup
    already does. Keyed on worker residency rather than on a pooled entry: a
    deleted model or a one-off improve pass can leave the worker resident with
    an empty pool, and that VRAM competes with the live runtime too. The stop
    is deferred when a request is in flight so an engine switch on the bridge
    thread never waits out a multi-minute model load. Returns 1 when a running
    worker was asked to stop, else 0. Best-effort: failures are logged and a
    configuration change still completes.
    """
    try:
        from runtime_manager import use_external_runtime

        if not use_external_runtime():
            return 0
    except Exception:  # noqa: BLE001
        return 0
    try:
        from local_runtime_client import (
            get_runtime_client,
            shutdown_runtime_client_soon,
        )

        running = bool(get_runtime_client().process_running())
    except Exception:  # noqa: BLE001
        log.warning(
            "engine_pool: could not inspect the external Local Runtime",
            exc_info=True,
        )
        return 0
    if not running:
        return 0
    try:
        shutdown_runtime_client_soon()
    except Exception:  # noqa: BLE001
        log.warning(
            "engine_pool: could not release the external Local Runtime",
            exc_info=True,
        )
        return 0
    for engine in engines:
        mark_released = getattr(engine, "runtime_released", None)
        if callable(mark_released):
            mark_released()
    return 1


def _reclaim_device_memory() -> None:
    """Best-effort device-memory reclaim after engines are dropped.

    Dropping the Python reference is not enough on its own: CUDA keeps its
    allocator cache, so the memory is still held. Every step is best-effort —
    the frozen CPU build ships without torch, and no failure here may break a
    configuration change.
    """
    gc.collect()
    try:
        import torch
    except Exception:  # noqa: BLE001
        return
    try:
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:  # noqa: BLE001
        log.debug("engine_pool: device memory reclaim failed", exc_info=True)
