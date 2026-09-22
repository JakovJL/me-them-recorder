"""Tests for the single-instance guard (one process per writable data root)."""
from __future__ import annotations

import ctypes
import os
import threading

import pytest

import single_instance

pytestmark = pytest.mark.skipif(
    os.name != "nt", reason="the guard uses Windows kernel objects"
)


def test_names_are_stable_per_root_and_differ_across_roots(tmp_path):
    mutex_a, event_a = single_instance.names_for(tmp_path)
    mutex_b, event_b = single_instance.names_for(tmp_path)
    assert (mutex_a, event_a) == (mutex_b, event_b)
    assert mutex_a.startswith("Local\\MeThemRecorder-Instance-")
    assert event_a.startswith("Local\\MeThemRecorder-Activate-")

    mutex_c, _ = single_instance.names_for(tmp_path / "other-root")
    assert mutex_c != mutex_a


def test_acquire_claims_the_root_and_release_reclaims_it(tmp_path):
    first = single_instance.acquire(tmp_path)
    assert first is not None
    assert first.primary

    # A second acquire against the same root must refuse (this is the
    # "another instance already runs" path the host turns into an exit).
    assert single_instance.acquire(tmp_path) is None

    first.release()
    reclaimed = single_instance.acquire(tmp_path)
    assert reclaimed is not None
    reclaimed.release()


def test_waiter_fires_when_another_instance_pokes_the_event(tmp_path):
    guard = single_instance.acquire(tmp_path)
    assert guard is not None

    fired = threading.Event()
    guard.start_waiter(fired.set)

    # Simulate exactly what a refused second launch does: open the named
    # activation event and set it.
    _, event_name = single_instance.names_for(tmp_path)
    kernel32 = ctypes.windll.kernel32
    event = kernel32.OpenEventW(0x0002, False, event_name)
    assert event
    kernel32.SetEvent(ctypes.c_void_p(event))
    kernel32.CloseHandle(ctypes.c_void_p(event))

    assert fired.wait(timeout=2)
    guard.release()


def test_different_roots_never_contend(tmp_path):
    # Parallel copies (smoke tests, ME_THEM_DATA_DIR sandboxes, a dev run
    # beside an installed build) use different roots and must coexist.
    first = single_instance.acquire(tmp_path / "root-a")
    second = single_instance.acquire(tmp_path / "root-b")
    assert first is not None and second is not None
    first.release()
    second.release()
