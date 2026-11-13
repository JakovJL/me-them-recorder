@echo off
setlocal
cd /d "%~dp0"
rem Double-click (no arguments) runs the 8-minute sustained test. Any argument
rem is passed through unchanged, e.g. -Quick, -Minutes 3, -Minutes 0 (short set).
if "%~1"=="" goto defaultrun
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Run.ps1" %*
goto finished
:defaultrun
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Run.ps1" -Minutes 8
:finished
set "diagnoseExit=%ERRORLEVEL%"
pause
exit /b %diagnoseExit%
