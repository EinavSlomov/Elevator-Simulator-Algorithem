import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from scripts.generate_m7_benchmarks import (
    generate_outputs,
    render_grouped_bar_svg,
    render_stacked_latency_svg,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
_LINK_RE = re.compile(r"\[[^\]]*\]\(([^)]+)\)")


def _github_heading_slugs(markdown_text: str) -> set[str]:
    slugs: set[str] = set()
    counts: dict[str, int] = {}
    in_fence = False
    for line in markdown_text.splitlines():
        stripped = line.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        m = re.match(r"^#{1,6}\s+(.+?)\s*$", stripped)
        if not m:
            continue
        heading = re.sub(r"`([^`]*)`", r"\1", m.group(1)).lower()
        base = re.sub(r"[^a-z0-9 _-]", "", heading).replace(" ", "-")
        idx = counts.get(base, 0)
        counts[base] = idx + 1
        slugs.add(base if idx == 0 else f"{base}-{idx}")
    return slugs


def test_svg_renderers_handle_zero_and_equal_values_safely() -> None:
    svg1 = render_grouped_bar_svg(
        title="Zero <Test> & Title",
        subtitle="Empty / Equal Metrics",
        categories=["2E", "4E"],
        series=[
            ("SmartDD", "#38bdf8", [0.0, float("inf")]),
            ("FCFS", "#94a3b8", [0.0, float("nan")]),
        ],
        y_label="Seconds (s)",
    )
    root1 = ET.fromstring(svg1)
    assert root1.tag.endswith("svg")
    assert "\r\n" not in svg1
    assert "inf" not in svg1.lower()
    assert "nan" not in svg1.lower()

    svg2 = render_stacked_latency_svg(
        title="Zero Breakdown",
        subtitle="Equal 0.0 values",
        rows=[
            {
                "label": "SmartDD",
                "avg_wait_time_s": 0.0,
                "avg_ride_time_s": float("nan"),
                "p95_total_time_s": float("inf"),
            }
        ],
    )
    root2 = ET.fromstring(svg2)
    assert root2.tag.endswith("svg")
    assert "\r\n" not in svg2
    assert "inf" not in svg2.lower()
    assert "nan" not in svg2.lower()


def test_generate_m7_benchmarks_quick_mode_creates_valid_json_and_svgs(
    tmp_path: Path,
) -> None:
    out_json = tmp_path / "m7_benchmark_summary.json"
    figs_dir = tmp_path / "figures"

    summary = generate_outputs(out_json, figs_dir, quick=True)
    assert out_json.is_file()
    raw_json = out_json.read_bytes()
    assert b"\r\n" not in raw_json
    parsed = json.loads(raw_json.decode("utf-8"))
    assert parsed == summary

    assert set(parsed["fleet_scaling"]) == {"2E", "4E", "6E", "8E"}
    assert len(parsed["profile_comparison"]) == 5
    assert len(parsed["latency_breakdown_4e"]) == 5

    for fleet_rows in parsed["fleet_scaling"].values():
        assert len(fleet_rows) == 5
        assert all(row["unserved_requests"] == 0 for row in fleet_rows)
    esp32_row = next(r for r in parsed["latency_breakdown_4e"] if r["label"] == "ESP32 HIL")
    assert esp32_row["hardware_telemetry"]["hardware_hits"] > 0
    assert esp32_row["hardware_telemetry"]["fallback_count"] == 0

    for svg_name in (
        "fleet_scaling_mean_total_time.svg",
        "profile_comparison_4e.svg",
        "wait_ride_tail_breakdown.svg",
    ):
        svg_path = figs_dir / svg_name
        assert svg_path.is_file()
        raw_svg = svg_path.read_bytes()
        assert b"\r\n" not in raw_svg
        root = ET.fromstring(raw_svg.decode("utf-8"))
        assert root.tag.endswith("svg")


def test_markdown_deliverables_have_valid_local_links_and_no_stale_planned_markers() -> None:
    readme_text = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    assert "planned" not in readme_text.lower()

    docs_to_check = [
        REPO_ROOT / "README.md",
        REPO_ROOT / "docs" / "MASTER_ROADMAP.md",
        REPO_ROOT / "docs" / "ARCHITECTURE_HLD_LLD.md",
        REPO_ROOT / "docs" / "RESULTS_AND_CONCLUSIONS.md",
        REPO_ROOT / "docs" / "DEMO_RUNBOOK.md",
        REPO_ROOT / "docs" / "M6_HARDWARE_RUNBOOK.md",
        REPO_ROOT / "docs" / "M7_REVIEW.md",
    ]
    for md_path in docs_to_check:
        assert md_path.is_file(), f"Missing deliverable doc: {md_path}"
        raw = md_path.read_bytes()
        assert b"\r\n" not in raw, f"CRLF line endings found in {md_path}"
        text = raw.decode("utf-8")

        in_fence = False
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("```"):
                in_fence = not in_fence
                continue
            if in_fence:
                continue
            for match in _LINK_RE.finditer(line):
                target = match.group(1).strip()
                if target.startswith(("http://", "https://", "mailto:")):
                    continue
                rel_path, _, fragment = target.partition("#")
                resolved = md_path if not rel_path else (md_path.parent / rel_path).resolve()
                assert resolved.exists(), (
                    f"Broken local link {target!r} in {md_path.relative_to(REPO_ROOT)}"
                )
                if fragment and resolved.suffix.lower() == ".md":
                    slugs = _github_heading_slugs(resolved.read_text(encoding="utf-8"))
                    assert fragment in slugs, (
                        f"Broken anchor #{fragment} in {target!r} "
                        f"(from {md_path.relative_to(REPO_ROOT)})"
                    )


def test_all_12_ex3_items_traceable_and_mermaid_fences_balanced() -> None:
    results_doc = (REPO_ROOT / "docs" / "RESULTS_AND_CONCLUSIONS.md").read_text(encoding="utf-8")
    roadmap_doc = (REPO_ROOT / "docs" / "MASTER_ROADMAP.md").read_text(encoding="utf-8")
    arch_doc = (REPO_ROOT / "docs" / "ARCHITECTURE_HLD_LLD.md").read_text(encoding="utf-8")

    for item_num in range(1, 13):
        assert f"| **{item_num}** |" in results_doc, f"Ex3 Item {item_num} missing in results doc"
        assert f"| **{item_num}** |" in roadmap_doc, f"Ex3 Item {item_num} missing in roadmap"

    for doc_name, content in (
        ("ARCHITECTURE_HLD_LLD.md", arch_doc),
        ("RESULTS_AND_CONCLUSIONS.md", results_doc),
    ):
        fence_count = sum(1 for line in content.splitlines() if line.strip().startswith("```"))
        assert fence_count % 2 == 0, f"Unclosed code/Mermaid fence in {doc_name}"
        assert "\r\n" not in content

