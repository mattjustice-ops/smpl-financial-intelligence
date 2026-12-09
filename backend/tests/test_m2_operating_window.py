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


def test_a_smooth_year_follows_last_years_path() -> None:
    current = [100, 110, 120, 130]
    baseline = [90, 100, 110, 115]
    stamp = describe_seasonality(current, baseline, ["January", "February", "March", "April"], compared_with="last year")
    assert stamp is not None
    assert stamp["similar"] is True
    assert seasonality_sentence(stamp, money) == "Revenue is following last year's path"


def test_a_steeper_climb_is_not_last_years_path() -> None:
    current = [5_900_000, 6_400_000, 7_860_000]
    baseline = [4_890_000, 5_030_000, 5_350_000]
    stamp = describe_seasonality(current, baseline, ["January", "April", "July"], compared_with="last year")
    assert stamp is not None
    assert stamp["similar"] is False
    text = seasonality_sentence(stamp, money)
    assert text == (
        "Revenue is not following last year's path. "
        "It rose from $5.90m in January to $7.86m in July, against $4.89m to $5.35m last year"
    )


def test_a_hump_names_january_the_step_up_and_july() -> None:
    current = [1_310_000, 1_500_000, 2_060_000, 1_860_000, 390_000]
    baseline = [735_000, 900_000, 884_000, 1_200_000, 1_030_000]
    stamp = describe_seasonality(
        current,
        baseline,
        ["January", "February", "May", "June", "July"],
        compared_with="last year",
        subject="Net new ARR",
    )
    assert stamp is not None
    assert stamp["similar"] is False
    text = seasonality_sentence(stamp, money)
    assert text == (
        "Net new ARR is not following last year's path. "
        "January is $1.31m against $735.00k last January. "
        "May and June are $2.06m and $1.86m, against $884.00k and $1.20m last year. "
        "July is $390.00k against $1.03m last July"
    )


def test_budget_seasonality_uses_the_budget_path() -> None:
    text = seasonality_sentence({"similar": True, "compared_with": "in the budget"}, money)
    assert text == "Revenue is following the budget's path"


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
    assert "New business is short of the budget, $1.04m against $1.79m" in text
    assert "Expansion is in line with budget" in text
    assert "Churn is higher than budget, $1.23m against $630.94k" in text
    assert "That leaves net dollar retention at 99.2% against a budget of 99.9%" in text
    assert "Recurring services revenue is in line with budget" in text
    assert "Pipeline created is $6.00m against a budget of $4.00m, while MQL conversion is 30% against 50%" in text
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
    assert "Year to date is ahead of last year. New business is $10.22m against $5.24m, and expansion is $5.41m against $3.35m" in text
    assert "Net new ARR is $10.70m against $6.73m" in text
    assert "Second-quarter net new ARR is $5.80m, against $2.92m last year" in text
    assert "Ending pipeline in June is $8.36m, against $4.92m in June last year" in text


def test_budget_names_the_loss_share_spend_and_channel() -> None:
    text = operating_clause(
        {
            "ships": True,
            "kind": "budget",
            "materiality": 10_000,
            "movements": [
                {"label": "New business", "actual": 1_000_000, "budget": 1_800_000},
                {"label": "Expansion", "actual": 400_000, "budget": 400_000},
                {"label": "Contraction", "actual": 200_000, "budget": 100_000},
                {"label": "Churn", "actual": 500_000, "budget": 200_000},
            ],
            "retention": {"current": 0.97, "budget": 1.01},
            "marketing": {
                "pipeline_actual": 3_080_000,
                "pipeline_budget": 6_040_000,
                "mql_actual": 100,
                "sql_actual": 82,
                "mql_budget": 100,
                "sql_budget": 73,
                "spend_actual": 180_000,
                "spend_budget": 300_000,
                "channel": {"name": "Search", "rate": 0.41, "rate_compared": 0.22},
            },
        },
        money=money,
    )
    assert "Churn and contraction were 50% of new business and expansion, against 14% in the budget" in text
    assert "That leaves net dollar retention at 97.0% against a budget of 101.0%" in text
    assert "MQL conversion is 82% against 73%" in text
    assert "Marketing spend is $180.00k against a budget of $300.00k" in text
    assert "Each dollar of marketing spend created $17.11 of pipeline, against $20.13 in the budget" in text
    assert "Search closed 41% of the pipeline it created, against 22% in the budget" in text


def test_year_to_date_adds_spend_and_conversion_when_both_years_are_loaded() -> None:
    text = operating_clause(
        {
            "ships": True,
            "kind": "ytd",
            "lead": "Year to date",
            "compared_with": "last year",
            "materiality": 70_000,
            "current": {"new_business": 10_224_537, "expansion": 5_405_050, "net_new": 10_697_813},
            "prior": {"new_business": 5_244_925, "expansion": 3_345_338, "net_new": 6_725_732},
            "marketing": {
                "compared_with": "last year",
                "spend": 1_200_000,
                "spend_compared": 1_500_000,
                "pipeline": 8_000_000,
                "pipeline_compared": 6_000_000,
                "mql": 400,
                "sql": 200,
                "mql_compared": 500,
                "sql_compared": 150,
            },
        },
        money=money,
    )
    assert "Year to date is ahead of last year." in text
    assert "Marketing spend is $1.20m against $1.50m last year." in text
    assert "MQL conversion is 50% against 30% last year." in text
    assert "Each dollar of marketing spend created $6.67 of pipeline, against $4.00 last year." in text
    assert "Clearwater" not in text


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
    assert "Churn is higher than budget, $1.23m against $630.94k" in prose
    assert "Clearwater" not in prose
    assert any(item.get("feed_id") == "marketing_funnel" for item in evidence["review_queue"])
