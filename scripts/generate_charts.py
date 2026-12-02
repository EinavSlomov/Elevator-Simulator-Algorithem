"""Generate high-DPI PNG comparison charts from CSVs in reports/results/."""

from __future__ import annotations

from pathlib import Path

from elevator_sim.charts import generate_all_report_charts

REPO_ROOT = Path(__file__).resolve().parents[1]
RESULTS_DIR = REPO_ROOT / "reports" / "results"


def main() -> None:
    paths = generate_all_report_charts(RESULTS_DIR)
    for path in paths:
        print(f"Generated {path}")


if __name__ == "__main__":
    main()
