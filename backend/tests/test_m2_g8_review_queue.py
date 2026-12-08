"""m2-g8: missing feeds and tie breaks are a queue, not board prose."""

from __future__ import annotations

from app.services.commentary.review_queue import queue_text_in_prose, reporting_queue
from app.services.commentary.standard_package import attach_standard_package
from app.services.commentary.standard_writer import write_standard_paragraph


def test_three_kinds_are_actionable_and_other_flags_stay_off_the_list() -> None:
    evidence = {
        "review_queue": [
            {
                "kind": "missing_feed",
                "line_change_id": "lc_sm_compensation",
                "feed_id": "labor_cost_bridge",
                "message": "Compensation has no labor bridge. Do not invent headcount.",
            },
            {
                "kind": "missing_feed",
                "line_change_id": "lc_sm_compensation",
                "feed_id": "labor_cost_bridge",
                "message": "Compensation has no labor bridge. Do not invent headcount.",
            },
            {
                "kind": "tie_gap",
                "line_change_id": "lc_sm_rent",
                "message": "Rent: named amounts plus other accounts miss the line by $5K",
                "amount": 5000,
            },
            {
                "kind": "owner_question",
                "line_change_id": "lc_sm_compensation",
                "question": "Confirm whether the bonus accrual repeats next month?",
                "status": "open",
            },
            {
                "kind": "unmapped_vendor",
                "line_change_id": "",
                "message": "Uncoded counterparty ($12K); map to a real payee before naming.",
            },
        ],
        "lines": [
            {"label": "Compensation", "line_change_id": "lc_sm_compensation"},
            {"label": "Rent", "line_change_id": "lc_sm_rent"},
        ],
    }
    items = reporting_queue(evidence)
    assert [item["kind"] for item in items] == ["missing_feed", "tie_break"]
    assert items[0]["line_label"] == "Compensation"
    assert items[0]["feed_id"] == "labor_cost_bridge"
    assert items[1]["line_label"] == "Rent"
    assert all(item["kind"] != "owner_item" for item in items)
    assert queue_text_in_prose(
        "Compensation increased $40.00k. Rent increased $25.00k.",
        items,
    ) is False


def test_material_family_queue_is_labeled_and_kept_out_of_the_paragraph() -> None:
    evidence = {
        "period": "2026-07",
        "comparison": "2026-06",
        "comparison_kind": "mom",
        "section_id": "sm",
        "materiality": 10000,
        "parent": {"label": "Sales & Marketing", "variance": 45_000, "current": 145_000, "comparison_amount": 100_000},
        "lines": [
            {
                "label": "Compensation",
                "variance": 40_000,
                "current": 140_000,
                "comparison_amount": 100_000,
                "ranked": {"named": [], "tie_gap": 40000, "unnamed": []},
            },
            {
                "label": "Rent",
                "variance": 5_000,
                "current": 5_000,
                "comparison_amount": 0,
            },
        ],
    }
    out = attach_standard_package(evidence)
    prose = write_standard_paragraph(out)
    items = out.get("reporting_queue") or []
    kinds = {item["kind"] for item in items}
    assert "missing_feed" in kinds
    assert "tie_break" in kinds
    comp = next(item for item in items if item["kind"] == "missing_feed")
    assert comp["line_label"] == "Compensation"
    assert comp["feed_id"]
    assert "?" not in prose
    assert queue_text_in_prose(prose, items) is False
    assert "Do not invent" not in prose
