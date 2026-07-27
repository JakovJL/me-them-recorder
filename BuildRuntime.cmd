@echo off
setlocal

cd /d "%~dp0"

if not "%~1"=="" (
    echo BuildRuntime.cmd does not accept options.
    echo The runtime build always runs the complete validation pipeline.
    exit /b 2
)

echo Building the versioned Me/Them Recorder Local Runtime...
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\build_release.ps1" -InstallBuildDependencies
set "BUILD_EXIT=%ERRORLEVEL%"

if not "%BUILD_EXIT%"=="0" (
    echo.
    echo Runtime build failed with exit code %BUILD_EXIT%.
    exit /b %BUILD_EXIT%
)

echo.
echo Runtime build completed. Artifacts are in: %~dp0release
exit /b 0
