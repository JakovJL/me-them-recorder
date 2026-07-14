from __future__ import annotations

import json
from types import SimpleNamespace

from app import App, _mode_label
from settings import load


def test_old_prefixed_groq_model_is_migrated(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps({"groq_model": "groq/whisper-large-v3-turbo"}),
        encoding="utf-8",
    )
    settings = load(path)
    assert settings.groq_model == "whisper-large-v3-turbo"
    assert settings.validate() == []


def test_room_mode_uses_display_label():
    assert _mode_label("room") == "Комната (диаризация)"


def test_device_selection_is_safe_before_enumeration():
    app = App.__new__(App)
    app.mic_var = SimpleNamespace(get=lambda: "—")
    app.lb_var = SimpleNamespace(get=lambda: "—")

    assert app._selected_device("mic") is None
    assert app._selected_device("loopback") is None
