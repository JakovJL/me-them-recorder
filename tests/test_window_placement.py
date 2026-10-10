"""WorkAreaMaximizer: expand to the monitor work area, restore exactly."""
from __future__ import annotations

import ctypes
import os

import pytest

import gui.window_placement as placement

SAVED = (120, 80, 1100, 760)
WORK = (0, 0, 1920, 1040)


def _patch(monkeypatch, *, rect=SAVED, area=WORK, move=True):
    calls = []

    monkeypatch.setattr(placement, "window_rect", lambda hwnd: rect)
    monkeypatch.setattr(placement, "work_area", lambda hwnd: area)

    def fake_move(hwnd, target):
        calls.append((hwnd, target))
        return move if isinstance(move, bool) else move.pop(0)

    monkeypatch.setattr(placement, "move_window", fake_move)
    return calls


def test_enable_saves_the_rect_and_fills_the_work_area(monkeypatch):
    calls = _patch(monkeypatch)
    maximizer = placement.WorkAreaMaximizer(42)

    assert maximizer.active is False
    assert maximizer.set(True) is True
    assert maximizer.active is True
    assert calls == [(42, WORK)]


def test_enable_is_idempotent(monkeypatch):
    calls = _patch(monkeypatch)
    maximizer = placement.WorkAreaMaximizer(42)

    assert maximizer.set(True) is True
    assert maximizer.set(True) is True
    assert calls == [(42, WORK)]


def test_disable_restores_the_saved_rect(monkeypatch):
    calls = _patch(monkeypatch)
    maximizer = placement.WorkAreaMaximizer(42)

    assert maximizer.set(True) is True
    assert maximizer.set(False) is True
    assert maximizer.active is False
    assert calls == [(42, WORK), (42, SAVED)]


def test_disable_when_windowed_is_a_no_op(monkeypatch):
    calls = _patch(monkeypatch)
    maximizer = placement.WorkAreaMaximizer(42)

    assert maximizer.set(False) is True
    assert calls == []


def test_enable_failure_keeps_the_window_windowed(monkeypatch):
    calls = _patch(monkeypatch, move=False)
    maximizer = placement.WorkAreaMaximizer(42)

    assert maximizer.set(True) is False
    assert maximizer.active is False
    assert calls == [(42, WORK)]


def test_enable_failure_without_geometry_keeps_the_window_windowed(monkeypatch):
    _patch(monkeypatch, rect=None)
    maximizer = placement.WorkAreaMaximizer(42)

    assert maximizer.set(True) is False
    assert maximizer.active is False


def test_restore_failure_stays_retryable(monkeypatch):
    calls = _patch(monkeypatch, move=[True, False, True])
    maximizer = placement.WorkAreaMaximizer(42)

    assert maximizer.set(True) is True
    assert maximizer.set(False) is False
    assert maximizer.active is True
    assert maximizer.set(False) is True
    assert maximizer.active is False
    assert calls[-1] == (42, SAVED)


def test_shared_setwindowpos_still_accepts_none_after_placement_init():
    if os.name != "nt":
        pytest.skip("Windows-only native drag compatibility check")
    placement._user32()
    shared = ctypes.windll.user32.SetWindowPos
    flags = 0x0001 | 0x0004 | 0x0010  # SWP_NOSIZE | NOZORDER | NOACTIVATE
    assert shared(0, None, 0, 0, None, None, flags) == 0
