"""Milestone 1 Campfire gate — two closes (July + Close B).

Exit criterion for spine/m1-g7-campfire-gate. See docs/commentary/gates/M1_CAMPFIRE_GATE.md.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.services.commentary.campfire_gate import evaluate_section
from app.services.commentary.revenue_rollup import RevenueSectionIn, analyze_revenue_rollup
from app.services.reporting.export.mda_variance_package import _ending_balance_bit, _paragraph, _fmt

FIXTURES = Path(__file__).parent / "fixtures" / "commentary"

CLOSE_A = [
    "july_cogs_section.json",
    "july_revenue_section.json",
]
CLOSE_B = [
    "close_b_cogs_section.json",
    "close_b_revenue_section.json",
    "close_b_sm_section.json",
]


def _load(name: str) -> RevenueSectionIn:
    return RevenueSectionIn.model_validate(json.loads((FIXTURES / name).read_text(encoding="utf-8")))


def _run(name: str) -> dict:
    section = _load(name)
    result = analyze_revenue_rollup(section, client=None)
    paragraph = result.paragraph or ""
    evidence = result.evidence or {}
    report = evaluate_section(paragraph, evidence)
    report["fixture"] = name
    report["section_id"] = section.section_id
    return report


@pytest.mark.parametrize("name", CLOSE_A + CLOSE_B)
def test_m1_campfire_gate_section(name: str):
    report = _run(name)
    assert report["ok"], f"{name}: {report['fails']}\n{report['paragraph']}"


def test_m1_campfire_gate_two_closes_green():
    """Gate must pass on July (close A) and August fixture set (close B)."""
    failures = []
    for name in CLOSE_A + CLOSE_B:
        report = _run(name)
        if not report["ok"]:
            failures.append(f"{name}: {report['fails']}")
    assert not failures, "Campfire gate failures:\n" + "\n".join(failures)


def test_m1_g7_identity_bridge_voice_mda():
    """Gross profit identity bridge uses $k / driven by / partly offset by (MVP floor)."""
    # cents: revenue +20_000_00, cogs +5_000_00 → GP +15_000_00
    drivers = [
        {"label": "revenue", "exact": 2_000_000, "shown": 2_000_000, "raw": 2_000_000},
        {"label": "cost of revenue", "exact": -500_000, "shown": -500_000, "raw": 500_000},
    ]
    text = _paragraph("Gross profit", 10_000_000, 8_500_000, drivers, "Jun 2026")
    assert "increased" in text
    assert "$" in text and ("k" in text or "m" in text)
    assert "driven by" in text
    assert "partly offset by" in text
    assert "higher revenue" not in text
    assert "417,708" not in text
    assert "?" not in text


def test_m1_g7_ending_balance_bit_mda():
    # Honest path in cents.
    assert _ending_balance_bit(150_000_00, 1_000_000_00, 850_000_00).startswith(" to $")
    # Zero-cross omit.
    assert _ending_balance_bit(318_990_00, 650_000, -312_490_00) == ""


def test_m1_g7_fmt_campfire_dollars():
    assert _fmt(94_190_00) == "$94.19k"
    assert _fmt(1_900_000_00) == "$1.90m"
