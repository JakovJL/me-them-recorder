from __future__ import annotations

import json
from types import SimpleNamespace

from gui.web_api import WebApi, _label_for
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
    from config import MODES
    assert _label_for(MODES, "room") == "Комната (диаризация)"


def test_device_selection_is_safe_before_enumeration():
    app = WebApi.__new__(WebApi)
    app._input_choices = []
    app._loopback_choices = []

    assert app._choice_info("mic", "—") is None
    assert app._choice_info("loopback", "—") is None
