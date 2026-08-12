@echo off
setlocal
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\build_live_runtime.ps1" %*
exit /b %ERRORLEVEL%
