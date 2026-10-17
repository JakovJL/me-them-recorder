param(
    [string]$Python = ".venv\Scripts\python.exe",
    [string]$OutputDir = "scratch/nemotron-performance/portable",
    [switch]$SkipExecutableBuild
)
$ErrorActionPreference = "Stop"
$repoRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot ".."))
$output = if ([IO.Path]::IsPathRooted($OutputDir)) { [IO.Path]::GetFullPath($OutputDir) } else { [IO.Path]::GetFullPath((Join-Path $repoRoot $OutputDir)) }
$pythonPath = if ([IO.Path]::IsPathRooted($Python)) { $Python } else { Join-Path $repoRoot $Python }
New-Item -ItemType Directory -Force -Path $output | Out-Null
$build = Join-Path $output "..\pyinstaller"
$fixture = Join-Path $output "jfk.wav"
if (-not (Test-Path -LiteralPath $fixture)) {
    Invoke-WebRequest -UseBasicParsing -Uri "https://raw.githubusercontent.com/handy-computer/transcribe.cpp/63a44d9239d610b3908e8a66b384924cd4a77217/samples/jfk.wav" -OutFile $fixture
}
if ((Get-FileHash -LiteralPath $fixture).Hash.ToLower() -ne "59dfb9a4acb36fe2a2affc14bacbee2920ff435cb13cc314a08c13f66ba7860e") {
    throw "Public fixture SHA-256 mismatch"
}
if (-not $SkipExecutableBuild) {
    & $pythonPath -m PyInstaller --noconfirm --onefile --name MeThemLiveDiagnostics --paths $repoRoot --distpath $output --workpath $build --specpath $build --exclude-module torch --exclude-module whisperx --exclude-module pyannote --exclude-module tensorflow --exclude-module matplotlib --exclude-module pandas (Join-Path $repoRoot "tools\live_benchmark.py")
    if ($LASTEXITCODE -ne 0) { throw "Diagnostic executable build failed" }
}
$executable = Join-Path $output "MeThemLiveDiagnostics.exe"
if (-not (Test-Path -LiteralPath $executable)) { throw "Diagnostic executable is missing" }
Copy-Item -LiteralPath (Join-Path $repoRoot "tools\live_diagnostics\Run.ps1"), (Join-Path $repoRoot "tools\live_diagnostics\Diagnose.cmd") -Destination $output -Force
Copy-Item -LiteralPath (Join-Path $repoRoot "tools\live_diagnostics\README.ru.txt") -Destination (Join-Path $output "README.txt") -Force
$reference = "And so my fellow Americans ask not what your country can do for you ask what you can do for your country"
$rows = @("me", "them") | ForEach-Object { @{audio="jfk.wav"; reference=$reference; language="en"; mode="call"; channel=$_} | ConvertTo-Json -Compress }
$utf8 = New-Object System.Text.UTF8Encoding($false)
[IO.File]::WriteAllLines((Join-Path $output "paired.jsonl"), [string[]]$rows, $utf8)
$names = @("MeThemLiveDiagnostics.exe", "Run.ps1", "Diagnose.cmd", "README.txt", "jfk.wav", "paired.jsonl")
$checksums = foreach ($name in $names) { "{0}  {1}" -f (Get-FileHash -LiteralPath (Join-Path $output $name)).Hash.ToLower(), $name }
[IO.File]::WriteAllLines((Join-Path $output "SHA256SUMS.txt"), [string[]]$checksums, $utf8)
$paths = @($names + "SHA256SUMS.txt") | ForEach-Object { Join-Path $output $_ }
$zip = Join-Path (Split-Path $output -Parent) "MeThemLiveDiagnostics-20261016.zip"
Compress-Archive -LiteralPath $paths -DestinationPath $zip -Force
[ordered]@{zip=$zip; bytes=(Get-Item -LiteralPath $zip).Length; sha256=(Get-FileHash -LiteralPath $zip).Hash.ToLower()} | ConvertTo-Json -Compress
