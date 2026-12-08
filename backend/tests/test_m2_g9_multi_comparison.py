"""m2-g9: MoM, budget, and quarter over quarter use one engine.

Forecast and year over year use it when that comparison is the one in the pack.
A monthly meter is not pasted onto a budget or a quarter.
"""

from __future__ import annotations

import pytest

from app.services.commentary.material_escalation import (
    ESCALATION_LEDGER,
    ESCALATION_SILENCE,
    ESCALATION_WEB,
)
from app.services.commentary.product_usage import usage_rows_for_comparison
from app.services.commentary.revenue_rollup import RevenueSectionIn, build_revenue_evidence
from app.services.commentary.standard_writer import write_standard_paragraph


def _evidence(kind: str, lines: list[dict], *, parent_variance: float, parent_base: float) -> dict:
    evidence = build_revenue_evidence(
        RevenueSectionIn.model_validate(
            {
                "comparison": kind,
                "comparison_kind": kind,
                "section_id": "sm",
                "materiality": 10000,
                "parent": {
                    "label": "Sales & Marketing",
                    "variance": parent_variance,
                    "current": parent_base + parent_variance,
                    "comparison_amount": parent_base,
                },
                "lines": lines,
            }
        )
    )
    return evidence


def _escalation(evidence: dict, label: str) -> str:
    for line in evidence["lines"]:
        if line.get("label") == label:
            return str(line.get("escalation") or "")
    raise AssertionError(label)


@pytest.mark.parametrize("kind", ["mom", "budget", "forecast", "yoy"])
def test_single_period_family_line_uses_the_web_rule(kind: str) -> None:
    evidence = _evidence(
        kind,
        [
            {
                "label": "Compensation",
                "variance": 40_000,
                "current": 140_000,
                "comparison_amount": 100_000,
            }
        ],
        parent_variance=40_000,
        parent_base=100_000,
    )
    assert _escalation(evidence, "Compensation") == ESCALATION_WEB
    prose = write_standard_paragraph(evidence)
    assert "Compensation increased $40.00k" in prose
    assert "headcount" not in prose.casefold()
    assert "?" not in prose
    queued = [item for item in evidence.get("reporting_queue") or [] if item.get("kind") == "missing_feed"]
    assert queued
    assert queued[0]["line_label"] == "Compensation"
    assert queued[0]["feed_id"]


def test_quarter_scales_the_floor_and_still_queues_a_material_family_line() -> None:
    small = _evidence(
        "qoq",
        [
            {
                "label": "Compensation",
                "variance": 12_000,
                "current": 212_000,
                "comparison_amount": 200_000,
            }
        ],
        parent_variance=12_000,
        parent_base=200_000,
    )
    assert _escalation(small, "Compensation") == ESCALATION_SILENCE
    small_prose = write_standard_paragraph(small)
    assert "headcount" not in small_prose.casefold()
    assert not any(item.get("kind") == "missing_feed" for item in small.get("reporting_queue") or [])

    material = _evidence(
        "qoq",
        [
            {
                "label": "Compensation",
                "variance": 40_000,
                "current": 140_000,
                "comparison_amount": 100_000,
            },
            {
                "label": "Rent",
                "variance": 40_000,
                "current": 540_000,
                "comparison_amount": 500_000,
            },
        ],
        parent_variance=80_000,
        parent_base=600_000,
    )
    assert _escalation(material, "Compensation") == ESCALATION_WEB
    assert _escalation(material, "Rent") == ESCALATION_LEDGER
    prose = write_standard_paragraph(material)
    assert "Compensation increased $40.00k" in prose
    assert "Rent increased $40.00k" in prose
    assert "headcount" not in prose.casefold()
    assert "?" not in prose
    queue = material.get("reporting_queue") or []
    assert any(item.get("kind") == "missing_feed" and item.get("line_label") == "Compensation" for item in queue)
    assert not any(item.get("kind") == "missing_feed" and item.get("line_label") == "Rent" for item in queue)


def test_a_monthly_meter_is_not_cited_on_budget_or_a_quarter() -> None:
    current = [
        {
            "product_name": "Platform",
            "product_role": "staple",
            "meter": "seats",
            "qty": 1400,
            "qty_prior": 1200,
            "commit_amount": 30000,
            "overage_amount": 10000,
        }
    ]
    prior = [
        {
            "product_name": "Platform",
            "product_role": "staple",
            "meter": "seats",
            "qty": 900,
        }
    ]
    assert usage_rows_for_comparison("mom", current)[0]["qty_prior"] == 1200
    assert usage_rows_for_comparison("budget", current) == []
    assert usage_rows_for_comparison("forecast", current) == []
    assert usage_rows_for_comparison("qoq", current) == []
    yoy = usage_rows_for_comparison("yoy", current, prior)
    assert yoy[0]["qty"] == 1400
    assert yoy[0]["qty_prior"] == 900
