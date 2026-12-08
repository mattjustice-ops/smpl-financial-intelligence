"""m2-g6: Campfire txn comment is enough unless a material line has an M2 web."""

from __future__ import annotations

from app.services.commentary.material_escalation import (
    ESCALATION_LEDGER,
    ESCALATION_SILENCE,
    ESCALATION_WEB,
    escalation_for_line,
    withhold_counterparty_why,
)
from app.services.commentary.standard_package import attach_standard_package
from app.services.commentary.standard_writer import write_standard_paragraph


def test_immaterial_compensation_stays_silent() -> None:
    assert (
        escalation_for_line(label="Compensation", amount=500, base=100_000)
        == ESCALATION_SILENCE
    )


def test_material_rent_keeps_the_ledger_comment() -> None:
    assert escalation_for_line(label="Rent", amount=25_000, base=80_000) == ESCALATION_LEDGER


def test_material_compensation_requires_the_web() -> None:
    assert (
        escalation_for_line(label="Compensation", amount=40_000, base=100_000)
        == ESCALATION_WEB
    )


def test_ten_percent_move_on_a_family_line_requires_the_web() -> None:
    assert (
        escalation_for_line(label="Cloud Hosting", amount=4_000, base=30_000)
        == ESCALATION_WEB
    )


def test_package_queues_only_material_family_lines() -> None:
    evidence = {
        "period": "2026-07",
        "comparison": "2026-06",
        "comparison_kind": "mom",
        "section_id": "sm",
        "materiality": 10000,
        "parent": {"label": "Sales & Marketing", "variance": 65_000},
        "lines": [
            {
                "label": "Compensation",
                "variance": 40_000,
                "prior": 100_000,
                "current": 140_000,
            },
            {
                "label": "Compensation accrual",
                "variance": 200,
                "prior": 10_000,
                "current": 10_200,
            },
            {
                "label": "Rent",
                "variance": 25_000,
                "prior": 80_000,
                "current": 105_000,
            },
        ],
    }
    out = attach_standard_package(evidence)
    by_label = {str(line.get("label")): line for line in out["lines"]}
    assert by_label["Compensation"]["escalation"] == ESCALATION_WEB
    assert by_label["Compensation accrual"]["escalation"] == ESCALATION_SILENCE
    assert by_label["Rent"]["escalation"] == ESCALATION_LEDGER

    missing = out.get("missing_feed_queue") or []
    queued_ids = {str(item.get("line_change_id") or "") for item in missing}
    comp_id = by_label["Compensation"]["line_change_id"]
    small_id = by_label["Compensation accrual"]["line_change_id"]
    rent_id = by_label["Rent"]["line_change_id"]
    assert comp_id in queued_ids
    assert small_id not in queued_ids
    assert rent_id not in queued_ids


def test_missing_web_does_not_let_the_counterparty_stand_as_the_why() -> None:
    assert withhold_counterparty_why(escalation=ESCALATION_WEB, web_cited=False) is True
    assert withhold_counterparty_why(escalation=ESCALATION_WEB, web_cited=True) is False
    assert withhold_counterparty_why(escalation=ESCALATION_LEDGER, web_cited=False) is False
    evidence = {
        "period": "2026-07",
        "comparison": "2026-06",
        "comparison_kind": "mom",
        "section_id": "ga",
        "materiality": 10000,
        "parent": {"label": "General & Administrative", "variance": 65_000},
        "lines": [
            {
                "label": "Compensation",
                "variance": 40_000,
                "comparison_amount": 100_000,
                "current": 140_000,
            },
            {
                "label": "Rent",
                "variance": 25_000,
                "comparison_amount": 80_000,
                "current": 105_000,
            },
        ],
        "events": [
            {
                "customer": "Northwind Staffing",
                "amount": 40_000,
                "account_label": "Compensation",
                "event_kind": "vendor_spend",
                "prior_amount": 0,
                "current_amount": 40_000,
            },
            {
                "customer": "Harbor Lease",
                "amount": 25_000,
                "account_label": "Rent",
                "event_kind": "vendor_spend",
                "prior_amount": 0,
                "current_amount": 25_000,
            },
        ],
    }
    out = attach_standard_package(evidence)
    prose = write_standard_paragraph(out)
    assert "Compensation" in prose
    assert "Northwind" not in prose
    assert "Harbor Lease" in prose


def test_loaded_usage_web_is_cited_on_the_hosting_line() -> None:
    evidence = {
        "period": "2026-07",
        "comparison": "2026-06",
        "comparison_kind": "mom",
        "section_id": "cogs",
        "materiality": 10000,
        "parent": {"label": "Cost of revenue", "variance": 81_250},
        "vendor_usage": {"ships": True, "vendors": ["AWS"], "row_count": 4},
        "lines": [
            {
                "label": "Cloud Hosting",
                "variance": 81_250,
                "comparison_amount": 200_000,
                "current": 281_250,
            }
        ],
        "events": [
            {
                "customer": "AWS",
                "amount": 81_250,
                "account_label": "Cloud Hosting",
                "event_kind": "vendor_spend",
                "prior_amount": 0,
                "current_amount": 81_250,
            }
        ],
    }
    out = attach_standard_package(evidence)
    prose = write_standard_paragraph(out)
    assert "usage meters loaded for AWS" in prose
    assert "Cloud Hosting" in prose


def test_empty_usage_stamp_is_queued_instead_of_invented() -> None:
    evidence = {
        "period": "2026-07",
        "comparison": "2026-06",
        "comparison_kind": "mom",
        "section_id": "cogs",
        "materiality": 10000,
        "parent": {"label": "Cost of revenue", "variance": 81_250},
        "vendor_usage": {"ships": True, "vendors": [], "row_count": 0},
        "lines": [
            {
                "label": "Cloud Hosting",
                "variance": 81_250,
                "comparison_amount": 200_000,
                "current": 281_250,
            }
        ],
    }
    out = attach_standard_package(evidence)
    prose = write_standard_paragraph(out)
    assert "usage meters" not in prose
    assert "Cloud Hosting" in prose
    queued = [
        item
        for item in (out.get("review_queue") or [])
        if item.get("kind") == "missing_feed"
    ]
    assert any("not citeable" in str(item.get("message") or "") for item in queued)


def test_loaded_labor_bridge_is_cited_when_the_line_has_no_bars() -> None:
    evidence = {
        "period": "2026-07",
        "comparison": "2026-06",
        "comparison_kind": "mom",
        "section_id": "rd",
        "materiality": 10000,
        "parent": {"label": "Research & Development", "variance": 40_000},
        "labor_cost_bridge": {
            "ships": True,
            "facts": {"heads": {"opening": 40, "ending": 42}},
        },
        "lines": [
            {
                "label": "Compensation",
                "variance": 40_000,
                "comparison_amount": 100_000,
                "current": 140_000,
            }
        ],
    }
    out = attach_standard_package(evidence)
    prose = write_standard_paragraph(out)
    assert "headcount 40 to 42 on the labor bridge" in prose
