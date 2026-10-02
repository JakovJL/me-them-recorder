param(
    [Parameter(Mandatory = $true)]
    [string]$NotesFile,
    [string]$Repository = "JakovJL/me-them-recorder-releases"
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)

$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$ReleaseDir = Join-Path $ProjectRoot "release"
$ManifestPath = Join-Path $ReleaseDir "release-manifest.json"
$ConfigPath = Join-Path $ProjectRoot "config.py"
$NotesPath = (Resolve-Path -LiteralPath $NotesFile).Path
$MaxAssetBytes = 2GB
$WarnAssetBytes = [int64](1.8 * 1GB)

function Invoke-Gh {
    param([string[]]$Arguments)
    & gh @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "gh завершился с кодом ${LASTEXITCODE}: gh $($Arguments -join ' ')"
    }
}

function Test-GhReleaseExists {
    param(
        [string]$ReleaseTag,
        [string]$ReleaseRepository
    )
    # A missing release is the expected success path for a first publish.
    # Windows PowerShell promotes native stderr to an ErrorRecord when the
    # global preference is Stop, so isolate this probe with Continue and let
    # the subsequent create command remain the authoritative race-safe gate.
    $ErrorActionPreference = "Continue"
    & gh release view $ReleaseTag --repo $ReleaseRepository *> $null
    return $LASTEXITCODE -eq 0
}

function Get-RepoContentSha {
    param(
        [string]$ReleaseRepository,
        [string]$Path
    )
    # Absent content is the expected first-publish path; isolate the probe
    # from the global Stop preference exactly like Test-GhReleaseExists.
    $ErrorActionPreference = "Continue"
    $Sha = & gh api "repos/$ReleaseRepository/contents/$Path" --jq ".sha" 2>$null
    if ($LASTEXITCODE -ne 0) {
        return $null
    }
    return ($Sha | Select-Object -First 1)
}

if (-not (Get-Command "gh" -ErrorAction SilentlyContinue)) {
    throw "GitHub CLI (gh) не найден."
}
if (-not (Test-Path -LiteralPath $ManifestPath)) {
    throw "Сначала выполните каноническую сборку: BuildRelease.cmd"
}
if (-not (Test-Path -LiteralPath $NotesPath -PathType Leaf)) {
    throw "Файл release notes не найден: $NotesPath"
}
if ([string]::IsNullOrWhiteSpace((Get-Content -Raw -LiteralPath $NotesPath))) {
    throw "Файл release notes пуст."
}

$ConfigText = Get-Content -Raw -LiteralPath $ConfigPath
$VersionMatch = [regex]::Match(
    $ConfigText,
    '(?m)^APP_VERSION\s*=\s*"(?<version>[^"]+)"'
)
if (-not $VersionMatch.Success) {
    throw "Не удалось прочитать config.APP_VERSION"
}
$Version = $VersionMatch.Groups["version"].Value
$Manifest = Get-Content -Raw -LiteralPath $ManifestPath | ConvertFrom-Json
if ($Manifest.version -ne $Version) {
    throw "Версия manifest ($($Manifest.version)) не совпадает с APP_VERSION ($Version)."
}
if ($Manifest.release_profile.name -ne "canonical") {
    throw "Публиковать можно только canonical release manifest."
}
if ($Manifest.installer_policy.smoke_test -ne "passed") {
    throw "Installer smoke-test не отмечен как passed."
}

$InstallerName = "MeThemRecorder-$Version-Setup.exe"
$InstallerPath = Join-Path $ReleaseDir $InstallerName
$ChecksumPath = Join-Path $ReleaseDir "SHA256SUMS.txt"
if (
    $Manifest.artifacts -notcontains $InstallerName -or
    $Manifest.artifacts -notcontains "SHA256SUMS.txt"
) {
    throw "Release manifest не перечисляет обязательные публикуемые assets."
}
foreach ($RequiredPath in @($InstallerPath, $ChecksumPath)) {
    if (-not (Test-Path -LiteralPath $RequiredPath -PathType Leaf)) {
        throw "Отсутствует release asset: $RequiredPath"
    }
}

$InstallerSize = (Get-Item -LiteralPath $InstallerPath).Length
if ($InstallerSize -ge $MaxAssetBytes) {
    throw "Setup имеет размер $InstallerSize байт; GitHub требует asset меньше 2 ГиБ."
}
if ($InstallerSize -ge $WarnAssetBytes) {
    Write-Warning "Setup превысил 1,8 ГиБ и приближается к лимиту GitHub Releases."
}

$ExpectedLine = Get-Content -LiteralPath $ChecksumPath |
    Where-Object { $_ -match "\s+$([regex]::Escape($InstallerName))$" } |
    Select-Object -First 1
if (-not $ExpectedLine) {
    throw "SHA256SUMS.txt не содержит $InstallerName"
}
$ExpectedHash = ($ExpectedLine -split '\s+', 2)[0].ToLowerInvariant()
$ActualHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $InstallerPath).Hash.ToLowerInvariant()
if ($ExpectedHash -ne $ActualHash) {
    throw "SHA-256 установщика не совпадает с SHA256SUMS.txt"
}

$RepoJson = & gh api "repos/$Repository"
if ($LASTEXITCODE -ne 0) {
    throw "Публичный release-репозиторий $Repository недоступен."
}
$Repo = $RepoJson | ConvertFrom-Json
if ($Repo.private -or $Repo.visibility -ne "public") {
    throw "Release-репозиторий должен быть публичным: $Repository"
}

$Tag = "v$Version"
if (Test-GhReleaseExists $Tag $Repository) {
    throw "Release $Tag уже существует в $Repository"
}

# Advance the releases repository with this release's notes before the tag is
# created. A release tag that attaches to a stale default-branch head makes
# every tag page show the bootstrap commit's date; committing the notes first
# gives each tag a fresh, truthful date and keeps the published notes in the
# repository. Re-publishing the same tag updates the same file.
$NotesRelative = "release-notes/$Tag.md"
$NotesBase64 = [Convert]::ToBase64String(
    [System.IO.File]::ReadAllBytes($NotesPath)
)
$ContentArguments = @(
    "api", "-X", "PUT", "repos/$Repository/contents/$NotesRelative",
    "-f", "message=release: $Tag",
    "-f", "content=$NotesBase64"
)
$ExistingNotesSha = Get-RepoContentSha -ReleaseRepository $Repository -Path $NotesRelative
if ($ExistingNotesSha) {
    $ContentArguments += @("-f", "sha=$ExistingNotesSha")
}
Invoke-Gh $ContentArguments

$CreateArguments = @(
    "release", "create", $Tag,
    $InstallerPath, $ChecksumPath,
    "--repo", $Repository,
    "--title", "Me/Them Recorder $Version",
    "--notes-file", $NotesPath,
    "--draft"
)
Invoke-Gh $CreateArguments

$EditArguments = @(
    "release", "edit", $Tag,
    "--repo", $Repository,
    "--draft=false"
)
if ($Version -match '-') {
    $EditArguments += "--prerelease"
}
else {
    $EditArguments += "--latest"
}
Invoke-Gh $EditArguments

Write-Host "Release $Tag опубликован: https://github.com/$Repository/releases/tag/$Tag" -ForegroundColor Green
