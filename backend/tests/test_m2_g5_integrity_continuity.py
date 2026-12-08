"""m2-g5: hist vs close / rewritten history disclosed honestly — never invent ops."""

from __future__ import annotations

from app.services.commentary.evidence_webs import FEED_INTEGRITY_CONTINUITY, attached_feeds
from app.services.commentary.integrity_continuity import (
    continuity_disclosure_bit,
    feed_gaps_for_continuity,
    mismatch_from_arr_history_status,
    mismatch_from_waterfall_foot_fail,
    stamp_integrity_continuity,
)
from app.services.commentary.revenue_rollup import (
    RevenueSectionIn,
    _attach_integrity_continuity,
    build_revenue_evidence,
)
from app.services.commentary.standard_writer import write_standard_paragraph


def test_customer_uploaded_history_has_no_mismatch() -> None:
    assert (
        mismatch_from_arr_history_status(
            period="2026-07",
            status={"source": "customer", "rows": 120},
        )
        is None
    )


def test_compiled_history_is_rewritten_mismatch() -> None:
    mismatch = mismatch_from_arr_history_status(
        period="2026-07",
        status={"source": "compiled", "rows": 40},
    )
    assert mismatch is not None
    assert mismatch["kind"] == "rewritten_history"
    assert "compiled" in mismatch["message"].casefold()
    assert "invent" in mismatch["message"].casefold()


def test_waterfall_foot_fail_is_continuity_mismatch() -> None:
    mismatch = mismatch_from_waterfall_foot_fail(
        {"ships": False, "status": "fail", "reason": "waterfall foots to ARR, current: gap"}
    )
    assert mismatch is not None
    assert mismatch["kind"] == "waterfall_foot"


def test_stamp_disclosed_queues_integrity_feed() -> None:
    mismatch = mismatch_from_arr_history_status(
        period="2026-07",
        status={"source": "compiled", "rows": 10},
    )
    stamp = stamp_integrity_continuity([mismatch], checked=True)
    assert stamp and stamp["status"] == "disclosed"
    bit = continuity_disclosure_bit(stamp)
    assert "compiled" in bit.casefold()
    gaps = feed_gaps_for_continuity(stamp)
    assert gaps
    assert gaps[0]["source"] == FEED_INTEGRITY_CONTINUITY


def test_attach_uses_preseeded_stamp() -> None:
    mismatch = mismatch_from_arr_history_status(
        period="2026-07",
        status={"source": "compiled", "rows": 8},
    )
    stamp = stamp_integrity_continuity([mismatch], checked=True)
    section = RevenueSectionIn.model_validate(
        {
            "comparison": "Jul vs Jun",
            "comparison_kind": "mom",
            "section_id": "revenue",
            "period": "2026-07",
            "materiality": 10_000,
            "parent": {"label": "Revenue", "variance": 100_000},
            "lines": [{"label": "Subscription Revenue", "variance": 100_000}],
            "integrity_continuity": stamp,
        }
    )
    updated, gaps = _attach_integrity_continuity(section, db=None, org=None, materiality=10_000)
    assert updated.integrity_continuity and updated.integrity_continuity["status"] == "disclosed"
    assert gaps
    evidence = build_revenue_evidence(updated)
    assert FEED_INTEGRITY_CONTINUITY in attached_feeds(evidence)


def test_attach_waterfall_fail_without_db() -> None:
    section = RevenueSectionIn.model_validate(
        {
            "comparison": "Jul vs Jun",
            "comparison_kind": "mom",
            "section_id": "revenue",
            "period": "2026-07",
            "materiality": 10_000,
            "parent": {"label": "Revenue", "variance": 100_000},
            "lines": [{"label": "Subscription Revenue", "variance": 100_000}],
            "arr_waterfall": {
                "ships": False,
                "status": "fail",
                "reason": "waterfall foots to ARR, current: net new against change",
                "source": "net_new_arr_bridge",
            },
        }
    )
    updated, gaps = _attach_integrity_continuity(section, db=None, org=None, materiality=10_000)
    assert updated.integrity_continuity
    assert updated.integrity_continuity["status"] == "disclosed"
    assert gaps


def test_writer_keeps_compiled_history_off_the_paragraph() -> None:
    mismatch = mismatch_from_arr_history_status(
        period="2026-07",
        status={"source": "compiled", "rows": 12},
    )
    stamp = stamp_integrity_continuity([mismatch], checked=True)
    section = RevenueSectionIn.model_validate(
        {
            "comparison": "Jul vs Jun",
            "comparison_kind": "mom",
            "section_id": "revenue",
            "period": "2026-07",
            "materiality": 10_000,
            "parent": {
                "label": "Revenue",
                "variance": 100_000,
                "current": 7_000_000,
                "comparison_amount": 6_900_000,
            },
            "lines": [
                {
                    "label": "Subscription Revenue",
                    "variance": 100_000,
                    "current": 7_000_000,
                    "comparison_amount": 6_900_000,
                }
            ],
            "integrity_continuity": stamp,
        }
    )
    evidence = build_revenue_evidence(section)
    prose = write_standard_paragraph(evidence)
    assert "continuity note" not in prose.casefold()
    assert "compiled" not in prose.casefold()
    assert "rewritten" not in prose.casefold()
    assert "Revenue increased" in prose
