"""m2-g2: software/vendor OpEx Why from top counterparties or precise feed queue."""

from __future__ import annotations

from app.services.commentary.evidence_webs import FEED_GL_FLUX, FEED_VENDOR_USAGE, attached_feeds
from app.services.commentary.revenue_rollup import (
    RevenueSectionIn,
    _attach_vendor_opex_why,
    build_revenue_evidence,
)
from app.services.commentary.vendor_opex_why import (
    counterparties_for_targets,
    feed_gaps_for_missing_vendor_why,
    is_vendor_opex_label,
    material_vendor_targets,
    stamp_vendor_counterparties,
)


def test_software_and_hosting_labels_are_vendor_opex() -> None:
    assert is_vendor_opex_label("Software")
    assert is_vendor_opex_label("Cloud Hosting COGS")
    assert not is_vendor_opex_label("Base Salaries")


def test_material_software_driver_collected() -> None:
    section = RevenueSectionIn.model_validate(
        {
            "comparison": "Jul 2026 vs Jun 2026",
            "comparison_kind": "mom",
            "section_id": "sm",
            "period": "2026-07",
            "materiality": 10_000,
            "parent": {"label": "S&M", "variance": 20_000},
            "lines": [
                {
                    "label": "Sales",
                    "variance": 20_000,
                    "drivers": [
                        {"label": "Software", "variance": 18_300},
                        {"label": "Travel & Entertainment", "variance": 28},
                    ],
                }
            ],
        }
    )
    targets = material_vendor_targets(section.lines, materiality=10_000)
    assert len(targets) == 1
    assert targets[0]["driver_label"] == "Software"


def test_counterparties_match_software_account_label() -> None:
    targets = [
        {
            "line_label": "Sales",
            "driver_label": "Software",
            "variance": 18_300,
            "department": "Sales",
        }
    ]
    events = [
        {
            "customer": "Acme SaaS",
            "amount": 12_000,
            "account_label": "6400 Software",
            "department": "Sales",
            "event_kind": "vendor_spend",
        },
        {
            "customer": "Payroll Co",
            "amount": 50_000,
            "account_label": "6100 Salaries",
            "department": "Sales",
            "event_kind": "payroll_batch",
        },
    ]
    parties = counterparties_for_targets(events, targets)
    assert len(parties) == 1
    assert parties[0]["counterparty"] == "Acme SaaS"
    stamp = stamp_vendor_counterparties(parties)
    assert stamp and stamp["ships"] is True


def test_missing_counterparties_queue_gl_flux() -> None:
    targets = [
        {
            "line_label": "Sales",
            "driver_label": "Software",
            "variance": 18_300,
            "department": "Sales",
        }
    ]
    gaps = feed_gaps_for_missing_vendor_why(targets, parties=[], usage=None)
    assert gaps
    assert gaps[0]["source"] == FEED_GL_FLUX
    assert "invent" in gaps[0]["reason"].casefold()
    assert FEED_VENDOR_USAGE in gaps[0]["reason"]


def test_usage_stamp_suppresses_missing_gap() -> None:
    targets = [
        {
            "line_label": "Engineering",
            "driver_label": "Cloud Hosting",
            "variance": 40_000,
            "department": "Engineering",
        }
    ]
    gaps = feed_gaps_for_missing_vendor_why(
        targets,
        parties=[],
        usage={"ships": True, "row_count": 2},
    )
    assert gaps == []


def test_attach_stamps_counterparties_on_evidence() -> None:
    section = RevenueSectionIn.model_validate(
        {
            "comparison": "Jul 2026 vs Jun 2026",
            "comparison_kind": "mom",
            "section_id": "sm",
            "period": "2026-07",
            "materiality": 10_000,
            "parent": {"label": "S&M", "variance": 18_300},
            "lines": [
                {
                    "label": "Sales",
                    "variance": 18_300,
                    "drivers": [{"label": "Software", "variance": 18_300}],
                }
            ],
            "events": [
                {
                    "customer": "Acme SaaS",
                    "amount": 18_300,
                    "account_label": "Software",
                    "department": "Sales",
                    "event_kind": "vendor_spend",
                }
            ],
        }
    )
    updated, gaps = _attach_vendor_opex_why(section, db=None, org=None, materiality=10_000)
    assert not gaps
    assert updated.vendor_counterparties and updated.vendor_counterparties.get("ships")
    evidence = build_revenue_evidence(updated)
    assert FEED_GL_FLUX in attached_feeds(evidence)
    assert evidence.get("vendor_counterparties", {}).get("ships") is True


def test_attach_queues_when_software_has_no_events() -> None:
    section = RevenueSectionIn.model_validate(
        {
            "comparison": "Jul 2026 vs Jun 2026",
            "comparison_kind": "mom",
            "section_id": "sm",
            "period": "2026-07",
            "materiality": 10_000,
            "parent": {"label": "S&M", "variance": 18_300},
            "lines": [
                {
                    "label": "Sales",
                    "variance": 18_300,
                    "drivers": [{"label": "Software", "variance": 18_300}],
                }
            ],
            "events": [],
        }
    )
    updated, gaps = _attach_vendor_opex_why(section, db=None, org=None, materiality=10_000)
    assert gaps
    assert gaps[0].source == FEED_GL_FLUX
    assert updated.vendor_counterparties is None
