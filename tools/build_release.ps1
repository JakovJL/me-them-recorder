param(
    [switch]$InstallBuildDependencies,
    [switch]$SkipTests,
    [switch]$SkipFrontend,
    [switch]$SkipInstaller,
    [switch]$PortableZip,
    [switch]$NoClean
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)

$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$FrontendDir = Join-Path $ProjectRoot "frontend"
$SpecPath = Join-Path $ProjectRoot "packaging\MeThemRecorder.spec"
$InstallerScript = Join-Path $ProjectRoot "packaging\installer.iss"
$BuildRequirements = Join-Path $ProjectRoot "requirements-build.txt"
$BuildDir = Join-Path $ProjectRoot "build"
$ReleaseDir = Join-Path $ProjectRoot "release"
$DistDir = Join-Path $BuildDir "dist"
$WorkDir = Join-Path $BuildDir "pyinstaller-work"
$VersionInfo = Join-Path $BuildDir "windows-version-info.txt"

function Write-Step {
    param([int]$Number, [int]$Total, [string]$Text)
    Write-Host ""
    Write-Host "[$Number/$Total] $Text" -ForegroundColor Cyan
}

function Invoke-Checked {
    param(
        [string]$Description,
        [string]$FilePath,
        [string[]]$Arguments,
        [string]$WorkingDirectory = $ProjectRoot
    )
    Write-Host "  $Description"
    Push-Location $WorkingDirectory
    try {
        & $FilePath @Arguments
        if ($LASTEXITCODE -ne 0) {
            throw "$Description завершилось с кодом $LASTEXITCODE"
        }
    }
    finally {
        Pop-Location
    }
}

function Remove-WorkspaceDirectory {
    param([string]$Path)
    $FullPath = [IO.Path]::GetFullPath($Path)
    $RootPrefix = $ProjectRoot.TrimEnd('\') + '\'
    if (
        $FullPath -eq $ProjectRoot -or
        -not $FullPath.StartsWith(
            $RootPrefix,
            [StringComparison]::OrdinalIgnoreCase
        )
    ) {
        throw "Отказ от очистки пути вне проекта: $FullPath"
    }
    if (Test-Path -LiteralPath $FullPath) {
        Remove-Item -LiteralPath $FullPath -Recurse -Force
    }
}

function Find-InnoCompiler {
    if ($env:ISCC_PATH -and (Test-Path -LiteralPath $env:ISCC_PATH)) {
        return $env:ISCC_PATH
    }
    $Candidates = @(
        (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 7\ISCC.exe"),
        (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe"),
        (Join-Path $env:ProgramFiles "Inno Setup 7\ISCC.exe"),
        (Join-Path $env:ProgramFiles "Inno Setup 6\ISCC.exe"),
        (Join-Path ${env:ProgramFiles(x86)} "Inno Setup 6\ISCC.exe")
    )
    foreach ($Candidate in $Candidates) {
        if (Test-Path -LiteralPath $Candidate) {
            return $Candidate
        }
    }
    $Command = Get-Command "ISCC.exe" -ErrorAction SilentlyContinue
    if ($Command) {
        return $Command.Source
    }
    return $null
}

if (-not (Test-Path -LiteralPath $Python)) {
    throw "Не найдено окружение .venv. Сначала запустите Install.cmd."
}
foreach ($RequiredPath in @(
    $SpecPath,
    $InstallerScript,
    $BuildRequirements,
    (Join-Path $FrontendDir "package-lock.json")
)) {
    if (-not (Test-Path -LiteralPath $RequiredPath)) {
        throw "Не найден обязательный release-файл: $RequiredPath"
    }
}

$TotalSteps = 7
Write-Step 1 $TotalSteps "Проверка release-инструментов"
if ($InstallBuildDependencies) {
    Invoke-Checked "Устанавливаем release-зависимости" $Python @(
        "-m", "pip", "install", "-r", $BuildRequirements
    )
}
Invoke-Checked "Проверяем PyInstaller" $Python @(
    "-c", "import PyInstaller; print(PyInstaller.__version__)"
)
$Npm = Get-Command "npm.cmd" -ErrorAction SilentlyContinue
if (-not $SkipFrontend -and -not $Npm) {
    throw "Не найден npm.cmd. Для release-сборки frontend нужен Node.js LTS."
}

$Version = [string](& $Python -c "from config import APP_VERSION; print(APP_VERSION)")
if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($Version)) {
    throw "Не удалось прочитать config.APP_VERSION"
}
$Version = $Version.Trim()
$NumericVersion = [string](& $Python -c (
    "from tools.write_version_info import numeric_version; " +
    "print('.'.join(map(str, numeric_version('$Version'))))"
))
if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($NumericVersion)) {
    throw "Не удалось преобразовать APP_VERSION в Windows version tuple"
}
$NumericVersion = $NumericVersion.Trim()
Write-Host "  Версия: $Version"

Write-Step 2 $TotalSteps "Подготовка чистых каталогов"
if (-not $NoClean) {
    Remove-WorkspaceDirectory $BuildDir
    Remove-WorkspaceDirectory $ReleaseDir
}
[void](New-Item -ItemType Directory -Force -Path $BuildDir)
[void](New-Item -ItemType Directory -Force -Path $ReleaseDir)
Invoke-Checked "Генерируем Windows version metadata" $Python @(
    (Join-Path $ProjectRoot "tools\write_version_info.py"),
    $VersionInfo
)

Write-Step 3 $TotalSteps "Сборка Svelte frontend"
if ($SkipFrontend) {
    if (-not (Test-Path -LiteralPath (Join-Path $FrontendDir "dist\index.html"))) {
        throw "-SkipFrontend требует готовый frontend/dist/index.html"
    }
    Write-Host "  Используем существующий frontend/dist"
}
else {
    Invoke-Checked "Устанавливаем frontend-зависимости" $Npm.Source @("ci") $FrontendDir
    Invoke-Checked "Собираем frontend" $Npm.Source @("run", "build") $FrontendDir
}

Write-Step 4 $TotalSteps "Автоматические тесты"
if ($SkipTests) {
    Write-Host "  Тесты пропущены параметром -SkipTests" -ForegroundColor Yellow
}
else {
    Invoke-Checked "Запускаем pytest" $Python @("-m", "pytest", "tests", "-q")
}

Write-Step 5 $TotalSteps "PyInstaller onedir"
$OldPyiConfig = $env:PYINSTALLER_CONFIG_DIR
$env:PYINSTALLER_CONFIG_DIR = Join-Path $BuildDir "pyinstaller-cache"

# Workaround for PyInstaller 6.x + Python 3.12 miscompiling module-level
# statements that rely on runtime name binding (pyinstaller/pyinstaller#8186 and
# the analogous torch._numpy vars() case). tools/freeze_patches.py rewrites the
# offending statements (scipy's bare "del obj" -> try/except; torch._numpy
# module-level vars()[..] -> globals()[..]) in the installed source and clears
# __pycache__ so PyInstaller recompiles the patched bytecode into the PYZ
# archive. Patches are always reverted afterward from the .freeze-bak backups.
$FreezePatchScript = Join-Path $ProjectRoot "tools\freeze_patches.py"
& $Python $FreezePatchScript apply
if ($LASTEXITCODE -ne 0) {
    throw "freeze-patch apply завершился с кодом $LASTEXITCODE"
}
$FreezePatched = $true
try {
    try {
        $PyInstallerArguments = @(
            "-m", "PyInstaller",
            "--noconfirm",
            "--distpath", $DistDir,
            "--workpath", $WorkDir,
            $SpecPath
        )
        if (-not $NoClean) {
            $PyInstallerArguments = @(
                "-m", "PyInstaller", "--noconfirm", "--clean",
                "--distpath", $DistDir,
                "--workpath", $WorkDir,
                $SpecPath
            )
        }
        Invoke-Checked "Собираем самостоятельное приложение" $Python $PyInstallerArguments
    }
    finally {
        if ($null -eq $OldPyiConfig) {
            Remove-Item Env:PYINSTALLER_CONFIG_DIR -ErrorAction SilentlyContinue
        }
        else {
            $env:PYINSTALLER_CONFIG_DIR = $OldPyiConfig
        }
    }
}
finally {
    if ($FreezePatched) {
        & $Python $FreezePatchScript revert
    }
}

$BundleDir = Join-Path $DistDir "MeThemRecorder"
$BundleExe = Join-Path $BundleDir "MeThemRecorder.exe"
if (-not (Test-Path -LiteralPath $BundleExe)) {
    throw "PyInstaller не создал ожидаемый файл: $BundleExe"
}

Write-Step 6 $TotalSteps "Smoke-тест готового EXE"
$OldDataDir = $env:ME_THEM_DATA_DIR
$env:ME_THEM_DATA_DIR = Join-Path $BuildDir "smoke-data"
try {
    New-Item -ItemType Directory -Force -Path $env:ME_THEM_DATA_DIR | Out-Null
    Remove-Item -LiteralPath (Join-Path $env:ME_THEM_DATA_DIR "release-smoke-bootstrap.txt") -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath (Join-Path $env:ME_THEM_DATA_DIR "release-smoke-progress.txt") -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath (Join-Path $env:ME_THEM_DATA_DIR "release-smoke-error.txt") -Force -ErrorAction SilentlyContinue
    Write-Host "  Проверяем ресурсы и ML/audio runtime"
    $SmokeProcess = Start-Process `
        -FilePath $BundleExe `
        -ArgumentList "--release-smoke-test" `
        -WorkingDirectory $BundleDir `
        -WindowStyle Hidden `
        -PassThru
    if (-not $SmokeProcess.WaitForExit(300000)) {
        Stop-Process -Id $SmokeProcess.Id -Force -ErrorAction SilentlyContinue
        $SmokeProgress = Join-Path $env:ME_THEM_DATA_DIR "release-smoke-progress.txt"
        $SmokeBootstrap = Join-Path $env:ME_THEM_DATA_DIR "release-smoke-bootstrap.txt"
        if (Test-Path -LiteralPath $SmokeBootstrap) {
            Get-Content -LiteralPath $SmokeBootstrap | Write-Host
        }
        if (Test-Path -LiteralPath $SmokeProgress) {
            Get-Content -LiteralPath $SmokeProgress | Write-Host
        }
        throw "Frozen runtime smoke-тест превысил лимит 300 секунд"
    }
    $SmokeExitCode = $SmokeProcess.ExitCode
    if ($SmokeExitCode -ne 0) {
        $SmokeError = Join-Path $env:ME_THEM_DATA_DIR "release-smoke-error.txt"
        if (Test-Path -LiteralPath $SmokeError) {
            Get-Content -LiteralPath $SmokeError | Write-Host
        }
        throw "Frozen runtime smoke-тест завершился с кодом $SmokeExitCode"
    }
}
finally {
    if ($null -eq $OldDataDir) {
        Remove-Item Env:ME_THEM_DATA_DIR -ErrorAction SilentlyContinue
    }
    else {
        $env:ME_THEM_DATA_DIR = $OldDataDir
    }
}

Write-Step 7 $TotalSteps "Установщик и контрольные суммы"
$Artifacts = @()
if (-not $SkipInstaller) {
    $InnoCompiler = Find-InnoCompiler
    if (-not $InnoCompiler) {
        throw "ISCC.exe не найден. Установите Inno Setup 6/7 или используйте -SkipInstaller."
    }
    Invoke-Checked "Собираем Inno Setup installer" $InnoCompiler @(
        "/Qp",
        "/DAppVersion=$Version",
        "/DAppNumericVersion=$NumericVersion",
        "/DBundleDir=$BundleDir",
        "/DReleaseDir=$ReleaseDir",
        $InstallerScript
    )
    $Installer = Join-Path $ReleaseDir "MeThemRecorder-$Version-Setup.exe"
    if (-not (Test-Path -LiteralPath $Installer)) {
        throw "Inno Setup не создал ожидаемый установщик: $Installer"
    }
    $Artifacts += $Installer
}

if ($PortableZip) {
    $Portable = Join-Path $ReleaseDir "MeThemRecorder-$Version-Portable.zip"
    $Tar = Get-Command "tar.exe" -ErrorAction SilentlyContinue
    if (-not $Tar) {
        throw "Для portable ZIP не найден tar.exe"
    }
    Invoke-Checked "Создаём portable ZIP" $Tar.Source @(
        "-a", "-c", "-f", $Portable, "-C", $DistDir, "MeThemRecorder"
    )
    $Artifacts += $Portable
}

if ($Artifacts.Count -gt 0) {
    $ChecksumPath = Join-Path $ReleaseDir "SHA256SUMS.txt"
    $Lines = foreach ($Artifact in $Artifacts) {
        $Hash = (Get-FileHash -Algorithm SHA256 -LiteralPath $Artifact).Hash.ToLowerInvariant()
        "$Hash  $([IO.Path]::GetFileName($Artifact))"
    }
    [IO.File]::WriteAllLines($ChecksumPath, $Lines, [Text.UTF8Encoding]::new($false))
    $Artifacts += $ChecksumPath
}

$Manifest = [ordered]@{
    version = $Version
    built_at_utc = [DateTime]::UtcNow.ToString("o")
    bundle = $BundleDir
    artifacts = @($Artifacts | ForEach-Object { [IO.Path]::GetFileName($_) })
}
$ManifestPath = Join-Path $ReleaseDir "release-manifest.json"
[IO.File]::WriteAllText(
    $ManifestPath,
    ($Manifest | ConvertTo-Json -Depth 3) + "`n",
    [Text.UTF8Encoding]::new($false)
)

Write-Host ""
Write-Host "Release $Version готов." -ForegroundColor Green
Write-Host "  Bundle: $BundleDir"
if ($Artifacts.Count -gt 0) {
    Write-Host "  Артефакты: $ReleaseDir"
}
