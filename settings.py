"""User settings persistence (plan item 13).

Settings live in settings.json next to the app. On load we merge stored
values over defaults so new keys added in later versions don't break old
config files.
"""
from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from config import (
    ENGINES,
    GROQ_MODELS,
    MODES,
    SETTINGS_FILE,
    SUPPORTED_LANGUAGES,
    WHISPER_MODELS,
)

log = logging.getLogger(__name__)


@dataclass
class Settings:
    """Persisted user preferences.

    Field names are stable identifiers stored in JSON — do not rename them
    without a migration step. Add new fields with a default so old files
    still load.
    """

    # Recording mode: "call" | "room" (see config.MODES)
    mode: str = "call"
    # Transcription engine: "local" | "groq" (see config.ENGINES)
    engine: str = "local"
    # Local Whisper model size.
    whisper_model: str = "medium"
    # Groq model id.
    groq_model: str = "whisper-large-v3-turbo"
    # Language: one of config.SUPPORTED_LANGUAGES.
    language: str = "auto"
    # Whether to run transcription automatically after stopping a recording.
    # Defaults to False so existing users don't suddenly consume cloud quota
    # (Groq) or pay compute cost without explicitly opting in.
    autotranscribe: bool = False
    # sounddevice/pyaudio device indices/keys selected by the user. None
    # means "use the OS default" / "auto-pick".
    input_device: Any = None       # mic input (int index or name)
    loopback_device: Any = None    # system-audio loopback (int index or name)
    # Whether to delete intermediate WAV files after a successful
    # transcription (plan item 18, Granola-style).
    delete_wav_after: bool = False
    # Output directory override; None = config.OUTPUT_DIR.
    output_dir: Any = None

    # ---- validation -------------------------------------------------------
    def validate(self) -> list[str]:
        """Return a list of human-readable problems; empty list == OK."""
        problems: list[str] = []
        if self.mode not in {m.key for m in MODES}:
            problems.append(f"Неизвестный режим: {self.mode!r}")
        if self.engine not in {e.key for e in ENGINES}:
            problems.append(f"Неизвестный движок: {self.engine!r}")
        if self.language not in SUPPORTED_LANGUAGES:
            problems.append(f"Неизвестный язык: {self.language!r}")
        if self.whisper_model not in WHISPER_MODELS:
            problems.append(f"Неизвестная Whisper-модель: {self.whisper_model!r}")
        if self.groq_model not in GROQ_MODELS:
            problems.append(f"Неизвестная Groq-модель: {self.groq_model!r}")
        return problems

    # ---- (de)serialization ------------------------------------------------
    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _default_settings() -> Settings:
    return Settings()


def load(path: Path = SETTINGS_FILE) -> Settings:
    """Load settings from disk, falling back to defaults on any error.

    Missing keys are filled from defaults, so a partial or old settings.json
    still loads. Corrupt JSON is treated as "no file" — we never raise from
    here; a GUI should be able to call this unconditionally on startup.
    """
    if not path.exists():
        log.info("settings: file missing, using defaults -> %s", path)
        return _default_settings()

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        log.warning("settings: failed to read %s (%s), using defaults", path, exc)
        return _default_settings()

    if not isinstance(raw, dict):
        log.warning("settings: top-level JSON is not an object, using defaults")
        return _default_settings()

    # Merge stored over defaults so unknown keys are ignored and missing
    # keys are filled in.
    merged = _default_settings().to_dict()
    for key, value in raw.items():
        if key in merged:
            merged[key] = value
        else:
            log.debug("settings: ignoring unknown key %r", key)

    # Older builds stored an OpenRouter-style "groq/" prefix which the
    # official Groq transcription API does not accept.
    if isinstance(merged.get("groq_model"), str):
        merged["groq_model"] = merged["groq_model"].removeprefix("groq/")
    settings = Settings(**merged)
    for problem in settings.validate():
        log.warning("settings: %s", problem)
    return settings


def save(settings: Settings, path: Path = SETTINGS_FILE) -> None:
    """Persist settings to disk. Raises are logged, not re-raised."""
    tmp = path.with_suffix(path.suffix + ".tmp")
    try:
        tmp.write_text(
            json.dumps(settings.to_dict(), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        tmp.replace(path)
    except OSError as exc:
        log.error("settings: failed to save %s: %s", path, exc)
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
