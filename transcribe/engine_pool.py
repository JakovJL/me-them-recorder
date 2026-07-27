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
