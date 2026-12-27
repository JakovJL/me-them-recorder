param([switch]$Build, [switch]$RawMic)
$ErrorActionPreference = 'Stop'
$audioLaunchRoot = Split-Path -Parent $PSScriptRoot
if ($Build) { & (Join-Path $PSScriptRoot 'build_audio_runtime.ps1') -Test }
$audioLaunchBinary = Join-Path $audioLaunchRoot 'build/audio-runtime/release/MeThemAudio.exe'
$audioLaunchPython = Join-Path $audioLaunchRoot '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $audioLaunchBinary)) { throw 'Build the Rust audio runtime first, or run this script with -Build.' }
if (-not (Test-Path -LiteralPath $audioLaunchPython)) { throw 'The project Python environment is missing.' }
$audioPreviousBackend = $env:ME_THEM_AUDIO_BACKEND
$audioPreviousRuntime = $env:ME_THEM_AUDIO_RUNTIME
$audioPreviousRawMic = $env:ME_THEM_AUDIO_MIC_RAW
try {
    $env:ME_THEM_AUDIO_BACKEND = 'rust'
    $env:ME_THEM_AUDIO_RUNTIME = $audioLaunchBinary
    # BUG-102 experiment: a raw microphone skips its optional effects, echo
    # cancellation included, so laptop speakers may leak into the "me" track.
    $env:ME_THEM_AUDIO_MIC_RAW = if ($RawMic) { '1' } else { '' }
    Write-Output "Starting the source app from $audioLaunchRoot with experimental Rust capture."
    if ($RawMic) { Write-Output 'Microphone: raw stream, without echo cancellation or noise suppression.' }
    Write-Output 'Close an already-running instance first; restoring it does not change its audio backend.'
    & $audioLaunchPython (Join-Path $audioLaunchRoot 'app.py')
    if ($LASTEXITCODE -ne 0) { throw "The application exited with code $LASTEXITCODE." }
}
finally {
    $env:ME_THEM_AUDIO_BACKEND = $audioPreviousBackend
    $env:ME_THEM_AUDIO_RUNTIME = $audioPreviousRuntime
    $env:ME_THEM_AUDIO_MIC_RAW = $audioPreviousRawMic
}
