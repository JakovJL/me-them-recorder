param(
    [string]$Repository = "JakovJL/me-them-recorder-releases"
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)

$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$ReleaseDir = Join-Path $ProjectRoot "release"
$ManifestPath = Join-Path $ReleaseDir "release-manifest.json"
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$MaxAssetBytes = 2GB

function Invoke-Gh {
    param([string[]]$Arguments)
    & gh @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "gh завершился с кодом ${LASTEXITCODE}: gh $($Arguments -join ' ')"
    }
}

if (-not (Get-Command "gh" -ErrorAction SilentlyContinue)) {
    throw "GitHub CLI (gh) не найден."
}
if (-not (Test-Path -LiteralPath $ManifestPath)) {
    throw "Сначала выполните каноническую сборку: BuildRelease.cmd"
}
$Manifest = Get-Content -Raw -LiteralPath $ManifestPath | ConvertFrom-Json
if ($Manifest.release_profile.name -ne "canonical") {
    throw "Публиковать можно только runtime из canonical release manifest."
}
if ($Manifest.local_runtime.smoke_test -ne "passed") {
    throw "Local Runtime smoke-test не отмечен как passed."
}
$RuntimeVersion = [string](& $Python -c "from config import LOCAL_RUNTIME_VERSION; print(LOCAL_RUNTIME_VERSION)")
$RuntimeCpuVersion = [string](& $Python -c "from config import LOCAL_RUNTIME_CPU_VERSION; print(LOCAL_RUNTIME_CPU_VERSION)")
$RuntimeTag = [string](& $Python -c "from config import LOCAL_RUNTIME_RELEASE_TAG; print(LOCAL_RUNTIME_RELEASE_TAG)")
$RuntimeIndexName = [string](& $Python -c "from config import LOCAL_RUNTIME_VERSION, local_runtime_index_name; print(local_runtime_index_name(LOCAL_RUNTIME_VERSION))")
$RuntimeCpuIndexName = [string](& $Python -c "from config import LOCAL_RUNTIME_CPU_VERSION, local_runtime_index_name; print(local_runtime_index_name(LOCAL_RUNTIME_CPU_VERSION))")
$RuntimeVersion = $RuntimeVersion.Trim()
$RuntimeCpuVersion = $RuntimeCpuVersion.Trim()
$RuntimeTag = $RuntimeTag.Trim()
$RuntimeIndexName = $RuntimeIndexName.Trim()
$RuntimeCpuIndexName = $RuntimeCpuIndexName.Trim()
if (
    $Manifest.local_runtime.version -ne $RuntimeVersion -or
    $Manifest.local_runtime.cpu_version -ne $RuntimeCpuVersion -or
    $Manifest.local_runtime.index -ne $RuntimeIndexName
) {
    throw "Runtime manifest не совпадает с config.py."
}
$RuntimeAssetNames = @($Manifest.local_runtime.assets)
$RuntimeVariants = @($Manifest.local_runtime.variants)
if ($RuntimeVariants.Count -ne 2) {
    throw "Runtime manifest должен содержать CUDA и CPU варианты."
}
$VariantByDevice = @{}
foreach ($Variant in $RuntimeVariants) {
    $VariantByDevice[[string]$Variant.device] = $Variant
}
foreach ($Expected in @(
    @{ device = "cuda"; version = $RuntimeVersion; index = $RuntimeIndexName },
    @{ device = "cpu"; version = $RuntimeCpuVersion; index = $RuntimeCpuIndexName }
)) {
    $Variant = $VariantByDevice[$Expected.device]
    if (
        $null -eq $Variant -or
        [string]$Variant.version -ne $Expected.version -or
        [string]$Variant.index -ne $Expected.index
    ) {
        throw "Runtime manifest не содержит корректный вариант $($Expected.device)."
    }
}
if (
    $RuntimeAssetNames.Count -lt 4 -or
    $RuntimeAssetNames -notcontains $RuntimeIndexName -or
    $RuntimeAssetNames -notcontains $RuntimeCpuIndexName
) {
    throw "Runtime manifest не содержит оба index и части архивов."
}
$ChecksumPath = Join-Path $ReleaseDir "LOCAL_RUNTIME_SHA256SUMS.txt"
foreach ($Path in @($RuntimeAssetNames | ForEach-Object { Join-Path $ReleaseDir $_ }) + @($ChecksumPath)) {
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        throw "Отсутствует runtime asset: $Path"
    }
}
$ChecksumLines = @(Get-Content -LiteralPath $ChecksumPath)
$RuntimePaths = @()
foreach ($RuntimeAssetName in $RuntimeAssetNames) {
    $RuntimeAsset = Join-Path $ReleaseDir $RuntimeAssetName
    if ((Get-Item -LiteralPath $RuntimeAsset).Length -ge $MaxAssetBytes) {
        throw "Local Runtime asset превышает лимит GitHub Releases 2 ГиБ: $RuntimeAssetName"
    }
    $ExpectedLine = $ChecksumLines |
        Where-Object { $_ -match "\s+$([regex]::Escape($RuntimeAssetName))$" } |
        Select-Object -First 1
    if (-not $ExpectedLine) {
        throw "LOCAL_RUNTIME_SHA256SUMS.txt не содержит $RuntimeAssetName"
    }
    $ExpectedHash = ($ExpectedLine -split '\s+', 2)[0].ToLowerInvariant()
    $ActualHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $RuntimeAsset).Hash.ToLowerInvariant()
    if ($ExpectedHash -ne $ActualHash) {
        throw "SHA-256 Local Runtime не совпадает для $RuntimeAssetName."
    }
    $RuntimePaths += $RuntimeAsset
}

$ErrorActionPreference = "Continue"
& gh release view $RuntimeTag --repo $Repository *> $null
$Exists = $LASTEXITCODE -eq 0
$ErrorActionPreference = "Stop"
if ($Exists) {
    throw "Runtime release $RuntimeTag уже существует. Для изменения runtime увеличьте LOCAL_RUNTIME_VERSION/tag."
}

$Notes = @"
Optional Me/Them Recorder Local Runtime $RuntimeVersion.

Contains pinned CUDA and CPU Torch/WhisperX execution variants plus pyannote.
The application downloads the selected variant only after explicit user consent
and verifies every index, part, and aggregate SHA-256 checksum before installation.
"@
Invoke-Gh (@(
    "release", "create", $RuntimeTag
) + $RuntimePaths + @(
    $ChecksumPath,
    "--repo", $Repository,
    "--title", "Me/Them Recorder Local Runtime $RuntimeVersion",
    "--notes", $Notes,
    "--latest=false"
))

Write-Host "Local Runtime $RuntimeTag опубликован." -ForegroundColor Green
