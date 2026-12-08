"""Budget and year-to-date say how the business operated. They do not name customers."""

from __future__ import annotations

from app.services.commentary.operating_window import (
    closed_quarter_months,
    complete_quarters,
    describe_seasonality,
    operating_clause,
    seasonality_sentence,
)
from app.services.commentary.revenue_rollup import RevenueSectionIn, build_revenue_evidence
from app.services.commentary.standard_writer import money, write_standard_paragraph


def test_a_smooth_year_follows_last_years_seasonal_pattern() -> None:
    # Each month is the same share. A one-point drift stays on the pattern.
    current = [100, 110, 120, 130]
    baseline = [90, 100, 110, 115]
    stamp = describe_seasonality(current, baseline, ["January", "February", "March", "April"], compared_with="last year")
    assert stamp is not None
    assert stamp["similar"] is True
    assert seasonality_sentence(stamp) == "Revenue is following last year's seasonal pattern"


def test_a_month_off_the_historical_share_is_named() -> None:
    current = [100, 100, 100, 250]
    baseline = [100, 100, 100, 100]
    stamp = describe_seasonality(current, baseline, ["January", "February", "March", "April"], compared_with="last year")
    assert stamp is not None
    assert stamp["similar"] is False
    assert stamp["month"] == "April"
    text = seasonality_sentence(stamp)
    assert text.startswith("April is ")
    assert "of year-to-date revenue, against" in text
    assert text.endswith("last year")


def test_budget_seasonality_uses_the_budget_pattern() -> None:
    text = seasonality_sentence({"similar": True, "compared_with": "in the budget"})
    assert text == "Revenue is following the budget's seasonal pattern"


def test_july_is_not_a_closed_quarter() -> None:
    assert closed_quarter_months("2026-07") == []
    assert closed_quarter_months("2026-09") == ["2026-07", "2026-08", "2026-09"]
    assert complete_quarters("2026-07") == [
        (1, ["2026-01", "2026-02", "2026-03"]),
        (2, ["2026-04", "2026-05", "2026-06"]),
    ]


def test_budget_separates_in_line_from_a_real_gap() -> None:
    text = operating_clause(
        {
            "ships": True,
            "kind": "budget",
            "materiality": 10_000,
            "movements": [
                {"label": "New business", "actual": 1_039_701, "budget": 1_792_046},
                {"label": "Expansion", "actual": 100_000, "budget": 100_400},
                {"label": "Churn", "actual": 1_225_731, "budget": 630_940},
            ],
            "retention": {"current": 0.9924, "budget": 0.9988},
            "lines": [{"label": "Recurring services revenue", "actual": 710_900, "budget": 709_536}],
            "marketing": {
                "pipeline_actual": 6_000_000,
                "pipeline_budget": 4_000_000,
                "mql_actual": 100,
                "sql_actual": 30,
                "mql_budget": 100,
                "sql_budget": 50,
            },
        },
        money=money,
    )
    assert "New business of $1.04m is below the budget of $1.79m" in text
    assert "Expansion is in line with budget" in text
    assert "Churn of $1.23m is above the budget of $630.94k" in text
    assert "Net dollar retention of 99.2% is below the budget of 99.9%" in text
    assert "Recurring services revenue is in line with budget" in text
    assert "Pipeline created of $6.00m is above the budget of $4.00m" in text
    assert "MQL conversion of 30% is below the budget of 50%" in text
    assert "Clearwater" not in text


def test_ytd_trend_compares_last_year_the_quarter_and_pipeline() -> None:
    text = operating_clause(
        {
            "ships": True,
            "kind": "ytd",
            "lead": "Year to date",
            "compared_with": "last year",
            "materiality": 70_000,
            "current": {"new_business": 10_224_537, "expansion": 5_405_050, "net_new": 10_697_813},
            "prior": {"new_business": 5_244_925, "expansion": 3_345_338, "net_new": 6_725_732},
            "quarters": [
                {
                    "name": "Second-quarter",
                    "net_new": 5_803_021,
                    "net_new_prior": 2_916_758,
                    "materiality": 30_000,
                }
            ],
            "pipeline": {"month": "June", "current": 8_359_222, "prior": 4_915_860},
        },
        money=money,
    )
    assert "Year to date, new business is $10.22m and expansion is $5.41m" in text
    assert "against new business of $5.24m and expansion of $3.35m last year" in text
    assert "Second-quarter net new ARR is $5.80m, against $2.92m last year" in text
    assert "Ending pipeline in June is $8.36m, against $4.92m in June last year" in text


def test_the_budget_paragraph_uses_the_operating_clause() -> None:
    section = RevenueSectionIn.model_validate(
        {
            "comparison": "July 2026 vs budget",
            "comparison_kind": "budget",
            "section_id": "revenue",
            "period": "2026-07",
            "organization_id": "00000000-0000-4000-8000-000000000009",
            "materiality": 10_000,
            "parent": {"label": "Revenue", "variance": 14_000, "current": 7_860_000, "comparison_amount": 7_846_000},
            "lines": [
                {
                    "label": "4000 Subscription Revenue",
                    "variance": 14_000,
                    "current": 7_110_000,
                    "comparison_amount": 7_096_000,
                }
            ],
            "events": [{"customer": "Clearwater", "bucket": "new", "amount": 757_000, "event_kind": "new_business"}],
            "operating_window": {
                "ships": True,
                "kind": "budget",
                "materiality": 10_000,
                "movements": [{"label": "Churn", "actual": 1_225_731, "budget": 630_940}],
                "missing": [
                    {
                        "feed_id": "marketing_funnel",
                        "message": "Marketing pipeline and MQL conversion are not loaded for 2026-07, so they are not compared with budget.",
                    }
                ],
            },
        }
    )
    evidence = build_revenue_evidence(section)
    assert evidence["comparison_kind"] == "budget"
    prose = write_standard_paragraph(evidence)
    assert "Churn of $1.23m is above the budget of $630.94k" in prose
    assert "Clearwater" not in prose
    assert any(item.get("feed_id") == "marketing_funnel" for item in evidence["review_queue"])
