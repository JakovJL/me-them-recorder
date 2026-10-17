param(
    [string]$BuildDir = "build/live-runtime",
    [string]$OutputDir = "release/live-runtime",
    [bool]$Vulkan = $true,
    # msvc keeps the historical VS-generator artifact (needs an installed
    # VS C++ toolchain). llvm reproduces the livefix4 artifact with the
    # hash-verified portable LLVM-MinGW toolchain when no VS is available;
    # both produce the same protocol and the same delay-loaded Vulkan
    # contract (lld --delayload replaces MSVC's /DELAYLOAD).
    [ValidateSet("msvc", "llvm")][string]$Toolchain = "msvc",
    [string]$LlvmToolchainBin = "",
    [string]$CMakePath = "",
    [string]$NinjaPath = ""
)

$ErrorActionPreference = "Stop"
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$sourceDir = Join-Path $repoRoot "live-runtime"
$resolvedBuild = [IO.Path]::GetFullPath((Join-Path $repoRoot $BuildDir))
$resolvedOutput = [IO.Path]::GetFullPath((Join-Path $repoRoot $OutputDir))
$runtimeVersion = "transcribe-cpp-0.2.3-63a44d9-protocol-1-livefix4"
$assetName = "MeThemRecorder-LiveRuntime-$runtimeVersion.zip"
$indexName = "MeThemRecorder-LiveRuntime-$runtimeVersion.index.json"
$releaseTag = "live-runtime-v1"
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)

$cmake = if ($CMakePath) { $CMakePath } else { "cmake" }
if (-not (Get-Command $cmake -ErrorAction SilentlyContinue) -and -not ($CMakePath -and (Test-Path $CMakePath))) {
    throw "CMake 3.24+ is required to build the Live Runtime."
}
if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    throw "Git is required so CMake can fetch the pinned transcribe.cpp revision."
}

$vulkanValue = if ($Vulkan) { "ON" } else { "OFF" }
if ($Toolchain -eq "llvm") {
    if (-not $LlvmToolchainBin -or -not (Test-Path (Join-Path $LlvmToolchainBin "x86_64-w64-mingw32-clang.exe"))) {
        throw "-Toolchain llvm requires -LlvmToolchainBin pointing at the llvm-mingw 'bin' directory."
    }
    if ($Vulkan -and -not ($env:VULKAN_SDK -or (Get-Command glslangValidator -ErrorAction SilentlyContinue))) {
        throw "-Vulkan `$true needs the Vulkan SDK (VULKAN_SDK / glslangValidator) for shader compilation."
    }
    if (-not $NinjaPath -or -not (Test-Path $NinjaPath)) {
        throw "-Toolchain llvm requires -NinjaPath; the nested vulkan-shaders-gen project also needs ninja on PATH."
    }
    # The nested vulkan-shaders-gen ExternalProject re-invokes cmake with
    # -GNinja and resolves compilers through PATH, so both directories must
    # be visible to the whole build, not just the top-level configure.
    $env:PATH = "$LlvmToolchainBin;$(Split-Path -Parent $NinjaPath);$env:PATH"
    $clang = Join-Path $LlvmToolchainBin "x86_64-w64-mingw32-clang.exe"
    $clangxx = Join-Path $LlvmToolchainBin "x86_64-w64-mingw32-clang++.exe"
    # -static avoids any MinGW runtime dependency; --delayload keeps the
    # published contract that the exe starts on machines with no Vulkan
    # loader at all and falls back to the CPU backend.
    $delay = if ($Vulkan) { " -Wl,--delayload,vulkan-1.dll" } else { "" }
    & $cmake -S $sourceDir -B $resolvedBuild -G Ninja `
        "-DCMAKE_BUILD_TYPE=Release" `
        "-DCMAKE_C_COMPILER=$clang" "-DCMAKE_CXX_COMPILER=$clangxx" `
        "-DCMAKE_MAKE_PROGRAM=$NinjaPath" `
        "-DME_THEM_LIVE_VULKAN=$vulkanValue" `
        "-DCMAKE_EXE_LINKER_FLAGS=-static$delay"
    if ($LASTEXITCODE -ne 0) { throw "Live Runtime configure failed." }
    & $cmake --build $resolvedBuild --target MeThemLiveRuntime --parallel
    if ($LASTEXITCODE -ne 0) { throw "Live Runtime build failed." }
} else {
    & $cmake -S $sourceDir -B $resolvedBuild -A x64 "-DME_THEM_LIVE_VULKAN=$vulkanValue"
    if ($LASTEXITCODE -ne 0) { throw "Live Runtime configure failed." }
    & $cmake --build $resolvedBuild --config Release --target MeThemLiveRuntime
    if ($LASTEXITCODE -ne 0) { throw "Live Runtime build failed." }
}

$executable = Get-ChildItem -LiteralPath $resolvedBuild -Recurse -Filter "MeThemLiveRuntime.exe" |
    Where-Object { $_.FullName -notmatch "[\\/]package-stage[\\/]" } |
    Sort-Object { if ($_.FullName -match "[\\/]Release[\\/]") { 0 } else { 1 } } |
    Select-Object -First 1
if (-not $executable) { throw "Built MeThemLiveRuntime.exe was not found." }

New-Item -ItemType Directory -Force -Path $resolvedOutput | Out-Null
$stage = Join-Path $resolvedBuild "package-stage"
$stageFull = [IO.Path]::GetFullPath($stage)
if (-not $stageFull.StartsWith($resolvedBuild, [StringComparison]::OrdinalIgnoreCase)) {
    throw "Refusing to clean a staging path outside the build directory."
}
if (Test-Path -LiteralPath $stageFull) { Remove-Item -LiteralPath $stageFull -Recurse -Force }
New-Item -ItemType Directory -Path $stageFull | Out-Null
Copy-Item -LiteralPath $executable.FullName -Destination (Join-Path $stageFull "MeThemLiveRuntime.exe")

$stagedExe = Join-Path $stageFull "MeThemLiveRuntime.exe"
$exeHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $stagedExe).Hash.ToLowerInvariant()
$manifest = [ordered]@{
    runtime_version = $runtimeVersion
    protocol_version = 1
    executable = "MeThemLiveRuntime.exe"
    capabilities = @("streaming", "multi-session", "offline", "cpu", "offline-context") + $(if ($Vulkan) { @("vulkan") } else { @() })
    transcribe_commit = "63a44d9239d610b3908e8a66b384924cd4a77217"
    files = @([ordered]@{
        path = "MeThemLiveRuntime.exe"
        size = (Get-Item -LiteralPath $stagedExe).Length
        sha256 = $exeHash
    })
}
$manifestJson = $manifest | ConvertTo-Json -Depth 6
[IO.File]::WriteAllText((Join-Path $stageFull "runtime-manifest.json"), $manifestJson, $utf8NoBom)

$assetPath = Join-Path $resolvedOutput $assetName
if (Test-Path -LiteralPath $assetPath) { Remove-Item -LiteralPath $assetPath -Force }
Compress-Archive -Path (Join-Path $stageFull "*") -DestinationPath $assetPath -CompressionLevel Optimal
$assetHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $assetPath).Hash.ToLowerInvariant()
$assetSize = (Get-Item -LiteralPath $assetPath).Length
$index = [ordered]@{
    runtime_version = $runtimeVersion
    protocol_version = 1
    url = "https://github.com/JakovJL/me-them-recorder-releases/releases/download/$releaseTag/$assetName"
    size = $assetSize
    sha256 = $assetHash
}
$indexJson = $index | ConvertTo-Json -Depth 4
[IO.File]::WriteAllText((Join-Path $resolvedOutput $indexName), $indexJson, $utf8NoBom)

Write-Output "Live Runtime package: $assetPath"
Write-Output "Release index: $(Join-Path $resolvedOutput $indexName)"
