# Smart Elevator Destination Dispatch Simulator (Ex3)

End-to-end OOP/OOD project for **Introduction to Software Engineering (Ariel University)** — a deterministic, scalable Destination Dispatch smart elevator simulator with pluggable allocation algorithms, a 3D Web GUI (planned), and ESP32 hardware-in-the-loop integration (planned).

## Documentation
- **Master Roadmap (0% → 100%):** [docs/MASTER_ROADMAP.md](docs/MASTER_ROADMAP.md)
- **Detailed Design Spec:** [docs/superpowers/specs/2026-11-30-smart-elevator-simulator-design.md](docs/superpowers/specs/2026-11-30-smart-elevator-simulator-design.md)
- **M0 Implementation Plan:** [docs/superpowers/plans/M0-foundation-schemas.md](docs/superpowers/plans/M0-foundation-schemas.md)

## Repository Layout
```text
.
├── configs/                  # Validated SimulationConfig JSON presets
├── docs/                     # Design spec, Master Roadmap, milestone plans
├── src/elevator_sim/core/    # Pure Python config, domain models, frozen snapshots
└── tests/unit/               # Headless pytest unit & boundary tests
```

## Quickstart

### Windows (PowerShell)
```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

### Linux / macOS
```bash
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -e ".[dev]"
```

## Verification
```powershell
.\.venv\Scripts\pytest.exe -v
.\.venv\Scripts\ruff.exe check src tests
```
