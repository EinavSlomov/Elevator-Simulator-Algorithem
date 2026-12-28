@echo off
setlocal
title Smart Elevator Simulator
cd /d "%~dp0"
set "PY=.venv\Scripts\python.exe"

rem Reuse the environment when it works; otherwise build it (first run only).
if exist "%PY%" "%PY%" -c "import elevator_sim.web" >nul 2>&1 && goto run

echo First run: installing the simulator. This happens once and needs internet access...
set "BASE="
py -3 -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>&1 && set "BASE=py -3"
if not defined BASE python -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>&1 && set "BASE=python"
if not defined BASE (
    echo [ERROR] Python 3.11 or newer was not found. Install it from https://www.python.org/downloads/
    goto fail
)
if not exist "%PY%" %BASE% -m venv .venv || goto fail
"%PY%" -m pip install --disable-pip-version-check -q -e ".[web]" || goto fail

:run
echo Starting the simulator. Your browser will open by itself.
echo Close this window to stop it.
"%PY%" -m elevator_sim.web --open || goto fail
exit /b 0

:fail
echo.
echo [ERROR] The simulator could not start. See the message above.
pause
exit /b 1
