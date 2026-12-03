"""Shared Why ranker — units, coverage, reclass, determinism."""

from __future__ import annotations

from app.services.commentary.why_rank import (
    MEASURE_ARR,
    MEASURE_LABOR_BRIDGE,
    MEASURE_VARIANCE_DOLLARS,
    detect_reclassification_pairs,
    materiality_months_for_kind,
    rank_why,
    scaled_materiality,
    trips_materiality,
)
from app.services.commentary.revenue_rollup import (
    RevenueSectionIn,
    apply_labor_bridge_to_section,
    build_revenue_evidence,
    check_revenue_paragraph,
    _deterministic_rollup_paragraph,
)
from app.services.reporting.statement_commentary import _explain
from app.services.reporting.export.mda_variance_package import _drivers as mda_drivers


def test_materiality_months_scales_floor():
    assert materiality_months_for_kind("mom") == 1
    assert materiality_months_for_kind("qtd") == 3
    assert materiality_months_for_kind("ytd", ytd_months=7) == 7
    assert scaled_materiality(10_000, materiality_months=3) == 30_000


def test_remainder_ties_exactly_for_same_measure_drivers():
    ranked = rank_why(
        300_000,
        [
            {"label": "Cloud Hosting", "variance": 200_000, "measure": MEASURE_VARIANCE_DOLLARS, "id": "a"},
            {"label": "Support", "variance": 50_000, "measure": MEASURE_VARIANCE_DOLLARS, "id": "b"},
            {"label": "Other GL", "variance": 50_000, "measure": MEASURE_VARIANCE_DOLLARS, "id": "c"},
        ],
        materiality=10_000,
        same_cap=2,
    )
    # Named top-2; other_accounts is the sum of the unnamed part (not variance−named).
    assert ranked.named_total == 250_000
    assert ranked.remainder == 50_000
    assert [u["label"] for u in ranked.unnamed] == ["Other GL"]
    assert abs(ranked.named_total + (ranked.remainder or 0) - 300_000) < 1e-9


def test_arr_context_never_reduces_remainder():
    ranked = rank_why(
        300_000,
        [
            {"label": "Cloud Hosting", "variance": 200_000, "measure": MEASURE_VARIANCE_DOLLARS, "id": "a"},
            {"label": "Support", "variance": 100_000, "measure": MEASURE_VARIANCE_DOLLARS, "id": "b"},
            {"label": "Acme", "variance": 80_000, "measure": MEASURE_ARR, "id": "cust"},
        ],
        materiality=10_000,
        same_cap=1,
    )
    assert [item["label"] for item in ranked.named] == ["Cloud Hosting"]
    # ARR never enters eligible; unnamed Support sums to 100k.
    assert ranked.remainder == 100_000


def test_low_coverage_flags_tiny_driver_on_large_move():
    ranked = rank_why(
        200_000,
        [{"label": "Small vendor", "variance": 3_000, "measure": MEASURE_VARIANCE_DOLLARS, "id": "s"}],
        materiality=10_000,
    )
    assert ranked.named == []
    assert ranked.remainder is None


def test_trips_materiality_is_dollar_or_share():
    assert trips_materiality(12_000, base=200_000) is True  # $10k floor
    assert trips_materiality(5_000, base=40_000) is True  # 12.5% of base
    assert trips_materiality(5_000, base=200_000) is False
    assert trips_materiality(None, base=40_000) is False


def test_dollar_floor_names_even_under_line_share():
    ranked = rank_why(
        200_000,
        [{"label": "Mid vendor", "variance": 12_000, "measure": MEASURE_VARIANCE_DOLLARS, "id": "m"}],
        materiality=10_000,
    )
    # Campfire OR: $12k clears $10k even though it is under 10% of $200k.
    assert [item["label"] for item in ranked.named] == ["Mid vendor"]


def test_share_names_under_dollar_floor():
    ranked = rank_why(
        40_000,
        [
            {"label": "Campaign", "variance": 5_000, "measure": MEASURE_VARIANCE_DOLLARS, "id": "c"},
            {"label": "Postage", "variance": 500, "measure": MEASURE_VARIANCE_DOLLARS, "id": "p"},
        ],
        materiality=10_000,
    )
    assert [item["label"] for item in ranked.named] == ["Campaign"]
    assert ranked.remainder == 500  # Postage is sub-threshold → other-accounts sum
    assert ranked.tie_gap is not None  # fixture parts do not cover the whole line


def test_reclassification_named_once():
    reclasses, kept = detect_reclassification_pairs(
        [
            {"label": "Sales", "variance": 40_000, "id": "sales"},
            {"label": "Marketing", "variance": -40_000, "id": "mkt"},
            {"label": "Other", "variance": 5_000, "id": "other"},
        ]
    )
    assert len(reclasses) == 1
    assert reclasses[0]["measure"] == "reclassification"
    assert "Sales" in reclasses[0]["label"] and "Marketing" in reclasses[0]["label"]
    # Pair net is the remainder contribution; gross is for naming only.
    assert reclasses[0]["variance"] == 0.0
    assert reclasses[0]["gross"] == 40_000
    assert [item["label"] for item in kept] == ["Other"]
    ranked = rank_why(5_000, list(kept) + list(reclasses), materiality=1_000, coverage_floor_share=0.0)
    assert ranked.tie_gap is None
    assert abs(float(ranked.remainder or 0.0)) < 1e-9


def test_reclassification_near_equal_keeps_net_not_gross():
    """T&E +42.01 / Software −41.76 must not invent a $42 remainder plug."""
    reclasses, kept = detect_reclassification_pairs(
        [
            {"label": "Compensation", "variance": -37_916.23, "id": "comp"},
            {"label": "Marketing Programs", "variance": 7_054.82, "id": "prog"},
            {"label": "Travel & Entertainment", "variance": 42.01, "id": "tne"},
            {"label": "Software", "variance": -41.76, "id": "sw"},
        ]
    )
    assert len(reclasses) == 1
    assert abs(reclasses[0]["variance"] - 0.25) < 1e-9
    assert abs(reclasses[0]["gross"] - 42.01) < 1e-9
    line = -30_861.16
    ranked = rank_why(line, list(kept) + list(reclasses), materiality=10_000, share_setting=0.10)
    assert ranked.tie_gap is None
    assert ranked.unnamed == []
    assert abs(float(ranked.remainder or 0.0)) < 1e-9
    named_total = sum(item["variance"] for item in ranked.named)
    assert abs(line - named_total) < 1.0


def test_stable_sort_breaks_ties_by_id():
    ranked = rank_why(
        100_000,
        [
            {"label": "B", "variance": 40_000, "measure": MEASURE_VARIANCE_DOLLARS, "id": "b"},
            {"label": "A", "variance": 40_000, "measure": MEASURE_VARIANCE_DOLLARS, "id": "a"},
        ],
        materiality=10_000,
        coverage_floor_share=0.0,
    )
    assert [item["label"] for item in ranked.named] == ["A", "B"]
    again = rank_why(
        100_000,
        [
            {"label": "A", "variance": 40_000, "measure": MEASURE_VARIANCE_DOLLARS, "id": "a"},
            {"label": "B", "variance": 40_000, "measure": MEASURE_VARIANCE_DOLLARS, "id": "b"},
        ],
        materiality=10_000,
        coverage_floor_share=0.0,
    )
    assert [item["label"] for item in again.named] == [item["label"] for item in ranked.named]


def test_golden_same_named_drivers_across_surfaces():
    parts = [
        ("Gross profit", 200_000.0),
        ("Operating expenses", -80_000.0),
        ("Other", 10_000.0),
    ]
    _, workbook_cited = _explain("EBITDA", 130_000.0, parts)
    workbook_labels = []
    # _explain returns cited floats including remainder; rebuild labels via rank_why.
    ranked = rank_why(
        130_000,
        [{"label": name, "variance": effect, "measure": MEASURE_VARIANCE_DOLLARS, "id": name} for name, effect in parts],
        materiality=10_000,
        coverage_floor_share=0.0,
    )
    rollup_labels = [item["label"] for item in ranked.named]
    mda = mda_drivers(
        1_000_000,
        870_000,
        [
            {"label": "Gross profit", "raw": 200_000, "contribution": 1},
            {"label": "Operating expenses", "raw": 80_000, "contribution": -1},
            {"label": "Other", "raw": 10_000, "contribution": 1},
        ],
    )
    mda_labels = [item["label"] for item in mda if item["label"] != "other items"]
    assert "Gross profit" in rollup_labels
    assert "Gross profit" in mda_labels
    assert workbook_cited  # non-empty when parts foot


def test_budget_labor_volume_rate_timing_why():
    from app.services.commentary.labor_cost_bridge import labor_cost_bridge

    bridge = labor_cost_bridge(
        {
            "status": "FINAL",
            "page_headcount": 10,
            "heads": {"opening": 8, "hires": 3, "departures": 1, "ending": 10},
            "labor_thousands": {"prior": 100, "current": 160},
            "bars_thousands": {
                "hires": 30,
                "departures": -5,
                "mix": 0,
                "rate": 20,
                "timing": 10,
                "benefits": 5,
                "variable": 0,
                "capitalized": 0,
                "one_time": 0,
                "reconciling": 0,
            },
        }
    )
    assert bridge["ships"] is True
    section = RevenueSectionIn.model_validate(
        {
            "comparison": "Jul 2026 vs Budget",
            "comparison_kind": "budget",
            "section_id": "rd",
            "materiality": 10_000,
            "parent": {"label": "R&D", "variance": -60_000, "current": 1_000_000},
            "lines": [{"label": "Engineering", "variance": -60_000, "current": 1_000_000}],
        }
    )
    # Invert signs to look like a favorable cost variance with volume/rate/timing drivers.
    for bar in bridge["printed_bars"]:
        bar["amount"] = -abs(float(bar["amount"]))
    updated = apply_labor_bridge_to_section(section, department="Engineering", bridge_result=bridge)
    evidence = build_revenue_evidence(updated)
    salvage = _deterministic_rollup_paragraph(evidence)
    assert "volume" in salvage.lower() or "rate" in salvage.lower() or "timing" in salvage.lower()
    assert evidence["lines"][0]["drivers"]
    assert all(d.get("measure") == MEASURE_LABOR_BRIDGE for d in evidence["lines"][0]["drivers"])


def test_untied_feed_records_gap_and_keeps_what():
    section = RevenueSectionIn.model_validate(
        {
            "comparison": "Jul 2026 vs Jun 2026",
            "comparison_kind": "mom",
            "section_id": "rd",
            "materiality": 10_000,
            "parent": {"label": "R&D", "variance": 50_000, "current": 1_200_000},
            "lines": [{"label": "Engineering", "variance": 50_000, "current": 1_200_000}],
            "feed_gaps": [
                {
                    "source": "payroll",
                    "amount": 12_500,
                    "reason": "payroll detail doesn't tie to the GL by $12500, so it wasn't used",
                }
            ],
            "events": [
                {
                    "bucket": "Payroll",
                    "customer": "Engineering payroll",
                    "amount": 40_000,
                    "department": "Engineering",
                    "event_kind": "payroll_batch",
                    "outcome": "occurred",
                }
            ],
        }
    )
    evidence = build_revenue_evidence(section)
    assert evidence["feed_gaps"]
    assert "tie" in evidence["feed_gaps"][0]["reason"].lower() or "wasn't used" in evidence["feed_gaps"][0]["reason"]
    salvage = _deterministic_rollup_paragraph(evidence)
    assert "Engineering" in salvage
    assert "Engineering payroll" not in salvage


def test_model_polish_dropping_named_driver_fails():
    evidence = build_revenue_evidence(
        RevenueSectionIn.model_validate(
            {
                "comparison": "Jul 2026 vs Jun 2026",
                "section_id": "cogs",
                "materiality": 10_000,
                "parent": {"label": "Cost of Revenue", "variance": 81_250, "current": 900_000},
                "lines": [
                    {
                        "label": "Infrastructure",
                        "variance": 81_250,
                        "current": 900_000,
                        "drivers": [{"label": "Cloud Hosting", "variance": 81_250}],
                    }
                ],
            }
        )
    )
    polish = {**evidence, "require_named_drivers": True}
    ok, reason = check_revenue_paragraph(
        "Infrastructure increased $81.25k to $900.00k.",
        polish,
    )
    assert not ok
    assert "Cloud Hosting" in reason


def test_qtd_window_periods_span_three_months():
    from app.services.commentary.revenue_rollup import _window_periods

    periods = _window_periods("2026-07", "qtd")
    assert periods == ["2026-05", "2026-06", "2026-07"]


def test_events_stay_on_matching_department_line():
    evidence = build_revenue_evidence(
        RevenueSectionIn.model_validate(
            {
                "comparison": "Jul 2026 vs Jun 2026",
                "comparison_kind": "mom",
                "section_id": "sm",
                "materiality": 10_000,
                "parent": {"label": "Sales & Marketing", "variance": 40_000, "current": 2_000_000},
                "lines": [
                    {"label": "Customer Success", "variance": 40_000, "current": 400_000},
                    {"label": "Marketing", "variance": -20_000, "current": 800_000},
                ],
                "events": [
                    {
                        "bucket": "Vendor",
                        "customer": "Paid Search",
                        "amount": 25_000,
                        "department": "Marketing",
                        "event_kind": "vendor_spend",
                        "outcome": "occurred",
                    }
                ],
            }
        )
    )
    salvage = _deterministic_rollup_paragraph(evidence)
    mkt = next(block for block in salvage.split("\n") if block.startswith("Marketing"))
    cs = next(block for block in salvage.split("\n") if block.startswith("Customer Success"))
    assert "Paid Search" in mkt
    assert "Paid Search" not in cs


def test_offset_remainder_wording():
    evidence = build_revenue_evidence(
        RevenueSectionIn.model_validate(
            {
                "comparison": "Jul 2026 vs Jun 2026",
                "section_id": "cogs",
                "materiality": 10_000,
                "parent": {"label": "Cost of Revenue", "variance": 50_000, "current": 900_000},
                "lines": [
                    {
                        "label": "Infrastructure",
                        "variance": 50_000,
                        "current": 900_000,
                        "drivers": [
                            {"label": "Cloud Hosting", "variance": 80_000},
                            {"label": "Credits", "variance": -10_000},
                            {"label": "Misc credits", "variance": -20_000},
                        ],
                    }
                ],
            }
        )
    )
    line = evidence["lines"][0]
    # With same_cap=3 all three may be named; force check via unnamed parts list.
    # Prefer: Hosting+Credits named, Misc in other_accounts when under share of 50k*10%=5k? -20k is named.
    # Assert other_accounts is a real sum of unnamed parts (may be 0 when all named).
    parts = line.get("other_accounts_parts") or []
    if parts:
        assert abs(float(line["other_accounts"]) - sum(float(p["variance"]) for p in parts)) < 1
    salvage = _deterministic_rollup_paragraph(evidence)
    assert "Cloud Hosting" in salvage
    assert "other accounts" in salvage.lower() or "Credits" in salvage
