@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\elevator-sim-web.exe" (
    echo [ERROR] Virtual environment not found at ".venv\Scripts\elevator-sim-web.exe".
    echo Run setup first:
    echo   python -m venv .venv
    echo   .\.venv\Scripts\python.exe -m pip install -e ".[web,dev]"
    pause
    exit /b 1
)

echo Starting Smart Elevator 3D Web Simulator at http://127.0.0.1:8000 ...
start "" cmd /c "timeout /t 2 /nobreak >nul & start http://127.0.0.1:8000"
".venv\Scripts\elevator-sim-web.exe" --host 127.0.0.1 --port 8000
if errorlevel 1 (
    echo.
    echo [ERROR] Simulator exited with an error.
    pause
)
