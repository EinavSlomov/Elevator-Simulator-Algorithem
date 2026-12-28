#!/usr/bin/env sh
# One-step launcher for Linux / macOS: installs on first run, then opens the browser.
set -e
cd "$(dirname "$0")"
PY=.venv/bin/python
if ! "$PY" -c "import elevator_sim.web" >/dev/null 2>&1; then
  echo "First run: installing the simulator (once, needs internet access)..."
  [ -x "$PY" ] || python3 -m venv .venv
  "$PY" -m pip install --disable-pip-version-check -q -e ".[web]"
fi
exec "$PY" -m elevator_sim.web --open
