param([string]$DataDir = "", [switch]$Quick)
$ErrorActionPreference = "Stop"
if (-not $DataDir) { $DataDir = Join-Path $env:LOCALAPPDATA "MeThemRecorder" }
$DataDir = [IO.Path]::GetFullPath($DataDir)
$tool = Join-Path $PSScriptRoot "MeThemLiveDiagnostics.exe"
$runtime = Join-Path $DataDir "live-runtimes\transcribe-cpp-0.2.3-63a44d9-protocol-1-livefix3\MeThemLiveRuntime.exe"
$model = Join-Path $DataDir "models\live\nemotron-3.5-asr-streaming-0.6b-Q4_K_M.gguf"
foreach ($required in @($tool, $runtime, $model)) {
    if (-not (Test-Path -LiteralPath $required -PathType Leaf)) {
        throw "Required file is missing: $required. See README.txt for DataDir."
    }
}
$reportDir = Join-Path $PSScriptRoot ("results-" + (Get-Date -Format "yyyyMMdd-HHmmss"))
New-Item -ItemType Directory -Path $reportDir | Out-Null
$env:ME_THEM_DATA_DIR = Join-Path $reportDir "isolated-profile"
$hardware = [ordered]@{
    captured_at = (Get-Date).ToUniversalTime().ToString("o")
    cpu = @(Get-CimInstance Win32_Processor | Select-Object Name, NumberOfCores, NumberOfLogicalProcessors)
    gpu = @(Get-CimInstance Win32_VideoController | Select-Object Name, DriverVersion)
    os = @(Get-CimInstance Win32_OperatingSystem | Select-Object Caption, Version, BuildNumber)
    battery = @(Get-CimInstance Win32_Battery | Select-Object BatteryStatus, EstimatedChargeRemaining)
}
$hardware | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $reportDir "hardware.json") -Encoding UTF8
$cases = @(
    @{Name="auto-default"; Backend="auto"; Policy="default"},
    @{Name="cpu-default"; Backend="cpu"; Policy="default"},
    @{Name="cpu-performance"; Backend="cpu"; Policy="performance"},
    @{Name="cpu-performance-ht"; Backend="cpu"; Policy="performance-ht"},
    @{Name="vulkan-default"; Backend="vulkan"; Policy="default"},
    @{Name="vulkan-performance"; Backend="vulkan"; Policy="performance"}
)
if ($Quick) { $cases = @($cases[0], $cases[1], $cases[4]) }
$summary = @()
Write-Host "Close the recorder before this test. Use AC power and leave the power mode unchanged."
Write-Host "Uses public test speech only. Existing recordings and app settings stay untouched."
Write-Host "Results: $reportDir"
foreach ($case in $cases) {
    Write-Host ("Testing " + $case.Name + " ...")
    $out = Join-Path $reportDir ($case.Name + ".json")
    $arguments = @(
        "--manifest", (Join-Path $PSScriptRoot "paired.jsonl"),
        "--model", $model, "--runtime", $runtime,
        "--backend", $case.Backend, "--cpu-policy", $case.Policy,
        "--paired", "--repeat", "2", "--context-right", "13", "--no-realtime", "--out", $out
    )
    & $tool @arguments 2> (Join-Path $reportDir ($case.Name + ".log"))
    $code = $LASTEXITCODE
    if (Test-Path -LiteralPath $out) {
        $result = Get-Content -LiteralPath $out -Raw | ConvertFrom-Json
        $warm = @($result.pairs) | Select-Object -Last 1
        $summary += [pscustomobject]@{
            case=$case.Name; exit_code=$code; status=$result.status;
            backend=$result.backend_resolved; affinity=$result.cpu_affinity_actual;
            warm_pair_rtf=$warm.rtf; warm_service_seconds=$warm.service_seconds
        }
    } else {
        $summary += [pscustomobject]@{case=$case.Name; exit_code=$code; status="no report"}
    }
}
$summary | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $reportDir "summary.json") -Encoding UTF8
$summary | Format-Table -AutoSize
Write-Host "Finished. Keep the results folder for comparison. This is a native throughput test, not a microphone/UI test."
