@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
title Me/Them Recorder - Install

echo.
echo  Me/Them Recorder
echo  One-click installer for Windows
echo.

powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\install.ps1"
set "INSTALL_EXIT=%ERRORLEVEL%"

echo.
if not "%INSTALL_EXIT%"=="0" (
    echo Installation failed. Fix the problem shown above and run Install.cmd again.
) else (
    echo Done. Start the app with the Me Them Recorder shortcut.
)
echo.
pause
exit /b %INSTALL_EXIT%
