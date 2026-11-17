"""Meet auto-record: microphone presence and Meet identification (MEET-002/003).

The samples are the real strings seen on the owner's PC on 2026-11-17 (Edge,
Russian Windows); see ``docs/superpowers/specs/2026-11-17-google-meet-auto-record-design.md``.
"""
from __future__ import annotations

import pytest

from meet_auto import identify, presence
from meet_auto.identify import BrowserWindow, MeetCall

EDGE_KEY = r"C:#Program Files (x86)#Microsoft#Edge#Application#msedge.exe"
CHROME_KEY = r"C:#Program Files#Google#Chrome#Application#chrome.exe"
PYTHON_KEY = r"D:#PROGS#proj#me-them-recorder#.venv#Scripts#python.exe"
EDGE_CALL_TITLE = "Meet - support + qs и еще 13 страниц — Личный: Microsoft\u200b Edge"


def test_browser_holding_the_mic_is_reported():
    entries = [(EDGE_KEY, 0), (CHROME_KEY, 134394000448878872), (PYTHON_KEY, 0)]
    assert presence.browsers_holding_mic(lambda: entries) == frozenset({"msedge.exe"})


def test_released_mic_and_missing_value_mean_not_holding():
    entries = [(EDGE_KEY, 134394000448878872), (CHROME_KEY, None)]
    assert presence.browsers_holding_mic(lambda: entries) == frozenset()


def test_unreadable_store_means_unavailable():
    assert presence.browsers_holding_mic(lambda: None) is None

    def broken():
        raise OSError("no store")

    assert presence.browsers_holding_mic(broken) is None


def test_exe_name_from_registry_subkey():
    assert presence.exe_name(EDGE_KEY) == "msedge.exe"
    assert presence.exe_name("C:\\Apps\\Brave.EXE") == "brave.exe"


@pytest.mark.parametrize("address, code", [
    ("https://meet.google.com/aqg-tvmq-bjs?authuser=0", "aqg-tvmq-bjs"),
    ("meet.google.com/aqg-tvmq-bjs", "aqg-tvmq-bjs"),
    ("https://meet.google.com/AQG-TVMQ-BJS", "aqg-tvmq-bjs"),
    ("https://meet.google.com/", None),
    ("https://meet.google.com/landing", None),
    ("https://example.com/meet.google.com/aqg-tvmq-bjs", None),
    ("", None),
])
def test_link_code_from_address(address, code):
    assert identify.code_from_address(address) == code


def test_tab_name_drops_edge_accessibility_notes():
    name = "Google Meet\u00a0– Использование памяти\u00a0– 208 МБ"
    assert identify.page_title_from_tab_name(name) == "Google Meet"
    assert identify.page_title_from_tab_name("Meet - support + qs") == "Meet - support + qs"


def test_window_title_drops_browser_and_profile_tail():
    assert identify.page_title_from_window_title(EDGE_CALL_TITLE) == "Meet - support + qs и еще 13 страниц"
    assert identify.page_title_from_window_title("Meet - Daily - Google Chrome") == "Meet - Daily"


@pytest.mark.parametrize("page, expected", [
    ("Meet - support + qs", (True, "support + qs")),
    ("Meet – AI Experts: Sync", (True, "AI Experts: Sync")),
    ("Google Meet", (True, "")),
    ("Meet", (True, "")),
    ("Meeting notes - Google Docs", (False, "")),
    ("YouTube", (False, "")),
])
def test_meeting_title(page, expected):
    assert identify.meeting_title(page) == expected


def test_call_prefers_a_window_with_a_link_code():
    windows = [
        BrowserWindow("msedge.exe", window_title="Meet - Picture in picture"),
        BrowserWindow(
            "msedge.exe",
            address="https://meet.google.com/aqg-tvmq-bjs?authuser=0",
            tab_name="Meet - support + qs\u00a0– Использование памяти\u00a0– 208 МБ",
            window_title=EDGE_CALL_TITLE,
        ),
    ]
    assert identify.call_from_windows(windows) == MeetCall("aqg-tvmq-bjs", "support + qs", "msedge.exe")


def test_call_without_code_falls_back_to_the_window_title():
    windows = [BrowserWindow("msedge.exe", window_title=EDGE_CALL_TITLE)]
    call = identify.call_from_windows(windows)
    assert call == MeetCall(None, "support + qs и еще 13 страниц", "msedge.exe")


def test_non_meet_mic_use_is_not_a_call():
    windows = [BrowserWindow("chrome.exe", address="https://www.youtube.com/", tab_name="YouTube",
                             window_title="YouTube - Google Chrome")]
    assert identify.call_from_windows(windows) is None


def test_identify_uses_titles_when_ui_automation_fails(monkeypatch):
    def broken(_browsers):
        raise RuntimeError("no UI Automation")

    monkeypatch.setattr(identify, "read_windows_uia", broken)
    monkeypatch.setattr(identify, "read_windows_titles",
                        lambda _b: [BrowserWindow("msedge.exe", window_title=EDGE_CALL_TITLE)])
    call = identify.identify_meet(frozenset({"msedge.exe"}))
    assert call is not None and call.code is None and call.title.startswith("support + qs")


def test_identify_returns_the_code_from_ui_automation(monkeypatch):
    monkeypatch.setattr(identify, "read_windows_uia", lambda _b: [BrowserWindow(
        "msedge.exe", address="https://meet.google.com/aqg-tvmq-bjs", tab_name="Meet - support + qs")])
    monkeypatch.setattr(identify, "read_windows_titles", lambda _b: pytest.fail("titles not needed"))
    assert identify.identify_meet(frozenset({"msedge.exe"})) == MeetCall("aqg-tvmq-bjs", "support + qs", "msedge.exe")


def test_identify_without_browsers_reads_nothing(monkeypatch):
    monkeypatch.setattr(identify, "read_windows_uia", lambda _b: pytest.fail("no read"))
    assert identify.identify_meet(frozenset()) is None
