"""m2-g4: operational counts/rates/HC only when loaded; else precise feed queue."""

from __future__ import annotations

from app.services.commentary.evidence_webs import FEED_HC_ROSTER, FEED_OPS_VOLUMES, attached_feeds
from app.services.commentary.operational_facts import (
    feed_gaps_for_missing_ops,
    has_volume_rate_pair,
    headcount_clause,
    material_ops_targets,
    stamp_headcount_roster,
    stamp_operational_volumes,
    collect_ops_fact_rows,
)
from app.services.commentary.revenue_rollup import (
    RevenueSectionIn,
    _attach_operational_facts,
    build_revenue_evidence,
)
from app.services.commentary.standard_writer import write_standard_paragraph


def test_volume_rate_pair_detects_units_and_unit_cost() -> None:
    facts = [
        {"label": "units", "current": 1_000_000, "base": 800_000},
        {"label": "average unit cost", "current": 0.02, "base": 0.02},
    ]
    assert has_volume_rate_pair(facts)


def test_headcount_clause_names_hires() -> None:
    bit = headcount_clause(
        [
            {"label": "headcount", "current": 12, "base": 10},
            {"label": "hires", "current": 2},
        ]
    )
    assert "headcount 10 to 12" in bit
    assert "2 hires" in bit


def test_implementation_without_facts_queues_ops_volumes() -> None:
    targets = material_ops_targets(
        [
            {
                "label": "Implementation & Onboarding Revenue",
                "variance": 50_000,
                "facts": [],
            }
        ],
        materiality=10_000,
    )
    gaps = feed_gaps_for_missing_ops(targets)
    assert gaps
    assert gaps[0]["source"] == FEED_OPS_VOLUMES
    assert "invent" in gaps[0]["reason"].casefold()


def test_compensation_without_hc_queues_roster() -> None:
    targets = material_ops_targets(
        [
            {
                "label": "Sales",
                "variance": 100_000,
                "drivers": [{"label": "Compensation", "variance": 80_000}],
            }
        ],
        materiality=10_000,
    )
    gaps = feed_gaps_for_missing_ops(targets)
    assert any(g["source"] == FEED_HC_ROSTER for g in gaps)


def test_attach_stamps_ops_and_hc_when_facts_present() -> None:
    section = RevenueSectionIn.model_validate(
        {
            "comparison": "Jul vs Jun",
            "comparison_kind": "mom",
            "section_id": "revenue",
            "period": "2026-07",
            "materiality": 10_000,
            "parent": {"label": "Revenue", "variance": 50_000},
            "lines": [
                {
                    "label": "Implementation & Onboarding Revenue",
                    "variance": 50_000,
                    "current": 100_000,
                    "comparison_amount": 50_000,
                    "facts": [
                        {"label": "implementations", "current": 12, "base": 12},
                        {"label": "average implementation fee", "current": 3500, "base": 3250},
                    ],
                },
                {
                    "label": "Engineering",
                    "department": "Engineering",
                    "variance": 60_000,
                    "facts": [
                        {"label": "headcount", "current": 40, "base": 38},
                        {"label": "hires", "current": 2},
                    ],
                    "drivers": [{"label": "Compensation", "variance": 60_000}],
                },
            ],
        }
    )
    # Engineering compensation needs section that allows ops attach - use rd.
    section = section.model_copy(update={"section_id": "rd"})
    updated, gaps = _attach_operational_facts(section, db=None, org=None, materiality=10_000)
    assert updated.operational_volumes and updated.operational_volumes.get("ships")
    assert updated.headcount_roster and updated.headcount_roster.get("ships")
    # Implementation has volume×rate; Engineering has HC — no missing gaps for those.
    assert not any(
        g.source == FEED_OPS_VOLUMES and "Implementation" in (g.reason or "") for g in gaps
    )
    evidence = build_revenue_evidence(updated)
    feeds = attached_feeds(evidence)
    assert FEED_OPS_VOLUMES in feeds
    assert FEED_HC_ROSTER in feeds


def test_writer_names_volume_rate_and_hires() -> None:
    section = RevenueSectionIn.model_validate(
        {
            "comparison": "Jul vs Jun",
            "comparison_kind": "mom",
            "section_id": "sm",
            "period": "2026-07",
            "materiality": 10_000,
            "parent": {"label": "Sales", "variance": 50_000, "current": 900_000, "comparison_amount": 850_000},
            "lines": [
                {
                    "label": "Sales",
                    "variance": 50_000,
                    "current": 900_000,
                    "comparison_amount": 850_000,
                    "facts": [
                        {"label": "headcount", "current": 22, "base": 20},
                        {"label": "hires", "current": 2},
                    ],
                    "drivers": [{"label": "Compensation", "variance": 50_000}],
                }
            ],
            "operational_volumes": {"ships": True, "facts": []},
            "headcount_roster": {"ships": True, "lines": ["Sales"]},
        }
    )
    evidence = build_revenue_evidence(section)
    prose = write_standard_paragraph(evidence)
    assert "2 hires" in prose or "headcount 20 to 22" in prose


def test_stamp_note_mentions_grouped_usage() -> None:
    rows = collect_ops_fact_rows(
        [
            {
                "label": "Usage",
                "facts": [
                    {"label": "units", "current": 100, "base": 80},
                    {"label": "average unit cost", "current": 1.5, "base": 1.4},
                ],
                "has_volume_rate": True,
                "has_headcount": False,
            }
        ]
    )
    stamp = stamp_operational_volumes(rows)
    assert stamp and "grouped" in stamp["note"].casefold()
    assert stamp_headcount_roster([]) is None
