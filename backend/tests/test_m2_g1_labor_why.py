"""m2-g1: compensation Why from labor bridge bars that foot, else missing-feed queue."""

from __future__ import annotations

from app.services.commentary.evidence_webs import FEED_LABOR_BRIDGE, attached_feeds
from app.services.commentary.revenue_rollup import (
    MEASURE_LABOR_BRIDGE,
    RevenueSectionIn,
    apply_labor_bridge_to_section,
    build_revenue_evidence,
    department_bridge_as_labor_result,
)
from app.services.commentary.why_rank import MEASURE_LABOR_BRIDGE as RANK_LABOR


def test_tied_department_bridge_ships() -> None:
    result = department_bridge_as_labor_result(
        {
            "department": "Engineering",
            "beginning": 100_000,
            "ending": 160_000,
            "change": 60_000,
            "ties": True,
            "bars": [
                {"key": "hires", "label": "Hires", "amount": 40_000, "heads": 2},
                {"key": "rate", "label": "Rate", "amount": 20_000, "heads": 3},
            ],
        }
    )
    assert result["ships"] is True
    assert len(result["printed_bars"]) == 2


def test_untied_department_bridge_does_not_ship() -> None:
    result = department_bridge_as_labor_result(
        {
            "department": "Engineering",
            "beginning": 100_000,
            "ending": 160_000,
            "change": 60_000,
            "ties": False,
            "bars": [{"key": "hires", "label": "Hires", "amount": 40_000}],
        }
    )
    assert result["ships"] is False
    assert "tie" in result["reason"].casefold() or "foot" in result["reason"].casefold()


def test_apply_labor_matches_department_field_and_stamps_drivers() -> None:
    bridge = department_bridge_as_labor_result(
        {
            "department": "Engineering",
            "beginning": 100_000,
            "ending": 160_000,
            "change": 60_000,
            "ties": True,
            "bars": [
                {"key": "hires", "label": "Hires", "amount": 45_000, "heads": 2},
                {"key": "rate", "label": "Rate", "amount": 15_000},
            ],
        }
    )
    section = RevenueSectionIn.model_validate(
        {
            "comparison": "Jul 2026 vs Jun 2026",
            "comparison_kind": "mom",
            "section_id": "rd",
            "period": "2026-07",
            "materiality": 10_000,
            "parent": {"label": "R&D", "variance": 60_000, "current": 1_000_000},
            "lines": [
                {
                    "label": "6100 Salaries",
                    "department": "Engineering",
                    "variance": 60_000,
                    "current": 160_000,
                }
            ],
        }
    )
    updated = apply_labor_bridge_to_section(
        section, department="Engineering", bridge_result=bridge
    )
    assert updated.lines[0].drivers
    assert any("volume" in d.label.casefold() or "rate" in d.label.casefold() for d in updated.lines[0].drivers)
    assert all((d.measure == MEASURE_LABOR_BRIDGE or d.measure == RANK_LABOR) for d in updated.lines[0].drivers)


def test_evidence_marks_labor_feed_when_bridge_ships() -> None:
    bridge = department_bridge_as_labor_result(
        {
            "department": "Engineering",
            "beginning": 100_000,
            "ending": 160_000,
            "change": 60_000,
            "ties": True,
            "bars": [{"key": "hires", "label": "Hires", "amount": 60_000, "heads": 2}],
        }
    )
    section = RevenueSectionIn.model_validate(
        {
            "comparison": "Jul 2026 vs Jun 2026",
            "comparison_kind": "mom",
            "section_id": "rd",
            "period": "2026-07",
            "materiality": 10_000,
            "parent": {"label": "R&D", "variance": 60_000},
            "lines": [{"label": "Engineering", "variance": 60_000}],
            "labor_cost_bridge": {"ships": True, "printed_bars": bridge["printed_bars"]},
        }
    )
    section = apply_labor_bridge_to_section(
        section, department="Engineering", bridge_result=bridge
    )
    evidence = build_revenue_evidence(section)
    assert FEED_LABOR_BRIDGE in attached_feeds(evidence)
    assert evidence.get("labor_cost_bridge", {}).get("ships") is True
    # Attached labor feed → no missing_feed for labor_bridge_bars on compensation-ish lines.
    missing_labor = [
        i
        for i in (evidence.get("missing_feed_queue") or [])
        if i.get("feed_id") == FEED_LABOR_BRIDGE
    ]
    assert not missing_labor


def test_missing_roster_feed_gap_message_names_feed() -> None:
    from app.services.commentary.revenue_rollup import FeedGapIn

    gap = FeedGapIn(
        source="labor_cost_bridge",
        reason=(
            "Need feed 'labor_cost_bridge' (Labor cost bridge) before citing "
            "driver 'labor_bridge_bars'. Do not invent the cause."
        ),
    )
    section = RevenueSectionIn.model_validate(
        {
            "comparison": "Jul 2026 vs Jun 2026",
            "comparison_kind": "mom",
            "section_id": "rd",
            "period": "2026-07",
            "materiality": 10_000,
            "parent": {"label": "R&D", "variance": 50_000},
            "lines": [{"label": "Compensation", "variance": 50_000}],
            "feed_gaps": [gap.model_dump()],
        }
    )
    evidence = build_revenue_evidence(section)
    assert evidence["feed_gaps"]
    assert "labor_cost_bridge" in evidence["feed_gaps"][0]["source"]
    assert "invent" in evidence["feed_gaps"][0]["reason"].casefold()
