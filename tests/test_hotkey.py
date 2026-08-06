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
