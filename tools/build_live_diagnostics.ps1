param(
    [string]$Python = ".venv\Scripts\python.exe",
    [string]$OutputDir = "release\live-diagnostics",
    [switch]$SkipExecutableBuild
)
$ErrorActionPreference = "Stop"
$repoRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot ".."))
$output = if ([IO.Path]::IsPathRooted($OutputDir)) { [IO.Path]::GetFullPath($OutputDir) } else { [IO.Path]::GetFullPath((Join-Path $repoRoot $OutputDir)) }
$pythonPath = if ([IO.Path]::IsPathRooted($Python)) { [IO.Path]::GetFullPath($Python) } else { [IO.Path]::GetFullPath((Join-Path $repoRoot $Python)) }
if (-not (Test-Path -LiteralPath $pythonPath -PathType Leaf)) {
    throw "Project Python was not found: $pythonPath"
}

$versionScript = @'
import sys
sys.path.insert(0, sys.argv[1])
import config
print(config.APP_VERSION)
print(config.LIVE_RUNTIME_VERSION)
'@
$previousEap = $ErrorActionPreference
$ErrorActionPreference = "Continue"
Push-Location -LiteralPath $repoRoot
try {
    $versionLines = @($versionScript | & $pythonPath - $repoRoot)
    $versionExit = $LASTEXITCODE
} finally {
    Pop-Location
    $ErrorActionPreference = $previousEap
}
if ($versionExit -ne 0) {
    throw "Could not read APP_VERSION and LIVE_RUNTIME_VERSION from config.py with $pythonPath"
}
$versionLines = @($versionLines | ForEach-Object { ([string]$_).Trim() } | Where-Object { $_ })
if ($versionLines.Count -ne 2) {
    throw "Expected two version lines from config.py, got $($versionLines.Count)"
}
$appVersion = $versionLines[0]
$runtimeVersion = $versionLines[1]

function Assert-SafeVersionSegment([string]$Value, [string]$Label) {
    if (-not $Value -or $Value -ne $Value.Trim()) {
        throw "$Label must be a single non-empty path segment"
    }
    if ($Value -eq "." -or $Value -eq ".." -or $Value -match '[^A-Za-z0-9._-]' -or $Value -match '\.\.') {
        throw "$Label is not a safe single directory segment: $Value"
    }
}
Assert-SafeVersionSegment $appVersion "APP_VERSION"
Assert-SafeVersionSegment $runtimeVersion "LIVE_RUNTIME_VERSION"

$build = Join-Path $repoRoot "build\live-diagnostics\pyinstaller"
New-Item -ItemType Directory -Force -Path $output, $build | Out-Null

$fixture = Join-Path $output "jfk.wav"
$expectedFixtureHash = "59dfb9a4acb36fe2a2affc14bacbee2920ff435cb13cc314a08c13f66ba7860e"
if (-not (Test-Path -LiteralPath $fixture -PathType Leaf)) {
    Invoke-WebRequest -UseBasicParsing -Uri "https://raw.githubusercontent.com/handy-computer/transcribe.cpp/63a44d9239d610b3908e8a66b384924cd4a77217/samples/jfk.wav" -OutFile $fixture
}
if ((Get-FileHash -LiteralPath $fixture -Algorithm SHA256).Hash.ToLowerInvariant() -ne $expectedFixtureHash) {
    throw "Public fixture SHA-256 mismatch"
}

if (-not $SkipExecutableBuild) {
    & $pythonPath -m PyInstaller --noconfirm --onefile --name MeThemLiveDiagnostics --paths $repoRoot --distpath $output --workpath $build --specpath $build --exclude-module torch --exclude-module whisperx --exclude-module pyannote --exclude-module tensorflow --exclude-module matplotlib --exclude-module pandas (Join-Path $repoRoot "tools\live_benchmark.py")
    if ($LASTEXITCODE -ne 0) { throw "Diagnostic executable build failed" }
}
$executable = Join-Path $output "MeThemLiveDiagnostics.exe"
if (-not (Test-Path -LiteralPath $executable -PathType Leaf)) { throw "Diagnostic executable is missing" }

$readmeSource = Join-Path $repoRoot "tools\live_diagnostics\README.md"
if (-not (Test-Path -LiteralPath $readmeSource -PathType Leaf)) { throw "Diagnostic README.md is missing" }
Copy-Item -LiteralPath (Join-Path $repoRoot "tools\live_diagnostics\Run.ps1"), (Join-Path $repoRoot "tools\live_diagnostics\Diagnose.cmd") -Destination $output -Force
Copy-Item -LiteralPath $readmeSource -Destination (Join-Path $output "README.txt") -Force

$reference = "And so my fellow Americans ask not what your country can do for you ask what you can do for your country"
$utf8 = New-Object System.Text.UTF8Encoding($false)
$rows = @("me", "them") | ForEach-Object { @{audio="jfk.wav"; reference=$reference; language="en"; mode="call"; channel=$_} | ConvertTo-Json -Compress }
[IO.File]::WriteAllLines((Join-Path $output "paired.jsonl"), [string[]]$rows, $utf8)
[IO.File]::WriteAllText((Join-Path $output "runtime-version.txt"), $runtimeVersion, $utf8)

$names = @("MeThemLiveDiagnostics.exe", "Run.ps1", "Diagnose.cmd", "README.txt", "jfk.wav", "paired.jsonl", "runtime-version.txt")
foreach ($name in $names) {
    if (-not (Test-Path -LiteralPath (Join-Path $output $name) -PathType Leaf)) {
        throw "Package file is missing: $name"
    }
}
$checksums = foreach ($name in $names) { "{0}  {1}" -f (Get-FileHash -LiteralPath (Join-Path $output $name) -Algorithm SHA256).Hash.ToLowerInvariant(), $name }
[IO.File]::WriteAllLines((Join-Path $output "SHA256SUMS.txt"), [string[]]$checksums, $utf8)

$paths = @($names + "SHA256SUMS.txt") | ForEach-Object { Join-Path $output $_ }
$zip = Join-Path $output ("MeThemLiveDiagnostics-" + $appVersion + ".zip")
Compress-Archive -LiteralPath $paths -DestinationPath $zip -Force
[ordered]@{
    zip=$zip
    bytes=(Get-Item -LiteralPath $zip).Length
    sha256=(Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash.ToLowerInvariant()
    app_version=$appVersion
    runtime_version=$runtimeVersion
} | ConvertTo-Json -Compress
