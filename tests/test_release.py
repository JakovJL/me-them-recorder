from pathlib import Path
import json
import subprocess

import pytest

from tools.write_version_info import numeric_version, render


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_numeric_version_maps_alpha_counter_to_windows_revision():
    assert numeric_version("0.1.0-alpha.31") == (0, 1, 0, 31)
    assert numeric_version("1.2.3") == (1, 2, 3, 0)


def test_windows_version_metadata_keeps_display_version_and_exe_identity():
    metadata = render("0.1.0-alpha.31")

    assert "filevers=(0, 1, 0, 31)" in metadata
    assert "ProductVersion', u'0.1.0-alpha.31'" in metadata
    assert "StringStruct(u'InternalName', u'MeThem')" in metadata
    assert "StringStruct(u'OriginalFilename', u'MeThem.exe')" in metadata
    assert "StringStruct(u'ProductName', u'Me/Them')" in metadata
    assert "StringStruct(u'FileDescription', u'Me/Them')" in metadata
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


def test_installer_has_explicit_in_app_update_restart_mode():
    script = (PROJECT_ROOT / "packaging" / "installer.iss").read_text(
        encoding="utf-8"
    )

    assert "{param:UPDATEFROMAPP|0}" in script
    assert "function IsAppUpdate(): Boolean;" in script
    assert "Check: IsAppUpdate and not IsReleaseSmoke" in script
    assert "Check: not IsReleaseSmoke and not IsAppUpdate" in script


def test_publish_script_requires_canonical_smoked_release_and_size_gate():
    script = (PROJECT_ROOT / "tools" / "publish_release.ps1").read_text(
        encoding="utf-8"
    )

    assert 'release_profile.name -ne "canonical"' in script
    assert 'installer_policy.smoke_test -ne "passed"' in script
    assert "$MaxAssetBytes = 2GB" in script
    assert "$WarnAssetBytes" in script
    assert '"--draft"' in script
    assert '"--draft=false"' in script
    assert '"SHA256SUMS.txt"' in script
    assert "$Manifest.artifacts -notcontains $InstallerName" in script
    assert "function Test-GhReleaseExists" in script
    assert '$ErrorActionPreference = "Continue"' in script
    assert "if (Test-GhReleaseExists $Tag $Repository)" in script
    # A release tag must attach to a fresh commit, not the stale bootstrap
    # head: the script commits the notes into the releases repository before
    # `gh release create` runs.
    assert "release-notes/$Tag.md" in script
    assert "contents/$NotesRelative" in script
    assert "Get-RepoContentSha" in script


def test_official_release_command_cannot_skip_release_gates():
    wrapper = (PROJECT_ROOT / "BuildRelease.cmd").read_text(encoding="utf-8")
    pipeline = (PROJECT_ROOT / "tools" / "build_release.ps1").read_text(
        encoding="utf-8"
    )

    assert "does not accept options" in wrapper
    assert "-InstallBuildDependencies" in wrapper
    assert "-SkipRuntime" in wrapper
    assert "-SkipTests" not in wrapper
    assert "-SkipFrontend" not in wrapper
    assert "-SkipInstaller" not in wrapper
    assert '"/RELEASESMOKE=1"' in pipeline
    assert "Invoke-InstallerSmoke $Installer" in pipeline
    assert '"Запускаем frontend-тесты"' in pipeline
    assert '(@("--test", "--test-concurrency=1") + $FrontendTests)' in pipeline
    assert 'smoke_test = $InstallerSmokeStatus' in pipeline
    assert 'runtime = if ($SkipRuntime) { "published" } else { "built" }' in pipeline


def test_base_bundle_excludes_local_ml_and_runtime_bundle_collects_it():
    base = (PROJECT_ROOT / "packaging" / "MeThemRecorder.spec").read_text(
        encoding="utf-8"
    )
    runtime = (PROJECT_ROOT / "packaging" / "LocalRuntime.spec").read_text(
        encoding="utf-8"
    )

    for package in ("torch", "torchaudio", "whisperx", "pyannote"):
        assert f'"{package}"' in base.split("excludes=[", 1)[1]
    for package in ("whisperx", "ctranslate2", "pyannote.audio", "pyannoteai"):
        assert f'"{package}"' in runtime
    assert 'name="MeThemLocalRuntime"' in runtime
    assert "console=True" in runtime


def test_release_pipeline_smokes_and_checksums_separate_runtime():
    pipeline = (PROJECT_ROOT / "tools" / "build_release.ps1").read_text(
        encoding="utf-8"
    )
    publisher = (PROJECT_ROOT / "tools" / "publish_runtime.ps1").read_text(
        encoding="utf-8"
    )
    wrapper = (PROJECT_ROOT / "BuildRuntime.cmd").read_text(encoding="utf-8")

    assert '"--smoke-test"' in pipeline
    assert '"LOCAL_RUNTIME_SHA256SUMS.txt"' in pipeline
    assert "tools\\build_runtime_pack.py" in pipeline
    assert 'local_runtime = [ordered]@{' in pipeline
    assert "RuntimePublishedPath).Length -ge 2GB" in pipeline
    assert "LOCAL_RUNTIME_INDEX_ASSET" in pipeline
    assert "RuntimeIndex.parts" in pipeline
    assert 'release_profile.name -ne "canonical"' in publisher
    assert 'local_runtime.smoke_test -ne "passed"' in publisher
    assert "$MaxAssetBytes = 2GB" in publisher
    assert "local_runtime.assets" in publisher
    assert "-SkipRuntime" not in wrapper


def test_multipart_manifest_does_not_advertise_deleted_unsplit_archive():
    pipeline = (PROJECT_ROOT / "tools" / "build_release.ps1").read_text(
        encoding="utf-8"
    )

    assert "$RuntimeManifestAsset = if" in pipeline
    assert "asset = $RuntimeManifestAsset" in pipeline
    assert "RuntimeAssetNames.Count -gt 1" in pipeline


def test_release_script_manifest_logic_emits_truthful_multipart_metadata(tmp_path):
    script = (PROJECT_ROOT / "tools" / "build_release.ps1").read_text(
        encoding="utf-8-sig"
    )
    marker = "$RuntimeManifestAsset = if ("
    start = script.index(marker)
    end = script.index("\n\nWrite-Step 8", start)
    fragment = script[start:end]
    harness = f"""
$SkipRuntime = $false
$RuntimeAssetName = 'local-runtime.tar.zst'
$RuntimeAssetNames = @('runtime-manifest.json', 'part001', 'part002')
{fragment}
[ordered]@{{ asset = $RuntimeManifestAsset; assets = @($RuntimeAssetNames) }} | ConvertTo-Json -Compress
"""
    path = tmp_path / "manifest-test.ps1"
    path.write_text(harness, encoding="utf-8")
    result = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    manifest = json.loads(result.stdout)
    assert manifest["asset"] is None
    assert manifest["assets"] == ["runtime-manifest.json", "part001", "part002"]


def test_mcp_server_is_built_and_shipped_in_the_bundle():
    spec = (PROJECT_ROOT / "packaging" / "McpServer.spec").read_text(
        encoding="utf-8"
    )
    pipeline = (PROJECT_ROOT / "tools" / "build_release.ps1").read_text(
        encoding="utf-8"
    )

    assert 'name="MeThemRecorder-mcp"' in spec
    assert "console=True" in spec
    assert '"torch"' in spec.split("excludes=[", 1)[1]
    assert "McpServer.spec" in pipeline
    assert "MeThemRecorder-mcp.exe" in pipeline
    assert "Copy-Item -Path $McpBundleExe -Destination $BundleDir" in pipeline


def test_uninstaller_removes_app_files_and_gates_user_data():
    script = (PROJECT_ROOT / "packaging" / "installer.iss").read_text(
        encoding="utf-8"
    )

    # The WebView2 profile is app-generated cache, not a Setup-installed file:
    # uninstall must remove it explicitly, including leftovers from builds made
    # before the profile moved into the data root (APP-010).
    assert "[UninstallDelete]" in script
    assert 'Type: filesandordirs; Name: "{app}\\MeThem.exe.WebView2"' in script
    assert 'Type: filesandordirs; Name: "{app}\\MeThemRecorder.exe.WebView2"' in script
    # The data root (settings, meetings, recordings, models, runtimes) is
    # deleted only after an explicit confirmation that defaults to "keep", so
    # an accidental Enter and every silent uninstall preserve user data.
    assert "procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);" in script
    assert "CustomMessage('UninstallDataPrompt')" in script
    assert "MB_DEFBUTTON2, IDNO" in script
    assert "DelTree(DataRoot, True, True, True)" in script
    assert "english.UninstallDataPrompt=" in script
    assert "russian.UninstallDataPrompt=" in script


def test_powershell_scripts_with_other_letters_carry_a_byte_order_mark():
    """Windows PowerShell 5.1 reads a script without the mark in the ANSI code
    page: Cyrillic letters then turn into quotes and the script does not parse
    (BUG-134)."""
    root = Path(__file__).resolve().parents[1]
    scripts = [*root.glob("*.ps1"), *(root / "tools").rglob("*.ps1")]
    assert scripts
    unmarked = [
        path.name for path in scripts
        if not (raw := path.read_bytes()).isascii() and not raw.startswith(b"\xef\xbb\xbf")
    ]
    assert unmarked == []
