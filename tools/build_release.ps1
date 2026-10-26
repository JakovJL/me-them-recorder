param(
    [switch]$InstallBuildDependencies,
    [switch]$SkipTests,
    [switch]$SkipFrontend,
    [switch]$SkipInstaller,
    [switch]$SkipRuntime,
    [switch]$PortableZip,
    [switch]$NoClean
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)

$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
# Qt uses Windows' unversioned ICU API. Host tools can put a different ICU
# first on PATH; PyInstaller must resolve the OS DLL before those toolchains.
$BuildSystemDirectory = Join-Path $env:SystemRoot "System32"
$env:Path = "$BuildSystemDirectory;$env:Path"
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$FrontendDir = Join-Path $ProjectRoot "frontend"
$SpecPath = Join-Path $ProjectRoot "packaging\MeThemRecorder.spec"
$RuntimeSpecPath = Join-Path $ProjectRoot "packaging\LocalRuntime.spec"
$McpSpecPath = Join-Path $ProjectRoot "packaging\McpServer.spec"
$InstallerScript = Join-Path $ProjectRoot "packaging\installer.iss"
$BuildRequirements = Join-Path $ProjectRoot "requirements-build.txt"
$BuildDir = Join-Path $ProjectRoot "build"
$ReleaseDir = Join-Path $ProjectRoot "release"
$DistDir = Join-Path $BuildDir "dist"
$RuntimeGpuDistDir = Join-Path $BuildDir "dist-runtime-cuda"
$RuntimeCpuDistDir = Join-Path $BuildDir "dist-runtime-cpu"
$WorkDir = Join-Path $BuildDir "pyinstaller-work"
$RuntimeGpuWorkDir = Join-Path $BuildDir "pyinstaller-work-runtime-cuda"
$RuntimeCpuWorkDir = Join-Path $BuildDir "pyinstaller-work-runtime-cpu"
$RuntimeCpuVenv = Join-Path $BuildDir "runtime-cpu-venv"
$RuntimeCpuPython = Join-Path $RuntimeCpuVenv "Scripts\python.exe"
$RuntimeBuildCwd = Join-Path ([IO.Path]::GetTempPath()) "MeThemRecorder-runtime-build"
$Requirements = Join-Path $ProjectRoot "requirements.txt"
$VersionInfo = Join-Path $BuildDir "windows-version-info.txt"
$InstallerSmokeRoot = Join-Path $BuildDir "installer-smoke-app"
$InstallerSmokeData = Join-Path $BuildDir "installer-smoke-data"
$InstallerSmokeLog = Join-Path $BuildDir "installer-smoke.log"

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

function Invoke-GuiProcessChecked {
    param(
        [string]$Description,
        [string]$FilePath,
        [string[]]$Arguments,
        [string]$WorkingDirectory = $ProjectRoot
    )
    Write-Host "  $Description"
    $QuotedArguments = @($Arguments | ForEach-Object {
        if ($_ -match '[\s"]') {
            '"' + $_.Replace('"', '\"') + '"'
        }
        else {
            $_
        }
    })
    $Process = Start-Process `
        -FilePath $FilePath `
        -ArgumentList $QuotedArguments `
        -WorkingDirectory $WorkingDirectory `
        -WindowStyle Hidden `
        -Wait `
        -PassThru
    if ($Process.ExitCode -ne 0) {
        throw "$Description завершилось с кодом $($Process.ExitCode)"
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

function Wait-FileUnlocked {
    param(
        [string]$Path,
        [int]$TimeoutSeconds = 15
    )
    $Deadline = [DateTime]::UtcNow.AddSeconds($TimeoutSeconds)
    while ($true) {
        if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
            throw "Ожидаемый файл исчез до проверки блокировки: $Path"
        }
        try {
            $Handle = [IO.File]::Open(
                $Path,
                [IO.FileMode]::Open,
                [IO.FileAccess]::Read,
                [IO.FileShare]::None
            )
            $Handle.Dispose()
            return
        }
        catch [IO.IOException] {
            if ([DateTime]::UtcNow -ge $Deadline) {
                throw "Файл не освободился за $TimeoutSeconds с: $Path"
            }
            Start-Sleep -Milliseconds 250
        }
    }
}

function Wait-PathRemoved {
    param(
        [string]$Path,
        [int]$TimeoutSeconds = 60
    )
    $Deadline = [DateTime]::UtcNow.AddSeconds($TimeoutSeconds)
    while (Test-Path -LiteralPath $Path) {
        if ([DateTime]::UtcNow -ge $Deadline) {
            return $false
        }
        Start-Sleep -Milliseconds 500
    }
    return $true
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

function Invoke-FrozenSmoke {
    param(
        [string]$ExePath,
        [string]$WorkingDirectory,
        [string]$DataDirectory,
        [string]$Description
    )
    $OldDataDir = $env:ME_THEM_DATA_DIR
    $env:ME_THEM_DATA_DIR = $DataDirectory
    try {
        [void](New-Item -ItemType Directory -Force -Path $DataDirectory)
        foreach ($Name in @(
            "release-smoke-bootstrap.txt",
            "release-smoke-progress.txt",
            "release-smoke-error.txt"
        )) {
            Remove-Item -LiteralPath (Join-Path $DataDirectory $Name) `
                -Force -ErrorAction SilentlyContinue
        }
        Write-Host "  $Description"
        $SmokeProcess = Start-Process `
            -FilePath $ExePath `
            -ArgumentList "--release-smoke-test" `
            -WorkingDirectory $WorkingDirectory `
            -WindowStyle Hidden `
            -PassThru
        if (-not $SmokeProcess.WaitForExit(300000)) {
            Stop-Process -Id $SmokeProcess.Id -Force -ErrorAction SilentlyContinue
            foreach ($Name in @(
                "release-smoke-bootstrap.txt",
                "release-smoke-progress.txt"
            )) {
                $Diagnostic = Join-Path $DataDirectory $Name
                if (Test-Path -LiteralPath $Diagnostic) {
                    Get-Content -LiteralPath $Diagnostic | Write-Host
                }
            }
            throw "$Description превысил лимит 300 секунд"
        }
        if ($SmokeProcess.ExitCode -ne 0) {
            $SmokeError = Join-Path $DataDirectory "release-smoke-error.txt"
            if (Test-Path -LiteralPath $SmokeError) {
                Get-Content -LiteralPath $SmokeError | Write-Host
            }
            throw "$Description завершился с кодом $($SmokeProcess.ExitCode)"
        }
        $ProgressPath = Join-Path $DataDirectory "release-smoke-progress.txt"
        if (
            -not (Test-Path -LiteralPath $ProgressPath) -or
            (Get-Content -LiteralPath $ProgressPath -Tail 1) -ne "COMPLETE"
        ) {
            throw "$Description не записал финальный маркер COMPLETE"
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
}

function Invoke-InstallerSmoke {
    param([string]$InstallerPath)

    Remove-WorkspaceDirectory $InstallerSmokeRoot
    Remove-WorkspaceDirectory $InstallerSmokeData
    Remove-Item -LiteralPath $InstallerSmokeLog -Force -ErrorAction SilentlyContinue

    $PrimaryError = $null
    $Uninstaller = Join-Path $InstallerSmokeRoot "unins000.exe"
    try {
        Invoke-GuiProcessChecked "Тестово устанавливаем готовый Setup" $InstallerPath @(
            "/VERYSILENT",
            "/SUPPRESSMSGBOXES",
            "/NORESTART",
            "/RELEASESMOKE=1",
            "/DIR=$InstallerSmokeRoot",
            "/LOG=$InstallerSmokeLog"
        )
        $InstalledExe = Join-Path $InstallerSmokeRoot "MeThem.exe"
        $InstalledLegacyExe = Join-Path $InstallerSmokeRoot "MeThemRecorder.exe"
        if (-not (Test-Path -LiteralPath $InstalledExe)) {
            throw "Setup не создал ожидаемый файл: $InstalledExe"
        }
        if (-not (Test-Path -LiteralPath $InstalledLegacyExe)) {
            throw "Setup не создал ожидаемый legacy-файл: $InstalledLegacyExe"
        }
        if (-not (Test-Path -LiteralPath $Uninstaller)) {
            throw "Setup не создал ожидаемый деинсталлятор: $Uninstaller"
        }
        Invoke-FrozenSmoke `
            $InstalledExe `
            $InstallerSmokeRoot `
            $InstallerSmokeData `
            "Проверяем приложение, установленное из Setup"
        Invoke-FrozenSmoke `
            $InstalledLegacyExe `
            $InstallerSmokeRoot `
            (Join-Path $InstallerSmokeData "legacy-launcher") `
            "Проверяем переход со старого имени установленного приложения"
        # WaitForExit can beat the final Windows/antivirus executable-handle
        # release. Starting Inno uninstall in that window makes it report
        # success while leaving MeThem.exe or its legacy alias behind.
        Wait-FileUnlocked $InstalledExe
    }
    catch {
        $PrimaryError = $_
    }
    finally {
        if (Test-Path -LiteralPath $Uninstaller) {
            try {
                Invoke-GuiProcessChecked "Тестово удаляем установленное приложение" $Uninstaller @(
                    "/VERYSILENT",
                    "/SUPPRESSMSGBOXES",
                    "/NORESTART"
                )
            }
            catch {
                if ($null -eq $PrimaryError) {
                    $PrimaryError = $_
                }
                else {
                    Write-Warning "Дополнительно не удалось запустить smoke-деинсталлятор: $_"
                }
            }
        }
    }

    # Inno Setup can exit its uninstaller process before the final file
    # deletions complete, and antivirus inspection of a freshly executed image
    # can delay the MeThem.exe and legacy MeThemRecorder.exe removal by
    # seconds. Poll until both files are gone instead of trusting a fixed grace
    # period; a file that never disappears (e.g. deletion deferred to reboot)
    # still fails the build.
    foreach ($InstalledExe in @(
        (Join-Path $InstallerSmokeRoot "MeThem.exe"),
        (Join-Path $InstallerSmokeRoot "MeThemRecorder.exe")
    )) {
        if (-not (Wait-PathRemoved $InstalledExe -TimeoutSeconds 60)) {
            if ($null -eq $PrimaryError) {
                $PrimaryError = "Деинсталлятор не удалил приложение: $InstalledExe"
            }
        }
    }
    Remove-WorkspaceDirectory $InstallerSmokeRoot
    if ($null -ne $PrimaryError) {
        throw $PrimaryError
    }
}

if (-not (Test-Path -LiteralPath $Python)) {
    throw "Не найдено окружение .venv. Сначала запустите Install.cmd."
}
foreach ($RequiredPath in @(
    $SpecPath,
    $RuntimeSpecPath,
    $InstallerScript,
    $BuildRequirements,
    (Join-Path $ProjectRoot "BuildRelease.cmd"),
    (Join-Path $ProjectRoot "tools\freeze_patches.py"),
    (Join-Path $ProjectRoot "tools\build_runtime_pack.py"),
    (Join-Path $FrontendDir "package-lock.json")
)) {
    if (-not (Test-Path -LiteralPath $RequiredPath)) {
        throw "Не найден обязательный release-файл: $RequiredPath"
    }
}

$TotalSteps = 9
Write-Step 1 $TotalSteps "Проверка release-инструментов"
# A Windows PowerShell child launched through cmd can inherit PowerShell 7's
# module search paths. Load the utility module that belongs to this host.
$BuildUtilityModule = Join-Path $PSHOME "Modules\Microsoft.PowerShell.Utility\Microsoft.PowerShell.Utility.psd1"
Import-Module -Name $BuildUtilityModule -Force -ErrorAction Stop
$null = Get-Command "Microsoft.PowerShell.Utility\Get-FileHash" -ErrorAction Stop
$RunningApp = @(
    Get-Process -Name "MeThem", "MeThemRecorder" -ErrorAction SilentlyContinue
)
if ($RunningApp.Count -gt 0) {
    $ProcessIds = ($RunningApp.Id -join ", ")
    throw "Закройте Me/Them Recorder перед сборкой (PID: $ProcessIds)."
}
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
$Node = Get-Command "node.exe" -ErrorAction SilentlyContinue
if (-not $SkipTests -and -not $Node) {
    throw "Не найден node.exe. Для frontend-тестов нужен Node.js LTS."
}
$InnoCompiler = $null
if (-not $SkipInstaller) {
    $InnoCompiler = Find-InnoCompiler
    if (-not $InnoCompiler) {
        throw "ISCC.exe не найден. Установите Inno Setup 6/7 или используйте -SkipInstaller."
    }
    Write-Host "  Inno Setup: $InnoCompiler"
}

$FreezePatchScript = Join-Path $ProjectRoot "tools\freeze_patches.py"
$FreezeState = @(& $Python $FreezePatchScript check 2>&1)
$FreezeCheckExit = $LASTEXITCODE
if (
    $FreezeCheckExit -ne 1 -or
    @($FreezeState | Where-Object { $_ -like "PATCHED:*" }).Count -gt 0
) {
    $FreezeState | Write-Host
    throw "Release-окружение содержит незавершённые freeze-патчи. Выполните revert перед сборкой."
}
Write-Host "  Freeze-патчи: исходное окружение чистое"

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
[void](New-Item -ItemType Directory -Force -Path $RuntimeBuildCwd)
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
    $FrontendTests = @(Get-ChildItem `
        -LiteralPath (Join-Path $FrontendDir "tests") `
        -Filter "*.test.mjs" `
        -File | ForEach-Object { $_.FullName }
    )
    if ($FrontendTests.Count -eq 0) {
        throw "Не найдены frontend-тесты в frontend/tests"
    }
    # Run files serially, as in the documented command: parallel files
    # contend for the compiled-component lock and time out under load.
    # Keep the project-root working directory used by repository-relative fixtures.
    Invoke-Checked `
        "Запускаем frontend-тесты" `
        $Node.Source `
        (@("--test", "--test-concurrency=1") + $FrontendTests) `
        $ProjectRoot
}

$BundleBuildLabel = if ($SkipRuntime) {
    "PyInstaller: лёгкое приложение"
}
else {
    "PyInstaller: лёгкое приложение и Local Runtime"
}
Write-Step 5 $TotalSteps $BundleBuildLabel
$OldPyiConfig = $env:PYINSTALLER_CONFIG_DIR
$env:PYINSTALLER_CONFIG_DIR = Join-Path $BuildDir "pyinstaller-cache"

# Workaround for PyInstaller 6.x + Python 3.12 miscompiling module-level
# statements that rely on runtime name binding (pyinstaller/pyinstaller#8186 and
# the analogous torch._numpy vars() case). tools/freeze_patches.py rewrites the
# offending statements (scipy's bare "del obj" -> try/except; torch._numpy
# module-level vars()[..] -> globals()[..]) in the installed source and clears
# __pycache__ so PyInstaller recompiles the patched bytecode into the PYZ
# archive. Patches are always reverted afterward from the .freeze-bak backups.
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
        Invoke-Checked "Собираем лёгкое самостоятельное приложение" $Python $PyInstallerArguments

        $McpWorkDir = Join-Path $BuildDir "pyinstaller-work-mcp"
        $McpPyInstallerArguments = @(
            "-m", "PyInstaller", "--noconfirm", "--clean",
            "--distpath", $DistDir,
            "--workpath", $McpWorkDir,
            $McpSpecPath
        )
        Invoke-Checked "Собираем MCP-сервер" $Python $McpPyInstallerArguments

        if (-not $SkipRuntime) {
            $RuntimePyInstallerArguments = @(
                "-m", "PyInstaller",
                "--noconfirm",
                "--distpath", $RuntimeGpuDistDir,
                "--workpath", $RuntimeGpuWorkDir,
                $RuntimeSpecPath
            )
            if (-not $NoClean) {
                $RuntimePyInstallerArguments = @(
                    "-m", "PyInstaller", "--noconfirm", "--clean",
                    "--distpath", $RuntimeGpuDistDir,
                    "--workpath", $RuntimeGpuWorkDir,
                    $RuntimeSpecPath
                )
            }
            Invoke-Checked "Собираем CUDA Local Runtime" $Python $RuntimePyInstallerArguments $RuntimeBuildCwd

            if (-not (Test-Path -LiteralPath $RuntimeCpuPython)) {
                Invoke-Checked "Создаём отдельное CPU-окружение runtime" $Python @(
                    "-m", "venv", $RuntimeCpuVenv
                )
            }
            $CpuVersion = [string](& $RuntimeCpuPython -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')")
            if ($LASTEXITCODE -ne 0 -or $CpuVersion.Trim() -ne "3.12") {
                throw "CPU runtime venv создан не на Python 3.12."
            }
            Invoke-Checked "Обновляем инструменты CPU runtime" $RuntimeCpuPython @(
                "-m", "pip", "install", "--upgrade", "pip", "setuptools", "wheel"
            )
            Invoke-Checked "Устанавливаем CPU torch, torchaudio и torchvision" $RuntimeCpuPython @(
                "-m", "pip", "install",
                "--index-url", "https://download.pytorch.org/whl/cpu",
                "torch==2.8.0+cpu",
                "torchaudio==2.8.0+cpu",
                "torchvision==0.23.0+cpu"
            )
            Invoke-Checked "Устанавливаем зависимости CPU runtime" $RuntimeCpuPython @(
                "-m", "pip", "install", "-r", $Requirements
            )
            Invoke-Checked "Устанавливаем build-инструменты CPU runtime" $RuntimeCpuPython @(
                "-m", "pip", "install", "-r", $BuildRequirements
            )

            $CpuFreezePatched = $false
            & $RuntimeCpuPython $FreezePatchScript apply
            if ($LASTEXITCODE -ne 0) {
                throw "CPU runtime freeze-patch apply завершился с ошибкой."
            }
            $CpuFreezePatched = $true
            $OldCpuPyiConfig = $env:PYINSTALLER_CONFIG_DIR
            $env:PYINSTALLER_CONFIG_DIR = Join-Path $BuildDir "pyinstaller-cache-runtime-cpu"
            try {
                $CpuPyInstallerArguments = @(
                    "-m", "PyInstaller",
                    "--noconfirm",
                    "--distpath", $RuntimeCpuDistDir,
                    "--workpath", $RuntimeCpuWorkDir,
                    $RuntimeSpecPath
                )
                if (-not $NoClean) {
                    $CpuPyInstallerArguments = @(
                        "-m", "PyInstaller", "--noconfirm", "--clean",
                        "--distpath", $RuntimeCpuDistDir,
                        "--workpath", $RuntimeCpuWorkDir,
                        $RuntimeSpecPath
                    )
                }
                Invoke-Checked "Собираем CPU Local Runtime" $RuntimeCpuPython $CpuPyInstallerArguments $RuntimeBuildCwd
            }
            finally {
                if ($null -eq $OldCpuPyiConfig) {
                    Remove-Item Env:PYINSTALLER_CONFIG_DIR -ErrorAction SilentlyContinue
                }
                else {
                    $env:PYINSTALLER_CONFIG_DIR = $OldCpuPyiConfig
                }
                if ($CpuFreezePatched) {
                    & $RuntimeCpuPython $FreezePatchScript revert
                }
            }
        }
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
$BundleExe = Join-Path $BundleDir "MeThem.exe"
if (-not (Test-Path -LiteralPath $BundleExe)) {
    throw "PyInstaller не создал ожидаемый файл: $BundleExe"
}
$LegacyBundleExe = Join-Path $BundleDir "MeThemRecorder.exe"
Copy-Item -LiteralPath $BundleExe -Destination $LegacyBundleExe -Force
$McpBundleExe = Join-Path $DistDir "MeThemRecorder-mcp.exe"
if (-not (Test-Path -LiteralPath $McpBundleExe)) {
    throw "PyInstaller не создал ожидаемый файл: $McpBundleExe"
}
Copy-Item -Path $McpBundleExe -Destination $BundleDir -Force
$RuntimeGpuBundleDir = Join-Path $RuntimeGpuDistDir "MeThemLocalRuntime"
$RuntimeGpuBundleExe = Join-Path $RuntimeGpuBundleDir "MeThemLocalRuntime.exe"
$RuntimeCpuBundleDir = Join-Path $RuntimeCpuDistDir "MeThemLocalRuntime"
$RuntimeCpuBundleExe = Join-Path $RuntimeCpuBundleDir "MeThemLocalRuntime.exe"
if (-not $SkipRuntime) {
    foreach ($RuntimeExe in @($RuntimeGpuBundleExe, $RuntimeCpuBundleExe)) {
        if (-not (Test-Path -LiteralPath $RuntimeExe)) {
            throw "PyInstaller не создал ожидаемый runtime-файл: $RuntimeExe"
        }
    }
}

Write-Step 6 $TotalSteps "Smoke-тест готового EXE"
Invoke-FrozenSmoke `
    $BundleExe `
    $BundleDir `
    (Join-Path $BuildDir "smoke-data") `
    "Проверяем ресурсы, cloud и audio runtime лёгкого приложения"
Invoke-FrozenSmoke `
    $LegacyBundleExe `
    $BundleDir `
    (Join-Path $BuildDir "smoke-data-legacy") `
    "Проверяем совместимый запуск со старого имени EXE"

Write-Step 7 $TotalSteps "Smoke-тест и упаковка Local Runtime"
$RuntimeGpuVersion = [string](& $Python -c "from config import LOCAL_RUNTIME_VERSION; print(LOCAL_RUNTIME_VERSION)")
$RuntimeGpuVersion = $RuntimeGpuVersion.Trim()
$RuntimeCpuVersion = [string](& $Python -c "from config import LOCAL_RUNTIME_CPU_VERSION; print(LOCAL_RUNTIME_CPU_VERSION)")
$RuntimeCpuVersion = $RuntimeCpuVersion.Trim()
$RuntimeGpuAssetName = [string](& $Python -c "from config import LOCAL_RUNTIME_VERSION, local_runtime_asset_name; print(local_runtime_asset_name(LOCAL_RUNTIME_VERSION))")
$RuntimeGpuAssetName = $RuntimeGpuAssetName.Trim()
$RuntimeGpuIndexName = [string](& $Python -c "from config import LOCAL_RUNTIME_VERSION, local_runtime_index_name; print(local_runtime_index_name(LOCAL_RUNTIME_VERSION))")
$RuntimeGpuIndexName = $RuntimeGpuIndexName.Trim()
# LOCAL_RUNTIME_INDEX_ASSET remains the CUDA index compatibility alias.
$RuntimeCpuAssetName = [string](& $Python -c "from config import LOCAL_RUNTIME_CPU_VERSION, local_runtime_asset_name; print(local_runtime_asset_name(LOCAL_RUNTIME_CPU_VERSION))")
$RuntimeCpuAssetName = $RuntimeCpuAssetName.Trim()
$RuntimeCpuIndexName = [string](& $Python -c "from config import LOCAL_RUNTIME_CPU_VERSION, local_runtime_index_name; print(local_runtime_index_name(LOCAL_RUNTIME_CPU_VERSION))")
$RuntimeCpuIndexName = $RuntimeCpuIndexName.Trim()
$RuntimeGpuAssetNames = @()
$RuntimeCpuAssetNames = @()
$RuntimeAssetNames = @()
$RuntimeSmokeStatus = "published"
if ($SkipRuntime) {
    Write-Host "  Используем опубликованные immutable runtimes: $RuntimeGpuVersion и $RuntimeCpuVersion"
}
else {
    Invoke-GuiProcessChecked `
        "Проверяем CUDA Torch/WhisperX runtime" `
        $RuntimeGpuBundleExe `
        @("--smoke-test") `
        $RuntimeBuildCwd
    Invoke-Checked "Создаём версионированный Local Runtime archive" $Python @(
        (Join-Path $ProjectRoot "tools\build_runtime_pack.py"),
        $RuntimeGpuBundleDir,
        $ReleaseDir,
        "--device", "cuda"
    )
    $RuntimeGpuIndexPath = Join-Path $ReleaseDir $RuntimeGpuIndexName
    $RuntimeGpuIndex = Get-Content -Raw -LiteralPath $RuntimeGpuIndexPath | ConvertFrom-Json
    # RuntimeIndex.parts remains the authoritative ordered archive-part list.
    $RuntimeGpuAssetNames = @($RuntimeGpuIndexName) + @(
        $RuntimeGpuIndex.parts | ForEach-Object { [string]$_.name }
    )

    Invoke-GuiProcessChecked `
        "Проверяем CPU Torch/WhisperX runtime" `
        $RuntimeCpuBundleExe `
        @("--smoke-test") `
        $RuntimeBuildCwd
    Invoke-Checked "Создаём CPU Local Runtime archive" $Python @(
        (Join-Path $ProjectRoot "tools\build_runtime_pack.py"),
        $RuntimeCpuBundleDir,
        $ReleaseDir,
        "--device", "cpu"
    )
    $RuntimeCpuIndexPath = Join-Path $ReleaseDir $RuntimeCpuIndexName
    $RuntimeCpuIndex = Get-Content -Raw -LiteralPath $RuntimeCpuIndexPath | ConvertFrom-Json
    $RuntimeCpuAssetNames = @($RuntimeCpuIndexName) + @(
        $RuntimeCpuIndex.parts | ForEach-Object { [string]$_.name }
    )
    $RuntimeAssetNames = @($RuntimeGpuAssetNames) + @($RuntimeCpuAssetNames)
    foreach ($RuntimePublishedName in $RuntimeAssetNames) {
        $RuntimePublishedPath = Join-Path $ReleaseDir $RuntimePublishedName
        if (-not (Test-Path -LiteralPath $RuntimePublishedPath -PathType Leaf)) {
            throw "Не создан Local Runtime asset: $RuntimePublishedPath"
        }
        if ((Get-Item -LiteralPath $RuntimePublishedPath).Length -ge 2GB) {
            throw "Local Runtime asset превышает лимит GitHub Releases 2 ГиБ: $RuntimePublishedName"
        }
    }
    $RuntimeChecksumPath = Join-Path $ReleaseDir "LOCAL_RUNTIME_SHA256SUMS.txt"
    if (-not (Test-Path -LiteralPath $RuntimeChecksumPath -PathType Leaf)) {
        throw "Не создан Local Runtime checksum: $RuntimeChecksumPath"
    }
    $RuntimeSmokeStatus = "passed"
}
$RuntimeManifestAsset = if (-not $SkipRuntime -and $RuntimeAssetNames.Count -gt 1) {
    $null
}
else {
    $RuntimeGpuAssetName
}

Write-Step 8 $TotalSteps "Установщик"
$Artifacts = @()
$InstallerSmokeStatus = "skipped"
if (-not $SkipInstaller) {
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
else {
    Write-Host "  Установщик пропущен параметром -SkipInstaller" -ForegroundColor Yellow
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

Write-Step 9 $TotalSteps "Проверка установщика и контрольные суммы"
if (-not $SkipInstaller) {
    Invoke-InstallerSmoke $Installer
    $InstallerSmokeStatus = "passed"
}

if ($Artifacts.Count -gt 0) {
    $ChecksumPath = Join-Path $ReleaseDir "SHA256SUMS.txt"
    $Lines = foreach ($Artifact in $Artifacts) {
        $Hash = (Microsoft.PowerShell.Utility\Get-FileHash -Algorithm SHA256 -LiteralPath $Artifact).Hash.ToLowerInvariant()
        "$Hash  $([IO.Path]::GetFileName($Artifact))"
    }
    [IO.File]::WriteAllLines($ChecksumPath, $Lines, [Text.UTF8Encoding]::new($false))
    $Artifacts += $ChecksumPath
}

$IsCanonicalProfile = -not (
    $SkipTests -or $SkipFrontend -or $SkipInstaller -or $PortableZip -or $NoClean
)
$Manifest = [ordered]@{
    version = $Version
    built_at_utc = [DateTime]::UtcNow.ToString("o")
    bundle = $BundleDir
    release_profile = [ordered]@{
        name = if ($IsCanonicalProfile) { "canonical" } else { "diagnostic" }
        command = if ($IsCanonicalProfile) {
            "BuildRelease.cmd"
        }
        else {
            "tools/build_release.ps1"
        }
        clean = -not [bool]$NoClean
        frontend = -not [bool]$SkipFrontend
        tests = -not [bool]$SkipTests
        installer = -not [bool]$SkipInstaller
        runtime = if ($SkipRuntime) { "published" } else { "built" }
    }
    installer_policy = [ordered]@{
        scope = "current-user"
        default_directory = "%LOCALAPPDATA%\Programs\MeThemRecorder"
        directory_page = "always"
        reuse_previous_directory = $true
        ready_page_shows_directory = $true
        smoke_test = $InstallerSmokeStatus
    }
    local_runtime = [ordered]@{
        version = $RuntimeGpuVersion
        cpu_version = $RuntimeCpuVersion
        # A multipart build deletes the temporary unsplit archive after it is
        # split. The authoritative published set is always ``assets``.
        asset = $RuntimeManifestAsset
        index = $RuntimeGpuIndexName
        assets = @($RuntimeAssetNames)
        variants = @(
            [ordered]@{
                device = "cuda"
                version = $RuntimeGpuVersion
                index = $RuntimeGpuIndexName
                assets = @($RuntimeGpuAssetNames)
            },
            [ordered]@{
                device = "cpu"
                version = $RuntimeCpuVersion
                index = $RuntimeCpuIndexName
                assets = @($RuntimeCpuAssetNames)
            }
        )
        checksum = if ($SkipRuntime) { $null } else { "LOCAL_RUNTIME_SHA256SUMS.txt" }
        smoke_test = $RuntimeSmokeStatus
        smoke_tests = [ordered]@{
            cuda = $RuntimeSmokeStatus
            cpu = $RuntimeSmokeStatus
        }
    }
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
