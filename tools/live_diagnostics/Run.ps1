param(
    [string]$DataDir = "",
    [switch]$Quick,
    # Sustained mode: paced (real-time) run of this many minutes per case with
    # CPU frequency/load telemetry. 0 keeps the short unpaced tests.
    [int]$Minutes = 0,
    [int]$SampleSeconds = 5
)
$ErrorActionPreference = "Stop"
$utf8 = New-Object System.Text.UTF8Encoding($false)
if ($Minutes -lt 0 -or $Minutes -gt 30) { throw "-Minutes must be between 1 and 30 (0 keeps the short tests)." }
if ($SampleSeconds -lt 1 -or $SampleSeconds -gt 60) { throw "-SampleSeconds must be between 1 and 60." }
if ($Quick -and $Minutes -gt 0) { throw "-Quick and -Minutes cannot be combined." }

function Assert-SafeVersionSegment([string]$Value, [string]$Label) {
    if (-not $Value -or $Value -ne $Value.Trim()) {
        throw "$Label must be a single non-empty path segment"
    }
    if ($Value -eq "." -or $Value -eq ".." -or $Value -match '[^A-Za-z0-9._-]' -or $Value -match '\.\.') {
        throw "$Label is not a safe single directory segment: $Value"
    }
}

function Write-Utf8Text([string]$Path, [string]$Text) {
    [IO.File]::WriteAllText($Path, $Text, $utf8)
}

# Culture-independent cell for CSV files (a Russian Windows would write "1,5").
function Format-Cell($Value) {
    if ($null -eq $Value) { return "" }
    return [string]::Format([Globalization.CultureInfo]::InvariantCulture, "{0}", $Value)
}

function Get-Percentile([double[]]$Values, [double]$Percent) {
    if ($null -eq $Values -or $Values.Count -eq 0) { return $null }
    $sorted = @($Values | Sort-Object)
    $rank = [int][math]::Ceiling($Percent / 100.0 * $sorted.Count) - 1
    $index = [math]::Min($sorted.Count - 1, [math]::Max(0, $rank))
    return $sorted[$index]
}

function Get-Average([double[]]$Values) {
    if ($null -eq $Values -or $Values.Count -eq 0) { return $null }
    return [math]::Round((($Values | Measure-Object -Average).Average), 4)
}

# One telemetry sample. Only English WMI class/property names are used, so it
# works on localized Windows (Get-Counter paths are translated and would not).
# Every part is optional: a missing counter leaves its cells empty.
function Get-TelemetrySample {
    $row = [ordered]@{
        freq_pct = $null; perf_pct = $null; mhz = $null; cpu_pct = $null
        runtime_cpu = $null; top_other = ""; busy_logical = ""; temp_c = $null
    }
    try {
        $perf = @(Get-CimInstance -ClassName Win32_PerfFormattedData_Counters_ProcessorInformation -ErrorAction Stop)
        $total = $perf | Where-Object { $_.Name -eq "_Total" } | Select-Object -First 1
        if ($total) {
            $row.freq_pct = [double]$total.PercentofMaximumFrequency
            $row.perf_pct = [double]$total.PercentProcessorPerformance
            $row.mhz = [double]$total.ProcessorFrequency
            $row.cpu_pct = [double]$total.PercentProcessorTime
        }
        $logical = @($perf | Where-Object { $_.Name -match '^\d+,\d+$' } | Sort-Object { [int]($_.Name.Split(',')[1]) })
        $row.busy_logical = (($logical | ForEach-Object { "{0}:{1}" -f $_.Name.Split(',')[1], [int]$_.PercentProcessorTime }) -join ";")
    } catch { }
    try {
        $procs = @(Get-CimInstance -ClassName Win32_PerfFormattedData_PerfProc_Process -ErrorAction Stop |
            Where-Object { $_.Name -ne "_Total" -and $_.Name -ne "Idle" })
        $byName = @{}
        foreach ($p in $procs) {
            $name = ($p.Name -replace '#\d+$', '')
            $byName[$name] = [double]$byName[$name] + [double]$p.PercentProcessorTime
        }
        # Per-process percent is relative to ONE logical CPU (600 = six busy).
        $row.runtime_cpu = [double]$byName["MeThemLiveRuntime"]
        $ours = @("MeThemLiveRuntime", "MeThemLiveDiagnostics", "powershell", "WmiPrvSE")
        $top = @($byName.GetEnumerator() | Where-Object { $ours -notcontains $_.Key } | Sort-Object Value -Descending | Select-Object -First 3)
        $row.top_other = (($top | ForEach-Object { "{0}={1}" -f $_.Key, [int]$_.Value }) -join ";")
    } catch { }
    try {
        $thermal = @(Get-CimInstance -ClassName Win32_PerfFormattedData_Counters_ThermalZoneInformation -ErrorAction Stop)
        $kelvin = ($thermal | ForEach-Object { [double]$_.Temperature } | Measure-Object -Maximum).Maximum
        if ($kelvin -gt 200) { $row.temp_c = [math]::Round($kelvin - 273.15, 1) }
    } catch { }
    return $row
}

function Get-BatteryStatusCode {
    try {
        $battery = Get-CimInstance -ClassName Win32_Battery -ErrorAction Stop | Select-Object -First 1
        if ($battery) { return [int]$battery.BatteryStatus }
    } catch { }
    return $null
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

# Short mode: two unpaced 11 s pairs per case (about 22 s of audio), a cold
# burst that cannot show heat or power-limit throttling. Sustained mode runs
# only the two product-relevant cases, paced to real time like a call, for
# -Minutes each. The fixture pair lasts 11 s, so repeats = minutes * 60 / 11.
$sustained = $Minutes -gt 0
$repeat = 2
if ($sustained) {
    $cases = @($cases[3], $cases[2])
    $repeat = [int][math]::Ceiling($Minutes * 60.0 / 11.0)
}

$summary = New-Object System.Collections.ArrayList
$failed = $false
$completed = $false

Write-Host "Me/Them Recorder native Nemotron diagnostics"
Write-Host "Runtime pin: $runtimeVersion"
Write-Host "Data directory: $DataDir"
Write-Host "Close the recorder before this test. Use AC power and leave the power mode unchanged."
Write-Host "Only public test speech is used. Recordings and app settings stay untouched."
if ($sustained) {
    Write-Host ("Sustained mode: " + $cases.Count + " cases x " + $Minutes + " min of real-time audio (about " + ($cases.Count * $Minutes + 2) + " min, longer if this computer is slow).")
    Write-Host "Every $SampleSeconds s CPU frequency, load, temperature (if exposed) and the busiest process names are recorded. Do not start other heavy work, but do not close what you normally keep open."
}
Write-Host "Results: $reportDir"

try {
    $env:ME_THEM_DATA_DIR = $profileDir

    $hardware = [ordered]@{
        captured_at = (Get-Date).ToUniversalTime().ToString("o")
        cpu = @(Get-CimInstance -ClassName Win32_Processor -ErrorAction Stop | Select-Object Name, NumberOfCores, NumberOfLogicalProcessors, MaxClockSpeed, CurrentClockSpeed)
        # Module count shows single- vs dual-channel memory (serial numbers are
        # deliberately not collected).
        memory = @(Get-CimInstance -ClassName Win32_PhysicalMemory -ErrorAction SilentlyContinue | Select-Object DeviceLocator, BankLabel, Capacity, Speed, ConfiguredClockSpeed, Manufacturer)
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
            "--paired", "--repeat", [string]$repeat, "--context-right", "13", "--out", $out
        )
        # Short mode feeds as fast as the engine can; sustained mode is paced
        # to real time, which is what a live call does.
        if (-not $sustained) { $arguments += "--no-realtime" }
        $argumentLine = ($arguments | ForEach-Object { '"' + $_ + '"' }) -join " "
        $telemetryCsv = Join-Path $reportDir ("telemetry-" + $case.Name + ".csv")
        $telemetry = New-Object System.Collections.ArrayList
        $batteryStart = Get-BatteryStatusCode
        $process = Start-Process -FilePath $tool -ArgumentList $argumentLine -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput $stdoutLog -RedirectStandardError $stderrLog
        # Touching the handle keeps ExitCode readable after a manual wait.
        $null = $process.Handle
        if ($sustained) {
            $stopwatch = [Diagnostics.Stopwatch]::StartNew()
            Write-Utf8Text $telemetryCsv "seconds,freq_pct_of_max,perf_pct,mhz,cpu_pct,runtime_cpu_pct,temp_c,top_other_processes,busy_per_logical_cpu`r`n"
            while (-not $process.HasExited) {
                $sample = Get-TelemetrySample
                $seconds = [math]::Round($stopwatch.Elapsed.TotalSeconds, 1)
                [void]$telemetry.Add([pscustomobject]@{ seconds = $seconds; sample = $sample })
                $cells = @(
                    (Format-Cell $seconds), (Format-Cell $sample.freq_pct), (Format-Cell $sample.perf_pct),
                    (Format-Cell $sample.mhz), (Format-Cell $sample.cpu_pct), (Format-Cell $sample.runtime_cpu),
                    (Format-Cell $sample.temp_c), ('"' + $sample.top_other + '"'), ('"' + $sample.busy_logical + '"')
                )
                [IO.File]::AppendAllText($telemetryCsv, (($cells -join ",") + "`r`n"), $utf8)
                $null = $process.WaitForExit($SampleSeconds * 1000)
            }
        }
        $process.WaitForExit()
        $code = $process.ExitCode
        $batteryEnd = Get-BatteryStatusCode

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
                @($result.pairs).Count -ne $repeat -or
                @($result.pairs | Where-Object { $_.status -ne "ok" -or $null -eq $_.rtf -or $null -eq $_.service_seconds }).Count -gt 0
            )) {
                throw "successful report must contain $repeat completed paired measurements"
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
        # Sustained statistics: one RTF per 11 s pair gives a time series, so a
        # slowdown that starts after a minute or two (heat, power limit) is
        # visible instead of being averaged away.
        $sustainedStats = $null
        $telemetryStats = $null
        if ($sustained) {
            $rtfs = @($pairs | Where-Object { $null -ne $_.rtf } | ForEach-Object { [double]$_.rtf })
            $rows = New-Object System.Collections.ArrayList
            [void]$rows.Add("iteration,start_seconds,rtf,wall_rtf,paced_queue_delay_p95_s,paced_lag_s")
            $elapsed = 0.0
            $queueMax = 0.0
            $lagMax = 0.0
            foreach ($pair in $pairs) {
                $queue = [double]$pair.paced_queue_delay_p95_seconds
                $lag = [double]$pair.paced_lag_seconds
                if ($queue -gt $queueMax) { $queueMax = $queue }
                if ($lag -gt $lagMax) { $lagMax = $lag }
                [void]$rows.Add((@(
                    (Format-Cell $pair.iteration), (Format-Cell ([math]::Round($elapsed, 1))), (Format-Cell $pair.rtf),
                    (Format-Cell $pair.wall_rtf), (Format-Cell $pair.paced_queue_delay_p95_seconds), (Format-Cell $pair.paced_lag_seconds)
                ) -join ","))
                $elapsed += [double]$pair.wall_seconds
            }
            Write-Utf8Text (Join-Path $reportDir ("pairs-" + $case.Name + ".csv")) (($rows -join "`r`n") + "`r`n")
            if ($rtfs.Count -gt 0) {
                $edge = [math]::Min(5, $rtfs.Count)
                $sustainedStats = [ordered]@{
                    pairs = $rtfs.Count
                    audio_minutes = [math]::Round($rtfs.Count * 11.0 / 60.0, 1)
                    rtf_first5_avg = Get-Average @($rtfs | Select-Object -First $edge)
                    rtf_last5_avg = Get-Average @($rtfs | Select-Object -Last $edge)
                    rtf_median = Get-Percentile $rtfs 50
                    rtf_p95 = Get-Percentile $rtfs 95
                    rtf_max = ($rtfs | Measure-Object -Maximum).Maximum
                    queue_delay_p95_max_seconds = [math]::Round($queueMax, 2)
                    paced_lag_max_seconds = [math]::Round($lagMax, 2)
                    wall_minutes = [math]::Round($elapsed / 60.0, 1)
                    # telemetry-*.csv counts from process start, pairs-*.csv from
                    # the first pair: add this to align the two time lines.
                    model_load_seconds = if ($null -ne $result.load_seconds) { [math]::Round([double]$result.load_seconds, 1) } else { $null }
                }
            }
            if ($telemetry.Count -gt 0) {
                $samples = @($telemetry | ForEach-Object { $_ })
                $firstMinute = @($samples | Where-Object { $_.seconds -le 60 } | ForEach-Object { $_.sample.freq_pct } | Where-Object { $null -ne $_ })
                $lastStart = ($samples[$samples.Count - 1]).seconds - 60
                $lastMinute = @($samples | Where-Object { $_.seconds -ge $lastStart } | ForEach-Object { $_.sample.freq_pct } | Where-Object { $null -ne $_ })
                $allFreq = @($samples | ForEach-Object { $_.sample.freq_pct } | Where-Object { $null -ne $_ })
                $cpuAll = @($samples | ForEach-Object { $_.sample.cpu_pct } | Where-Object { $null -ne $_ })
                $runtimeAll = @($samples | ForEach-Object { $_.sample.runtime_cpu } | Where-Object { $null -ne $_ })
                $temps = @($samples | ForEach-Object { $_.sample.temp_c } | Where-Object { $null -ne $_ })
                $others = @{}
                foreach ($item in $samples) {
                    foreach ($entry in @($item.sample.top_other -split ";" | Where-Object { $_ })) {
                        $name = ($entry -split "=")[0]
                        $others[$name] = [int]$others[$name] + 1
                    }
                }
                $topOthers = @($others.GetEnumerator() | Sort-Object Value -Descending | Select-Object -First 3 | ForEach-Object { $_.Key + " (in " + $_.Value + " of " + $samples.Count + " samples)" })
                $telemetryStats = [ordered]@{
                    samples = $samples.Count
                    freq_pct_of_max_first_minute_avg = Get-Average $firstMinute
                    freq_pct_of_max_last_minute_avg = Get-Average $lastMinute
                    freq_pct_of_max_min = if ($allFreq.Count -gt 0) { ($allFreq | Measure-Object -Minimum).Minimum } else { $null }
                    cpu_pct_avg = Get-Average $cpuAll
                    runtime_cpu_pct_avg = Get-Average $runtimeAll
                    temp_c_max = if ($temps.Count -gt 0) { ($temps | Measure-Object -Maximum).Maximum } else { $null }
                    most_frequent_other_busy_processes = $topOthers
                    battery_status_start = $batteryStart
                    battery_status_end = $batteryEnd
                }
            }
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
            sustained = $sustainedStats
            telemetry = $telemetryStats
            error = $result.error
        }) | Out-Null
        if ($sustained) {
            # The last pair alone is one 11 s window and can be an outlier.
            Write-Host ("  status=" + $caseStatus + " exit=" + $code + " backend=" + $result.backend_resolved)
        } else {
            Write-Host ("  status=" + $caseStatus + " exit=" + $code + " backend=" + $result.backend_resolved + " rtf=" + $displayRtf)
        }
        if ($null -ne $sustainedStats) {
            Write-Host ("  RTF first5=" + $sustainedStats.rtf_first5_avg + " last5=" + $sustainedStats.rtf_last5_avg + " median=" + $sustainedStats.rtf_median + " p95=" + $sustainedStats.rtf_p95 + " max=" + $sustainedStats.rtf_max + " (below 1 keeps up with real time)")
        }
        if ($null -ne $telemetryStats) {
            Write-Host ("  CPU frequency, % of max: first minute " + $telemetryStats.freq_pct_of_max_first_minute_avg + ", last minute " + $telemetryStats.freq_pct_of_max_last_minute_avg + "; average load % " + $telemetryStats.cpu_pct_avg)
        }
        if ($sustained -and $case -ne $cases[$cases.Count - 1]) {
            Write-Host "  Cooling pause 60 s before the next case ..."
            Start-Sleep -Seconds 60
        }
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
