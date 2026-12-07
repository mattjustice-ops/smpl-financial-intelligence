"""m2-g3: subscription ARR Why foots/ships or queues; customers on subscription."""

from __future__ import annotations

from app.services.commentary.arr_revenue_why import (
    arr_customer_events,
    feed_gaps_for_missing_arr_why,
    material_subscription_targets,
    scope_arr_events_to_subscription,
    stamp_arr_waterfall,
    stamp_customer_arr_history,
)
from app.services.commentary.evidence_webs import FEED_ARR_HISTORY, FEED_ARR_WATERFALL, attached_feeds
from app.services.commentary.revenue_rollup import (
    RevenueSectionIn,
    _attach_arr_revenue_why,
    build_revenue_evidence,
)
from app.services.commentary.standard_writer import write_standard_paragraph


def test_material_subscription_target() -> None:
    section = RevenueSectionIn.model_validate(
        {
            "comparison": "Jul vs Jun",
            "comparison_kind": "mom",
            "section_id": "revenue",
            "period": "2026-07",
            "materiality": 10_000,
            "parent": {"label": "Revenue", "variance": 500_000},
            "lines": [
                {"label": "Subscription Revenue", "variance": 462_000},
                {"label": "Implementation & Onboarding Revenue", "variance": 3_000},
            ],
        }
    )
    targets = material_subscription_targets(section.lines, materiality=10_000)
    assert len(targets) == 1
    assert "Subscription" in targets[0]["label"]


def test_arr_events_scoped_to_subscription_label() -> None:
    events = [
        {"customer": "Acme", "amount": 100_000, "bucket": "New Business"},
        {"customer": "VendorCo", "amount": 5_000, "bucket": "Vendor", "event_kind": "vendor_spend"},
    ]
    scoped = scope_arr_events_to_subscription(events, subscription_label="Subscription Revenue")
    assert scoped[0]["account_label"] == "Subscription Revenue"
    assert "account_label" not in scoped[1] or scoped[1].get("account_label") != "Subscription Revenue"


def test_stamp_history_and_waterfall_from_facts() -> None:
    customers = arr_customer_events(
        [
            {"customer": "Clearwater Software", "amount": 750_000, "bucket": "New Business"},
            {"customer": "Summit Analytics", "amount": 90_000, "bucket": "Churn"},
        ]
    )
    history = stamp_customer_arr_history(customers)
    assert history and history["ships"] is True
    assert history["customers"][0]["customer"] == "Clearwater Software"
    waterfall = stamp_arr_waterfall(has_arr_facts=True)
    assert waterfall and waterfall["ships"] is True


def test_missing_arr_feeds_queue_both() -> None:
    gaps = feed_gaps_for_missing_arr_why(
        [{"label": "Subscription Revenue", "variance": 462_000}],
        history_stamp=None,
        waterfall_stamp=None,
    )
    sources = {g["source"] for g in gaps}
    assert FEED_ARR_HISTORY in sources
    assert FEED_ARR_WATERFALL in sources
    assert all("invent" in g["reason"].casefold() for g in gaps)


def test_attach_stamps_and_evidence_feeds() -> None:
    section = RevenueSectionIn.model_validate(
        {
            "comparison": "Jul vs Jun",
            "comparison_kind": "mom",
            "section_id": "revenue",
            "period": "2026-07",
            "materiality": 10_000,
            "parent": {"label": "Revenue", "variance": 462_000},
            "lines": [
                {
                    "label": "Subscription Revenue",
                    "variance": 462_000,
                    "facts": [{"label": "new business ARR", "current": 700_000, "base": 500_000}],
                }
            ],
            "events": [
                {"customer": "Clearwater Software", "amount": 750_000, "bucket": "New Business"},
            ],
        }
    )
    updated, gaps = _attach_arr_revenue_why(section, db=None, org=None, materiality=10_000)
    assert not gaps
    assert updated.customer_arr_history and updated.customer_arr_history.get("ships")
    assert updated.arr_waterfall and updated.arr_waterfall.get("ships")
    assert updated.events[0].account_label == "Subscription Revenue"
    evidence = build_revenue_evidence(updated)
    feeds = attached_feeds(evidence)
    assert FEED_ARR_HISTORY in feeds
    assert FEED_ARR_WATERFALL in feeds


def test_attach_queues_when_subscription_has_no_arr_web() -> None:
    section = RevenueSectionIn.model_validate(
        {
            "comparison": "Jul vs Jun",
            "comparison_kind": "mom",
            "section_id": "revenue",
            "period": "2026-07",
            "materiality": 10_000,
            "parent": {"label": "Revenue", "variance": 462_000},
            "lines": [{"label": "Subscription Revenue", "variance": 462_000}],
            "events": [],
        }
    )
    updated, gaps = _attach_arr_revenue_why(section, db=None, org=None, materiality=10_000)
    assert updated.customer_arr_history is None
    assert len(gaps) >= 1
    assert {g.source for g in gaps} >= {FEED_ARR_HISTORY, FEED_ARR_WATERFALL}


def test_writer_publishes_arr_customers_when_feeds_ship() -> None:
    section = RevenueSectionIn.model_validate(
        {
            "comparison": "Jul vs Jun",
            "comparison_kind": "mom",
            "section_id": "revenue",
            "period": "2026-07",
            "materiality": 10_000,
            "parent": {
                "label": "Revenue",
                "variance": 462_000,
                "current": 7_000_000,
                "comparison_amount": 6_538_000,
            },
            "lines": [
                {
                    "label": "Subscription Revenue",
                    "variance": 462_000,
                    "current": 7_000_000,
                    "comparison_amount": 6_538_000,
                    "facts": [{"label": "new business ARR", "current": 750_000, "base": 500_000}],
                }
            ],
            "events": [
                {"customer": "Clearwater Software", "amount": 750_000, "bucket": "New Business"},
            ],
        }
    )
    updated, _gaps = _attach_arr_revenue_why(section, db=None, org=None, materiality=10_000)
    evidence = build_revenue_evidence(updated)
    prose = write_standard_paragraph(evidence)
    assert "Clearwater Software" in prose
    assert "New Business" in prose or "new business" in prose.casefold()
    assert "Subscription Revenue" in prose
