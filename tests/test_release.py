from pathlib import Path

import pytest

from tools.write_version_info import numeric_version, render


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_numeric_version_maps_alpha_counter_to_windows_revision():
    assert numeric_version("0.1.0-alpha.31") == (0, 1, 0, 31)
    assert numeric_version("1.2.3") == (1, 2, 3, 0)


def test_windows_version_metadata_keeps_display_version():
    metadata = render("0.1.0-alpha.31")

    assert "filevers=(0, 1, 0, 31)" in metadata
    assert "ProductVersion', u'0.1.0-alpha.31'" in metadata
    with pytest.raises(ValueError, match="Unsupported APP_VERSION"):
        numeric_version("not-a-version")


def test_installer_always_exposes_the_destination_directory():
    script = (PROJECT_ROOT / "packaging" / "installer.iss").read_text(
        encoding="utf-8"
    )

    assert "DefaultDirName={localappdata}\\Programs\\MeThemRecorder" in script
    assert "DisableDirPage=no" in script
    assert "AlwaysShowDirOnReadyPage=yes" in script
    assert "UsePreviousAppDir=yes" in script
    assert "PrivilegesRequired=lowest" in script
    assert 'Description: "{cm:CreateDesktopIcon}"' in script
    assert 'GroupDescription: "{cm:AdditionalShortcuts}"' in script
    assert 'Description: "{cm:LaunchApp}"' in script


def test_installer_smoke_uses_an_isolated_app_id():
    script = (PROJECT_ROOT / "packaging" / "installer.iss").read_text(
        encoding="utf-8"
    )

    assert '#define AppId "{A59AB44E-EF9C-49BA-A3B7-1F66B2E84DA2}"' in script
    assert (
        '#define SmokeAppId '
        '"{A59AB44E-EF9C-49BA-A3B7-1F66B2E84DA2}-ReleaseSmoke"'
    ) in script
    assert "AppId={code:GetAppId}" in script
    assert "if IsReleaseSmoke then" in script


def test_official_release_command_cannot_skip_release_gates():
    wrapper = (PROJECT_ROOT / "BuildRelease.cmd").read_text(encoding="utf-8")
    pipeline = (PROJECT_ROOT / "tools" / "build_release.ps1").read_text(
        encoding="utf-8"
    )

    assert "does not accept options" in wrapper
    assert "-InstallBuildDependencies" in wrapper
    assert "-SkipTests" not in wrapper
    assert "-SkipFrontend" not in wrapper
    assert "-SkipInstaller" not in wrapper
    assert '"/RELEASESMOKE=1"' in pipeline
    assert "Invoke-InstallerSmoke $Installer" in pipeline
    assert '"Запускаем frontend-тесты"' in pipeline
    assert '(@("--test") + $FrontendTests)' in pipeline
    assert 'smoke_test = $InstallerSmokeStatus' in pipeline
