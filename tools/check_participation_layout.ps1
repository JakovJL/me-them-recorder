#requires -Version 7.0
# Real-browser geometry regression. Requires agent-browser, a fresh frontend
# build, and a loopback Vite dev server. No real WebApi or user profile is used.
param([string]$BaseUrl = 'http://127.0.0.1:5173')
$ErrorActionPreference = 'Stop'
$origin = [Uri]$BaseUrl
if ($origin.Scheme -ne 'http' -or $origin.Host -notin @('127.0.0.1', 'localhost')) {
    throw 'Use a loopback Vite dev server.'
}
$repoRoot = Split-Path -Parent $PSScriptRoot
$artifacts = Join-Path $repoRoot '.codex-tmp/participation-layout'
New-Item -ItemType Directory -Path $artifacts -Force | Out-Null
$session = (& agent-browser session id --scope worktree --prefix participation-geometry).Trim()
$cliPath = (Get-Command agent-browser).Source
if ([IO.Path]::GetExtension($cliPath) -ne '.exe') {
    $cliPath = Join-Path (Split-Path -Parent $cliPath) 'node_modules/agent-browser/bin/agent-browser-win32-x64.exe'
}
if (-not (Test-Path -LiteralPath $cliPath)) { throw 'The agent-browser Windows CLI was not found.' }

function Invoke-Browser {
    param([Parameter(ValueFromRemainingArguments = $true)][string[]]$BrowserArgs)
    $start = [Diagnostics.ProcessStartInfo]::new($cliPath)
    $start.UseShellExecute = $false
    $start.CreateNoWindow = $true
    $start.RedirectStandardOutput = $true
    foreach ($argument in (@('--session', $session, '--json') + $BrowserArgs)) {
        $start.ArgumentList.Add($argument)
    }
    $process = [Diagnostics.Process]::Start($start)
    try {
        # Read the JSON line, not EOF: a newly spawned browser daemon can
        # inherit stdout and keep PowerShell's normal output capture waiting.
        $line = $process.StandardOutput.ReadLineAsync()
        if (-not $line.Wait(30000) -or -not $process.WaitForExit(30000)) {
            $process.Kill($true)
            throw "Browser command timed out: $($BrowserArgs[0])"
        }
        $response = $line.Result | ConvertFrom-Json
        if ($process.ExitCode -ne 0) { throw $response.error }
    } finally { $process.Dispose() }
    if (-not $response.success) { throw $response.error }
    return $response.data
}
function Invoke-JavaScript([string]$Script) {
    $encoded = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($Script))
    return (Invoke-Browser @('eval', '-b', $encoded)).result
}

try {
    Invoke-Browser @('open', "$($BaseUrl.TrimEnd('/'))/") | Out-Null
    Invoke-Browser @('wait', '--fn', 'Boolean(window.pywebview?.api)') | Out-Null
    # Only the browser-only dev fixture may supply the seed, never a real bridge.
    $seed = Invoke-JavaScript '(async () => { const s = await window.pywebview.api.get_initial_state(); if (s.version !== "dev") throw new Error("Expected the Vite dev API"); return s; })()'
    $version = [regex]::Match([IO.File]::ReadAllText((Join-Path $repoRoot 'config.py')), 'APP_VERSION = "([^"]+)"').Groups[1].Value
    $seed.version = $version
    $seed.sound_notifications = $false
    $seed.me_name = 'Jakov'
    $seedJson = $seed | ConvertTo-Json -Depth 30 -Compress
    $initScript = @'
(() => {
    const state = __SEED__;
    const meeting = {stem:'participation-layout-fixture',title:'Participation layout check',duration:928};
    const segments = [
        {start:0,end:20,speaker:'me',text:'Hello everyone, let us begin.'},
        {start:10,end:100,speaker:'them',text:'Thanks. '.repeat(70)},
        {start:150,end:210,speaker:'me',text:'I have a question. '.repeat(20)},
        {start:240,end:928,speaker:'them',text:'Here is the answer. '.repeat(260)},
    ];
    const queue = [
        {kind:'done',payload:[meeting.stem,segments,'call',{duration:meeting.duration}]},
        {kind:'meeting_context',payload:{loaded:true,mode:'call',meeting_title:meeting.title,them_name:'Guest'}},
        {kind:'meeting_loaded',payload:meeting},
    ];
    window.__participationLayout = {queue};
    window.pywebview = {api:new Proxy({
        get_initial_state:async () => state,
        poll:async () => queue.splice(0),
    }, {get:(target,key) => target[key] || (async () => ({ok:true}))})};
})();
'@
    $initPath = Join-Path $artifacts 'isolated-bridge.js'
    [IO.File]::WriteAllText($initPath, $initScript.Replace('__SEED__', $seedJson), [Text.UTF8Encoding]::new($false))
    # Test the shipping bundle and its CSS, not just unbuilt component source.
    Invoke-Browser @('open', "$($BaseUrl.TrimEnd('/'))/dist/index.html", '--init-script', $initPath) | Out-Null
    Invoke-Browser @('wait', '.workspace') | Out-Null
    Invoke-Browser @('find', 'role', 'tab', 'click', '--name', 'Participation', '--exact') | Out-Null
    Invoke-Browser @('wait', '--fn', '!document.querySelector(".participation")?.classList.contains("revealing")') | Out-Null
    $measure = @'
(() => {
    const panel = document.querySelector('.participation');
    const host = panel.parentElement.getBoundingClientRect();
    const box = panel.getBoundingClientRect();
    const balance = panel.querySelector('.balance').getBoundingClientRect();
    const score = panel.querySelector('.score').getBoundingClientRect();
    const css = getComputedStyle(panel);
    const contentWidth = panel.clientWidth - parseFloat(css.paddingLeft) - parseFloat(css.paddingRight);
    if (Math.abs(box.width - host.width) > 1) throw new Error(`Panel collapsed: ${box.width} / ${host.width}`);
    if (panel.scrollWidth > panel.clientWidth + 1) throw new Error('Content overflows the panel horizontally');
    if (score.width < 120 || balance.width < 120) throw new Error('Chart collapsed');
    if (contentWidth <= 660 && score.top < balance.bottom - 1) throw new Error('Narrow charts overlap');
    if (contentWidth > 660 && score.left < balance.right - 1) throw new Error('Wide charts overlap');
    return {panelWidth:box.width,hostWidth:host.width,contentWidth,columns:getComputedStyle(panel.querySelector('.score-layout')).gridTemplateColumns};
})()
'@
    foreach ($width in @(1920, 1200, 900)) {
        Invoke-Browser @('set', 'viewport', "$width", '1040') | Out-Null
        foreach ($style in @('studio', 'indigo')) {
            foreach ($theme in @('dark', 'light')) {
                Invoke-JavaScript "document.documentElement.dataset.style='$style'; document.documentElement.dataset.theme='$theme'; true" | Out-Null
                $result = Invoke-JavaScript $measure
                Write-Host "$width $style/$theme : $($result | ConvertTo-Json -Compress)"
            }
        }
    }
    Invoke-JavaScript "window.__participationLayout.queue.push({kind:'meeting_context',payload:{loaded:true,mode:'call',meeting_title:'Participation layout check',them_name:'Long participant name '.repeat(10)}}); true" | Out-Null
    Invoke-Browser @('wait', '--fn', 'document.querySelector(".voice-name")?.textContent.includes("Long participant")') | Out-Null
    Invoke-JavaScript $measure | ConvertTo-Json -Compress | Write-Host
    Invoke-Browser @('screenshot', (Join-Path $artifacts 'narrow-long-name.png')) | Out-Null
    Invoke-JavaScript "window.__participationLayout.queue.push({kind:'meeting_context',payload:{loaded:true,mode:'call',meeting_title:'Participation layout check',them_name:'Guest'}}); document.documentElement.dataset.style='studio'; document.documentElement.dataset.theme='dark'; true" | Out-Null
    Invoke-Browser @('wait', '--fn', 'document.querySelector(".voice-name")?.textContent.trim() === "Guest"') | Out-Null
    Invoke-Browser @('set', 'viewport', '1920', '1040') | Out-Null
    Invoke-Browser @('screenshot', (Join-Path $artifacts 'wide-studio-dark.png')) | Out-Null
    Write-Host "Participation geometry passed on frontend/dist ($version). Screenshots: $artifacts"
} finally {
    Invoke-Browser @('close') | Out-Null
}
