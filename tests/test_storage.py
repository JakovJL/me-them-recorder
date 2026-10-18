from pathlib import Path

import config
import storage
from storage import migrate_legacy_state


def test_frozen_data_dir_uses_local_app_data(tmp_path):
    resolved = config.resolve_data_dir(
        frozen=True,
        environ={"LOCALAPPDATA": str(tmp_path)},
        home=Path("C:/unused"),
    )

    assert resolved == tmp_path.resolve() / "MeThemRecorder"


def test_data_dir_override_wins_in_all_modes(tmp_path):
    override = tmp_path / "portable-data"

    assert config.resolve_data_dir(
        frozen=False,
        environ={"ME_THEM_DATA_DIR": str(override)},
    ) == override.resolve()
    assert config.resolve_data_dir(
        frozen=True,
        environ={
            "ME_THEM_DATA_DIR": str(override),
            "LOCALAPPDATA": str(tmp_path / "elsewhere"),
        },
    ) == override.resolve()


def test_frozen_data_dir_falls_back_to_home_without_local_app_data(tmp_path):
    home = tmp_path / "home"

    resolved = config.resolve_data_dir(frozen=True, environ={}, home=home)

    assert resolved == home / "AppData" / "Local" / "MeThemRecorder"


def test_legacy_migration_copies_state_and_meetings_without_overwrite(tmp_path):
    source = tmp_path / "legacy"
    destination = tmp_path / "current"
    (source / "output").mkdir(parents=True)
    destination.mkdir()
    (source / "settings.json").write_text('{"theme":"light"}', encoding="utf-8")
    (source / ".env").write_text("GROQ_API_KEY=old\n", encoding="utf-8")
    (source / "output" / "meeting_2026-01-01.json").write_text(
        "[]", encoding="utf-8"
    )
    (source / "output" / "unrelated.json").write_text("{}", encoding="utf-8")
    (destination / "settings.json").write_text(
        '{"theme":"dark"}', encoding="utf-8"
    )

    migrated = migrate_legacy_state(source, destination)

    assert (destination / "settings.json").read_text(encoding="utf-8") == (
        '{"theme":"dark"}'
    )
    assert (destination / ".env").read_text(encoding="utf-8") == (
        "GROQ_API_KEY=old\n"
    )
    assert (destination / "output" / "meeting_2026-01-01.json").is_file()
    assert not (destination / "output" / "unrelated.json").exists()
    assert set(migrated) == {
        destination / ".env",
        destination / "output" / "meeting_2026-01-01.json",
    }


def test_legacy_candidates_env_override_deduped_against_the_data_root(
    tmp_path, monkeypatch
):
    data_dir = tmp_path / "current"
    data_dir.mkdir()
    monkeypatch.setattr(storage, "DATA_DIR", data_dir)
    monkeypatch.setattr(storage, "IS_FROZEN", False)

    monkeypatch.setenv("ME_THEM_LEGACY_DATA_DIR", str(data_dir))
    assert storage._legacy_candidates() == []

    legacy = tmp_path / "legacy"
    monkeypatch.setenv("ME_THEM_LEGACY_DATA_DIR", str(legacy))
    assert storage._legacy_candidates() == [legacy.resolve()]


def test_writable_paths_exposes_the_stable_locations():
    paths = storage.writable_paths()

    assert set(paths) == {"data", "settings", "credentials", "output"}
    assert all(isinstance(value, Path) for value in paths.values())
