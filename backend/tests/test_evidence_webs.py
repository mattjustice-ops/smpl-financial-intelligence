"""m2-g0: evidence-web registry + cite-or-queue with feed ids."""

from __future__ import annotations

from app.services.commentary.evidence_webs import (
    DRIVER_ARR_MOVEMENT,
    DRIVER_LABOR_BARS,
    DRIVER_LEDGER,
    DRIVER_VOLUME_RATE,
    FEED_ARR_HISTORY,
    FEED_HC_ROSTER,
    FEED_LABOR_BRIDGE,
    FEED_OPS_VOLUMES,
    FEED_VENDOR_USAGE,
    attached_feeds,
    can_cite_driver,
    cite_or_queue,
    enrich_evidence_webs,
    feeds_for_driver,
    queue_missing_m2_webs_for_line,
)
from app.services.commentary.standard_package import attach_standard_package


def test_registry_maps_feeds_to_driver_kinds() -> None:
    assert FEED_LABOR_BRIDGE in feeds_for_driver(DRIVER_LABOR_BARS)
    assert FEED_HC_ROSTER in feeds_for_driver(DRIVER_LABOR_BARS)
    assert FEED_VENDOR_USAGE in feeds_for_driver(DRIVER_VOLUME_RATE)
    assert FEED_ARR_HISTORY in feeds_for_driver(DRIVER_ARR_MOVEMENT)


def test_ledger_driver_always_citable() -> None:
    assert can_cite_driver(DRIVER_LEDGER, attached=[]) is True
    assert cite_or_queue(driver_kind=DRIVER_LEDGER, line_change_id="lc_1", attached=[]) is None


def test_missing_feed_queues_with_feed_id() -> None:
    item = cite_or_queue(
        driver_kind=DRIVER_LABOR_BARS,
        line_change_id="lc_comp",
        attached=[],
    )
    assert item is not None
    assert item["kind"] == "missing_feed"
    assert item["feed_id"] in {FEED_LABOR_BRIDGE, FEED_HC_ROSTER}
    assert item["driver_kind"] == DRIVER_LABOR_BARS
    assert "invent" in item["message"].casefold()


def test_attached_labor_bridge_allows_labor_bars() -> None:
    assert can_cite_driver(DRIVER_LABOR_BARS, attached=[FEED_LABOR_BRIDGE]) is True
    assert (
        cite_or_queue(
            driver_kind=DRIVER_LABOR_BARS,
            line_change_id="lc_comp",
            attached=[FEED_LABOR_BRIDGE],
        )
        is None
    )


def test_attached_feeds_detects_evidence_keys() -> None:
    feeds = attached_feeds({"labor_cost_bridge": [{"bar": "hires", "amount": 1}], "events": [{"x": 1}]})
    assert FEED_LABOR_BRIDGE in feeds
    assert "gl_flux_events" in feeds


def test_compensation_line_queues_missing_labor_feed() -> None:
    items = queue_missing_m2_webs_for_line(
        label="Compensation",
        line_change_id="lc_comp",
        attached=["gl_flux_events"],
    )
    assert items
    assert all(i["kind"] == "missing_feed" for i in items)
    assert all(i.get("feed_id") for i in items)


def test_attach_standard_package_stamps_webs_and_missing_feed_queue() -> None:
    evidence = {
        "period": "2026-07",
        "comparison": "2026-06",
        "comparison_kind": "mom",
        "section_id": "sm",
        "materiality": 10000,
        "parent": {"label": "Sales & Marketing", "variance": 50000},
        "lines": [
            {
                "label": "Compensation",
                "variance": 40000,
                "prior": 100000,
                "current": 140000,
                "drivers": [{"label": "Payroll", "variance": 40000}],
            }
        ],
        "events": [{"customer": "Acme", "amount": 1000, "bucket": "vendor"}],
    }
    out = attach_standard_package(evidence)
    assert "attached_feeds" in out
    assert "evidence_web_registry" in out
    assert any(w["feed_id"] == FEED_LABOR_BRIDGE for w in out["evidence_web_registry"])
    missing = out.get("missing_feed_queue") or []
    # Compensation is material → expect labor/hc missing-feed items when bridge absent.
    assert any(i.get("kind") == "missing_feed" and i.get("feed_id") for i in missing)
    assert any(i.get("kind") == "missing_feed" for i in (out.get("review_queue") or []))


def test_enrich_is_idempotent_on_explicit_attached() -> None:
    ev = {"attached_feeds": [FEED_OPS_VOLUMES, FEED_VENDOR_USAGE]}
    enrich_evidence_webs(ev)
    assert FEED_OPS_VOLUMES in ev["attached_feeds"]
    assert FEED_VENDOR_USAGE in ev["attached_feeds"]
