"""Tests for global hotkey parsing and registration state."""


def test_hotkey_manager_can_be_imported():
    from hotkey import HotkeyManager

    assert HotkeyManager is not None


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
        callbacks={"start": lambda: None, "stop": lambda: None},
        hotkeys={"start": "ctrl+shift+r", "stop": "alt+s"},
    )
    manager._hwnd = 123
    monkeypatch.setattr(
        "hotkey.ctypes.windll",
        types.SimpleNamespace(user32=FakeUser32()),
        raising=False,
    )

    manager._register_all()

    assert manager.registered == {"start", "stop"}
    assert calls == [
        (123, 1, 0x4000 | 0x0002 | 0x0004, 0x52),
        (123, 2, 0x4000 | 0x0001, 0x53),
    ]
