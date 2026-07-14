@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Virtual environment not found at .venv\Scripts\python.exe
    echo Install dependencies first, then retry.
    pause
    exit /b 1
)
.venv\Scripts\python.exe app.py
if errorlevel 1 (
    echo.
    echo Application exited with an error (see above).
    pause
)
