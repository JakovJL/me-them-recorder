param([string]$DataDir = "", [switch]$Quick)
$ErrorActionPreference = "Stop"

function Assert-SafeVersionSegment([string]$Value, [string]$Label) {
    if (-not $Value -or $Value -ne $Value.Trim()) {
        throw "$Label must be a single non-empty path segment"
    }
    if ($Value -eq "." -or $Value -eq ".." -or $Value -match '[^A-Za-z0-9._-]' -or $Value -match '\.\.') {
        throw "$Label is not a safe single directory segment: $Value"
    }
}

function Write-Utf8Text([string]$Path, [string]$Text) {
    $utf8 = New-Object System.Text.UTF8Encoding($false)
    [IO.File]::WriteAllText($Path, $Text, $utf8)
}

function Get-CommandText([string]$FilePath, [string[]]$Arguments) {
    $previous = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $text = (& $FilePath @Arguments 2>$null | Out-String).Trim()
        if ($LASTEXITCODE -ne 0) { return $null }
        if ($text) { return $text }
        return $null
    } catch {
        return $null
    } finally {
        $ErrorActionPreference = $previous
    }
}

if (-not $DataDir) {
    if ($env:LOCALAPPDATA) {
        $DataDir = Join-Path $env:LOCALAPPDATA "MeThemRecorder"
    } else {
        $DataDir = Join-Path $env:USERPROFILE "AppData\Local\MeThemRecorder"
    }
}
$DataDir = [IO.Path]::GetFullPath($DataDir)

$tool = Join-Path $PSScriptRoot "MeThemLiveDiagnostics.exe"
$versionFile = Join-Path $PSScriptRoot "runtime-version.txt"
$manifest = Join-Path $PSScriptRoot "paired.jsonl"
$fixture = Join-Path $PSScriptRoot "jfk.wav"
foreach ($required in @($tool, $versionFile, $manifest, $fixture)) {
    if (-not (Test-Path -LiteralPath $required -PathType Leaf)) {
        throw "Required packaged file is missing: $required. Extract the whole ZIP and run Diagnose.cmd from that folder."
    }
}

$runtimeVersion = [string](Get-Content -LiteralPath $versionFile -Raw)
$runtimeVersion = $runtimeVersion.Trim()
Assert-SafeVersionSegment $runtimeVersion "runtime-version.txt"
$runtimeDir = Join-Path (Join-Path $DataDir "live-runtimes") $runtimeVersion
$runtime = Join-Path $runtimeDir "MeThemLiveRuntime.exe"
$runtimeManifest = Join-Path $runtimeDir "runtime-manifest.json"
$model = Join-Path (Join-Path $DataDir "models\live") "nemotron-3.5-asr-streaming-0.6b-Q4_K_M.gguf"

foreach ($required in @($runtime, $runtimeManifest)) {
    if (-not (Test-Path -LiteralPath $required -PathType Leaf)) {
        throw "Installed Live Runtime $runtimeVersion is missing: $required. Update the recorder so this runtime version is installed. This launcher never downloads components."
    }
}
if (-not (Test-Path -LiteralPath $model -PathType Leaf)) {
    throw "Nemotron model is missing: $model. Download the Nemotron model in the recorder first. This launcher never downloads components."
}

try {
    $installedManifest = Get-Content -LiteralPath $runtimeManifest -Raw -ErrorAction Stop | ConvertFrom-Json -ErrorAction Stop
} catch {
    throw "Installed Live Runtime manifest is unreadable: $runtimeManifest. $($_.Exception.Message)"
}
if ([string]$installedManifest.runtime_version -ne $runtimeVersion) {
    throw "Installed Live Runtime version '$($installedManifest.runtime_version)' does not match the packaged pin '$runtimeVersion'. Update the recorder or use the matching diagnostic package."
}

$reportDir = Join-Path $PSScriptRoot ("results-" + (Get-Date -Format "yyyyMMdd-HHmmss") + "-" + [guid]::NewGuid().ToString("N").Substring(0, 8))
New-Item -ItemType Directory -Path $reportDir -ErrorAction Stop | Out-Null
$profileDir = Join-Path $reportDir "isolated-profile"
New-Item -ItemType Directory -Path $profileDir -ErrorAction Stop | Out-Null

$dataDirWasSet = Test-Path Env:ME_THEM_DATA_DIR
$dataDirValue = if ($dataDirWasSet) { [string]$env:ME_THEM_DATA_DIR } else { $null }

$cases = @(
    [pscustomobject]@{ Name = "auto-physical"; Backend = "auto"; Policy = "physical" },
    [pscustomobject]@{ Name = "cpu-physical"; Backend = "cpu"; Policy = "physical" },
    [pscustomobject]@{ Name = "auto-performance"; Backend = "auto"; Policy = "performance" },
    [pscustomobject]@{ Name = "cpu-performance"; Backend = "cpu"; Policy = "performance" },
    [pscustomobject]@{ Name = "auto-default"; Backend = "auto"; Policy = "default" },
    [pscustomobject]@{ Name = "cpu-default"; Backend = "cpu"; Policy = "default" }
)
if ($Quick) { $cases = @($cases[0], $cases[1], $cases[2], $cases[3]) }

$summary = New-Object System.Collections.ArrayList
$failed = $false
$completed = $false

Write-Host "Me/Them Recorder native Nemotron diagnostics"
Write-Host "Runtime pin: $runtimeVersion"
Write-Host "Data directory: $DataDir"
Write-Host "Close the recorder before this test. Use AC power and leave the power mode unchanged."
Write-Host "Only public test speech is used. Recordings and app settings stay untouched."
Write-Host "Results: $reportDir"

try {
    $env:ME_THEM_DATA_DIR = $profileDir

    $hardware = [ordered]@{
        captured_at = (Get-Date).ToUniversalTime().ToString("o")
        cpu = @(Get-CimInstance -ClassName Win32_Processor -ErrorAction Stop | Select-Object Name, NumberOfCores, NumberOfLogicalProcessors)
        gpu = @(Get-CimInstance -ClassName Win32_VideoController -ErrorAction Stop | Select-Object Name, DriverVersion)
        os = @(Get-CimInstance -ClassName Win32_OperatingSystem -ErrorAction Stop | Select-Object Caption, Version, BuildNumber, OSArchitecture)
        battery = @(Get-CimInstance -ClassName Win32_Battery -ErrorAction SilentlyContinue | Select-Object Name, BatteryStatus, EstimatedChargeRemaining)
        runtime = [ordered]@{
            version = $runtimeVersion
            sha256 = (Get-FileHash -LiteralPath $runtime -Algorithm SHA256 -ErrorAction Stop).Hash.ToLowerInvariant()
        }
        model = [IO.Path]::GetFileName($model)
    }
    $powerScheme = Get-CommandText "powercfg.exe" @("/getactivescheme")
    if ($powerScheme) { $hardware.power = [ordered]@{ active_scheme = $powerScheme } }
    Write-Utf8Text (Join-Path $reportDir "hardware.json") (ConvertTo-Json -InputObject $hardware -Depth 6)

    foreach ($case in $cases) {
        Write-Host ("Testing " + $case.Name + " (" + $case.Backend + ", " + $case.Policy + ") ...")
        $out = Join-Path $reportDir ($case.Name + ".json")
        $stdoutLog = Join-Path $reportDir ($case.Name + ".stdout.log")
        $stderrLog = Join-Path $reportDir ($case.Name + ".stderr.log")
        $arguments = @(
            "--manifest", $manifest,
            "--model", $model, "--runtime", $runtime,
            "--backend", $case.Backend, "--cpu-policy", $case.Policy,
            "--paired", "--repeat", "2", "--context-right", "13", "--no-realtime", "--out", $out
        )
        $argumentLine = ($arguments | ForEach-Object { '"' + $_ + '"' }) -join " "
        $process = Start-Process -FilePath $tool -ArgumentList $argumentLine -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -Wait -PassThru -RedirectStandardOutput $stdoutLog -RedirectStandardError $stderrLog
        $code = $process.ExitCode

        if (-not (Test-Path -LiteralPath $out -PathType Leaf)) {
            $summary.Add([pscustomobject][ordered]@{
                case = $case.Name
                backend_requested = $case.Backend
                policy = $case.Policy
                status = "no-report"
                exit_code = $code
                backend_resolved = $null
                cpu_affinity_requested = $null
                cpu_affinity_actual = $null
                warm_pair_rtf = $null
                warm_service_seconds = $null
                n_threads_inferred = $null
                error = "Benchmark did not write $($case.Name).json; see the stderr log."
            }) | Out-Null
            $failed = $true
            continue
        }

        try {
            $raw = Get-Content -LiteralPath $out -Raw -ErrorAction Stop
            if ([string]::IsNullOrWhiteSpace($raw)) { throw "report is empty" }
            $result = $raw | ConvertFrom-Json -ErrorAction Stop
            if ($result -isnot [pscustomobject] -or -not [string]$result.status) {
                throw "report must be an object with a status"
            }
            if ($result.status -eq "ok" -and (
                @($result.pairs).Count -ne 2 -or
                @($result.pairs | Where-Object { $_.status -ne "ok" -or $null -eq $_.rtf -or $null -eq $_.service_seconds }).Count -gt 0
            )) {
                throw "successful report must contain two completed paired measurements"
            }
        } catch {
            $summary.Add([pscustomobject][ordered]@{
                case = $case.Name
                backend_requested = $case.Backend
                policy = $case.Policy
                status = "malformed-report"
                exit_code = $code
                backend_resolved = $null
                cpu_affinity_requested = $null
                cpu_affinity_actual = $null
                warm_pair_rtf = $null
                warm_service_seconds = $null
                n_threads_inferred = $null
                error = $_.Exception.Message
            }) | Out-Null
            $failed = $true
            break
        }

        $pairs = @()
        if ($null -ne $result.pairs) { $pairs = @($result.pairs) }
        $warm = $null
        if ($pairs.Count -gt 0) { $warm = $pairs[$pairs.Count - 1] }
        $threads = $null
        if ($null -ne $result.n_threads_inferred) { $threads = $result.n_threads_inferred.value }

        $caseStatus = [string]$result.status
        if ($code -ne 0 -or $caseStatus -ne "ok") { $failed = $true }
        $warmRtf = $null
        $warmService = $null
        $displayRtf = "n/a"
        if ($null -ne $warm) {
            $warmRtf = $warm.rtf
            $warmService = $warm.service_seconds
            $displayRtf = $warm.rtf
        }
        $summary.Add([pscustomobject][ordered]@{
            case = $case.Name
            backend_requested = $case.Backend
            policy = $case.Policy
            status = $caseStatus
            exit_code = $code
            backend_resolved = $result.backend_resolved
            cpu_affinity_requested = $result.cpu_affinity_requested
            cpu_affinity_actual = $result.cpu_affinity_actual
            warm_pair_rtf = $warmRtf
            warm_service_seconds = $warmService
            n_threads_inferred = $threads
            error = $result.error
        }) | Out-Null
        Write-Host ("  status=" + $caseStatus + " exit=" + $code + " backend=" + $result.backend_resolved + " rtf=" + $displayRtf)
    }
    $completed = $true
} finally {
    if (Test-Path -LiteralPath $reportDir -PathType Container) {
        try {
            $payload = [ordered]@{
                generated_at = (Get-Date).ToUniversalTime().ToString("o")
                runtime_version = $runtimeVersion
                failed = ($failed -or -not $completed)
                cases = @($summary)
            }
            Write-Utf8Text (Join-Path $reportDir "summary.json") (ConvertTo-Json -InputObject $payload -Depth 8)
        } catch {
            $failed = $true
            Write-Warning ("Could not write summary.json: " + $_.Exception.Message)
        }
    }
    if ($dataDirWasSet) {
        $env:ME_THEM_DATA_DIR = $dataDirValue
    } else {
        Remove-Item Env:ME_THEM_DATA_DIR -ErrorAction SilentlyContinue
    }
}

if ($failed) {
    Write-Host "One or more cases failed. Full results and logs are in: $reportDir"
    exit 1
}
Write-Host "All cases completed successfully. Results: $reportDir"
Write-Host "Send the whole results folder for analysis. This is a native throughput test, not a microphone/UI or real-call acceptance test."
