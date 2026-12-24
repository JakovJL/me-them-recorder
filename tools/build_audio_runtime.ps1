param(
    [ValidateSet('Debug', 'Release')][string]$Configuration = 'Release',
    [string]$Toolchain = '',
    [switch]$Test
)
$ErrorActionPreference = 'Stop'
$audioProjectRoot = Split-Path -Parent $PSScriptRoot
$audioCargo = Get-Command cargo -ErrorAction SilentlyContinue
if ($audioCargo) { $audioCargoPath = $audioCargo.Source }
else { $audioCargoPath = Join-Path $env:USERPROFILE '.cargo/bin/cargo.exe' }
if (-not (Test-Path -LiteralPath $audioCargoPath)) { throw 'Install Rust with rustup before building the audio runtime.' }

# Keep every compiled artifact in the repository's existing ignored build root.
$env:CARGO_TARGET_DIR = Join-Path $audioProjectRoot 'build/audio-runtime'
# A portable LLVM-MinGW is sufficient on machines without Visual Studio.
# This is only a build-process PATH change; the script installs nothing.
$audioPortableTools = Get-ChildItem (Join-Path $audioProjectRoot 'build/rust-toolchain') -Directory -ErrorAction SilentlyContinue |
    Where-Object Name -Like 'llvm-mingw-*-ucrt-x86_64' | Sort-Object Name -Descending | Select-Object -First 1
if ($audioPortableTools) {
    $audioToolsBin = Join-Path $audioPortableTools.FullName 'bin'
    $env:PATH = "$audioToolsBin;$env:PATH"
    # Keep compiler, unwind runtime and UCRT from the same LLVM ABI. Mixing
    # the GNU/MSVCRT std with this UCRT toolchain is not supported.
    if (-not $Toolchain) { $Toolchain = 'stable-x86_64-pc-windows-gnullvm' }
    $env:CARGO_TARGET_X86_64_PC_WINDOWS_GNULLVM_LINKER = Join-Path $audioToolsBin 'x86_64-w64-mingw32-clang.exe'
}
$audioCargoPrefix = @()
if ($Toolchain) { $audioCargoPrefix = @("+$Toolchain") }
$audioManifest = Join-Path $audioProjectRoot 'audio-runtime/Cargo.toml'
if ($Test) {
    & $audioCargoPath @audioCargoPrefix test --locked --manifest-path $audioManifest
    if ($LASTEXITCODE -ne 0) { throw 'Audio runtime tests failed.' }
}
$audioBuildArguments = @('build', '--locked', '--manifest-path', $audioManifest)
if ($Configuration -eq 'Release') { $audioBuildArguments += '--release' }
& $audioCargoPath @audioCargoPrefix @audioBuildArguments
if ($LASTEXITCODE -ne 0) { throw 'Audio runtime build failed.' }
$audioProfile = $Configuration.ToLowerInvariant()
Write-Output (Join-Path $env:CARGO_TARGET_DIR "$audioProfile/MeThemAudio.exe")
