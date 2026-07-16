param(
    [string]$ShortcutPath = ""
)

$ErrorActionPreference = "Stop"
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$PythonwPath = Join-Path $ProjectRoot ".venv\Scripts\pythonw.exe"
$AppPath = Join-Path $ProjectRoot "app.py"
$IconPath = Join-Path $ProjectRoot "frontend\src\assets\logo.ico"

foreach ($RequiredPath in @($PythonwPath, $AppPath, $IconPath)) {
    if (-not (Test-Path -LiteralPath $RequiredPath)) {
        throw "Required file not found: $RequiredPath"
    }
}

if ([string]::IsNullOrWhiteSpace($ShortcutPath)) {
    $Desktop = [Environment]::GetFolderPath("Desktop")
    $ShortcutPath = Join-Path $Desktop "Me Them Recorder.lnk"
}

$Shell = New-Object -ComObject WScript.Shell
$Shortcut = $Shell.CreateShortcut($ShortcutPath)
$Shortcut.TargetPath = $PythonwPath
$Shortcut.Arguments = '"' + $AppPath + '"'
$Shortcut.WorkingDirectory = $ProjectRoot
$Shortcut.IconLocation = "$IconPath,0"
$Shortcut.Description = "Запись и транскрипция встреч"
$Shortcut.Save()

[void][Runtime.InteropServices.Marshal]::ReleaseComObject($Shortcut)
[void][Runtime.InteropServices.Marshal]::ReleaseComObject($Shell)
Write-Output $ShortcutPath
