"""Tests for global hotkey parsing and registration state."""


def test_empty_hotkeys_are_disabled():
    from hotkey import HotkeyManager

    manager = HotkeyManager(
        callbacks={"start": lambda: None, "stop": lambda: None},
        hotkeys={"start": "", "stop": ""},
    )

    assert manager.registered == set()
    assert manager._parse("") == (None, None)


def test_hotkey_manager_parses_modifier_and_key():
    from hotkey import HotkeyManager

    manager = HotkeyManager(
        callbacks={"start": lambda: None, "stop": lambda: None},
        hotkeys={"start": "alt+r", "stop": "alt+s"},
    )

    modifiers, virtual_key = manager._parse("alt+r")
    assert modifiers is not None
    assert virtual_key == 0x52
    assert manager._parse("ctrl+shift+f12")[1] == 0x7B
    assert manager._parse("not-a-hotkey") == (None, None)


def test_hotkey_manager_registers_configured_shortcuts(monkeypatch):
    import types

    from hotkey import HotkeyManager

    calls = []

    class FakeUser32:
        @staticmethod
        def RegisterHotKey(hwnd, hotkey_id, modifiers, virtual_key):
            calls.append((hwnd, hotkey_id, modifiers, virtual_key))
            return 1

    manager = HotkeyManager(
        callbacks={"start": lambda: None, "stop": lambda: None, "ghost_help": lambda: None},
        hotkeys={"start": "ctrl+shift+r", "stop": "alt+s", "ghost_help": "alt+9"},
    )
    manager._hwnd = 123
    monkeypatch.setattr(
        "hotkey.ctypes.windll",
        types.SimpleNamespace(user32=FakeUser32()),
        raising=False,
    )

    manager._register_all()

    assert manager.registered == {"start", "stop", "ghost_help"}
    assert calls == [
        (123, 1, 0x4000 | 0x0002 | 0x0004, 0x52),
        (123, 2, 0x4000 | 0x0001, 0x53),
        (123, 9, 0x4000 | 0x0001, 0x39),
    ]


def test_retry_only_failed_bindings_records_and_clears_windows_error(monkeypatch, caplog):
    import logging
    from types import SimpleNamespace
    from hotkey import HotkeyManager

    calls = []
    blocked = {"value": True}

    def register(hwnd, identifier, modifiers, key):
        calls.append(identifier)
        return not (identifier == 3 and blocked["value"])

    monkeypatch.setattr("hotkey.ctypes.windll", SimpleNamespace(
        user32=SimpleNamespace(RegisterHotKey=register),
        kernel32=SimpleNamespace(GetLastError=lambda: 1409),
    ), raising=False)
    manager = HotkeyManager({}, {"start": "alt+r", "ghost_quick_answer": "alt+1"})
    manager._hwnd = 123
    with caplog.at_level(logging.WARNING):
        manager._register_all()
    assert manager.registered == {"start"}
    assert manager.registration_errors == {"ghost_quick_answer": 1409}
    assert "1409" in caplog.text
    errors = manager.registration_errors
    errors.clear()
    assert manager.registration_errors == {"ghost_quick_answer": 1409}
    blocked["value"] = False
    manager._register_all()
    assert calls == [1, 3, 3], "retry must preserve already registered shortcuts"
    assert manager.registered == {"start", "ghost_quick_answer"}
    assert manager.registration_errors == {}


def test_retry_posts_to_the_owner_message_thread_without_rebinding(monkeypatch):
    from types import SimpleNamespace
    from hotkey import HotkeyManager, WM_RETRY_HOTKEYS

    manager = HotkeyManager({}, {"start": "alt+r"})
    manager._hwnd = 123
    manager._registered = {"start"}
    posted = []

    def post(hwnd, message, wparam, lparam):
        posted.append((hwnd, message))
        manager._registration_ready.set()
        return True

    monkeypatch.setattr("hotkey.ctypes.WinDLL", lambda *a, **kw: SimpleNamespace(PostMessageW=post))
    assert manager.retry_failed() is True
    assert posted == [(123, WM_RETRY_HOTKEYS)]
    assert manager.registered == {"start"}
    assert manager._hotkeys == {"start": "alt+r"}


def test_retry_without_window_does_not_call_native_registration():
    from hotkey import HotkeyManager

    manager = HotkeyManager({}, {"start": "alt+r"})
    assert manager.retry_failed() is False
