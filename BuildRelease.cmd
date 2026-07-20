@echo off
setlocal

cd /d "%~dp0"

if not "%~1"=="" (
    echo BuildRelease.cmd does not accept options.
    echo Use tools\build_release.ps1 directly for development-only partial builds.
    exit /b 2
)

echo Building the complete Me/Them Recorder release...
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\build_release.ps1" -InstallBuildDependencies
set "BUILD_EXIT=%ERRORLEVEL%"

if not "%BUILD_EXIT%"=="0" (
    echo.
    echo Release build failed with exit code %BUILD_EXIT%.
    exit /b %BUILD_EXIT%
)

echo.
echo Release build completed. Artifacts are in: %~dp0release
exit /b 0
