param(
    [switch]$CheckOnly
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)

$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$VenvPath = Join-Path $ProjectRoot ".venv"
$VenvPython = Join-Path $VenvPath "Scripts\python.exe"
$RequirementsPath = Join-Path $ProjectRoot "requirements.txt"
$FrontendPath = Join-Path $ProjectRoot "frontend"
$FrontendPackage = Join-Path $FrontendPath "package.json"
$FrontendLock = Join-Path $FrontendPath "package-lock.json"
$ShortcutScript = Join-Path $PSScriptRoot "create_shortcut.ps1"
$ProjectShortcut = Join-Path $ProjectRoot "Me Them Recorder.lnk"

function Write-Step {
    param([int]$Number, [string]$Text)
    Write-Host ""
    Write-Host "[$Number/6] $Text" -ForegroundColor Cyan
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

if ($env:OS -ne "Windows_NT") {
    throw "Установщик предназначен для Windows 11."
}

foreach ($RequiredPath in @(
    $RequirementsPath,
    $FrontendPackage,
    $FrontendLock,
    $ShortcutScript
)) {
    if (-not (Test-Path -LiteralPath $RequiredPath)) {
        throw "Не найден обязательный файл проекта: $RequiredPath"
    }
}

Write-Step 1 "Проверка Python 3.12 и Node.js"
$PyLauncher = Get-Command "py.exe" -ErrorAction SilentlyContinue
if (-not $PyLauncher) {
    throw "Не найден Python Launcher. Установите Python 3.12 с python.org и включите опцию 'py launcher'."
}

$PythonVersion = [string](& $PyLauncher.Source -3.12 -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')" 2>$null)
if ($LASTEXITCODE -ne 0 -or $PythonVersion.Trim() -ne "3.12") {
    throw "Python 3.12 не найден. Установите именно Python 3.12 и повторите запуск."
}

$NpmCommand = Get-Command "npm.cmd" -ErrorAction SilentlyContinue
if (-not $NpmCommand) {
    throw "Не найден Node.js/npm. Установите актуальную LTS-версию Node.js с nodejs.org и повторите запуск."
}
Write-Host "  Python $PythonVersion и Node.js найдены."

if ($CheckOnly) {
    Write-Host ""
    Write-Host "Предварительная проверка пройдена. Установка не запускалась." -ForegroundColor Green
    exit 0
}

Write-Step 2 "Создание виртуального окружения"
if (-not (Test-Path -LiteralPath $VenvPython)) {
    Invoke-Checked "Создаём .venv" $PyLauncher.Source @("-3.12", "-m", "venv", $VenvPath)
}

$VenvVersion = [string](& $VenvPython -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')")
if ($LASTEXITCODE -ne 0 -or $VenvVersion.Trim() -ne "3.12") {
    throw "Существующая .venv создана не на Python 3.12. Удалите папку .venv и запустите Install.cmd снова."
}
# setuptools>=81 removed pkg_resources, which pinned ctranslate2 4.4.0 still imports.
Invoke-Checked "Обновляем pip" $VenvPython @("-m", "pip", "install", "--upgrade", "pip", "setuptools<80", "wheel")

Write-Step 3 "Установка PyTorch с CUDA 12.1"
Invoke-Checked "Устанавливаем torch и torchaudio" $VenvPython @(
    "-m", "pip", "install",
    "--index-url", "https://download.pytorch.org/whl/cu121",
    "torch==2.3.1+cu121",
    "torchaudio==2.3.1+cu121"
)

Write-Step 4 "Установка Python-зависимостей"
Invoke-Checked "Устанавливаем requirements.txt" $VenvPython @("-m", "pip", "install", "-r", $RequirementsPath)

Write-Step 5 "Сборка интерфейса"
Invoke-Checked "Устанавливаем frontend-зависимости" $NpmCommand.Source @("ci") $FrontendPath
Invoke-Checked "Собираем frontend" $NpmCommand.Source @("run", "build") $FrontendPath

Write-Step 6 "Создание ярлыков с логотипом"
$CreatedProjectShortcut = & $ShortcutScript -ShortcutPath $ProjectShortcut
$CreatedDesktopShortcut = & $ShortcutScript
Write-Host "  В проекте: $CreatedProjectShortcut"
Write-Host "  На рабочем столе: $CreatedDesktopShortcut"

Write-Host ""
Write-Host "Установка Me/Them Recorder завершена." -ForegroundColor Green
