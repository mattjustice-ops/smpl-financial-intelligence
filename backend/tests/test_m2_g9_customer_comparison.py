"""YoY describes the book. Customer names stay off year-to-date and budget."""

from __future__ import annotations

import uuid

from app.api.commentary_routes import _customers_for_member
from app.services.commentary.customer_comparison import compare_customer_stocks
from app.services.commentary.revenue_rollup import (
    RevenueSectionIn,
    build_revenue_evidence,
)
from app.services.commentary.standard_writer import write_standard_paragraph

ORG = "00000000-0000-4000-8000-000000000009"


def _rows_now() -> list[dict]:
    return [
        {"customer": "Clearwater", "ending_arr": 400_000, "product": "Platform"},
        {"customer": "Acme", "ending_arr": 220_000, "product": "Messages"},
        {"customer": "Northwind", "ending_arr": 80_000, "product": "Platform"},
    ]


def _rows_then() -> list[dict]:
    return [
        {"customer": "Clearwater", "ending_arr": 250_000, "product": "Platform"},
        {"customer": "Northwind", "ending_arr": 180_000, "product": "Platform"},
        {"customer": "Older Co", "ending_arr": 50_000, "product": "Platform"},
    ]


def test_ending_arr_bridge_foots_and_names_the_material_customer() -> None:
    stamp = compare_customer_stocks(_rows_now(), _rows_then(), materiality=10_000)
    assert stamp is not None
    assert stamp["bridge_foots"] is True
    assert stamp["customers_prior"] == 3
    assert stamp["customers"] == 3
    # 700k - 480k = 220k. Expansion 150k + new 220k - contraction 100k - churn 50k.
    assert stamp["ending_arr"] - stamp["ending_arr_prior"] == 220_000
    assert stamp["buckets"]["expansion"]["lead"] == "Clearwater"
    assert stamp["buckets"]["expansion"]["amount"] == 150_000
    assert stamp["buckets"]["new_customers"]["lead"] == "Acme"
    assert stamp["new_products"][0]["product"] == "Messages"
    assert stamp["new_products"][0]["customers"] == 1


def test_a_missing_year_does_not_invent_customers() -> None:
    assert compare_customer_stocks(_rows_now(), [], materiality=10_000) is None
    assert compare_customer_stocks([], _rows_then(), materiality=10_000) is None


def _section(kind: str, *, comparison: dict | None = None) -> RevenueSectionIn:
    payload = {
        "comparison": "Jul 2026 vs Jul 2025",
        "comparison_kind": kind,
        "section_id": "revenue",
        "period": "2026-07",
        "organization_id": ORG,
        "materiality": 10_000,
        "parent": {
            "label": "Revenue",
            "variance": 2_510_000,
            "current": 7_860_000,
            "comparison_amount": 5_350_000,
        },
        "lines": [
            {
                "label": "4000 Subscription Revenue",
                "variance": 2_270_000,
                "current": 7_110_000,
                "comparison_amount": 4_840_000,
            }
        ],
    }
    if comparison is not None:
        payload["customer_comparison"] = comparison
        payload["customer_arr_history"] = {"ships": True, "status": "pass", "source": "ending_arr_stock"}
    return RevenueSectionIn.model_validate(payload)


def test_loaded_licenses_and_plan_explain_the_expansion() -> None:
    from app.services.commentary.customer_comparison import customer_comparison_clause

    now = [{**row, "qty": 12, "uom": "license"} for row in _rows_now()]
    then = [{**row, "qty": 8, "uom": "license"} for row in _rows_then()]
    stamp = compare_customer_stocks(now, then, materiality=10_000)
    assert stamp is not None
    stamp["plan"] = {
        "actual_expansion": 1_200_000,
        "forecast_expansion": 900_000,
        "budget_expansion": 1_500_000,
    }
    text = customer_comparison_clause(stamp, revenue_current=7_110_000, revenue_prior=4_840_000)
    assert "Average licenses per customer are up 4, from 8 to 12." in text
    assert "forecast" not in text.casefold()
    assert "budget" not in text.casefold()
    assert "Clearwater" not in text


def test_retention_and_last_years_mix_are_business_facts() -> None:
    from app.services.commentary.customer_comparison import customer_comparison_clause

    stamp = compare_customer_stocks(_rows_now(), _rows_then(), materiality=10_000)
    assert stamp is not None
    stamp["retention"] = {"current": 1.018, "prior": 1.02}
    stamp["prior_growth"] = {
        "new_customers": {"amount": 40_000},
        "expansion": {"amount": 160_000},
    }
    text = customer_comparison_clause(stamp, revenue_current=7_110_000, revenue_prior=4_840_000)
    assert "Net dollar retention decreased from 102.0% to 101.8%, 20 basis points." in text
    assert "Last year expansion was 80% of growth. This year new business is 59%." in text
    assert "Clearwater" not in text


def test_fifty_more_customers_is_the_count_driver() -> None:
    from app.services.commentary.customer_comparison import customer_comparison_clause

    text = customer_comparison_clause(
        {"ships": True, "customers": 90, "customers_prior": 40, "bridge_foots": False},
        revenue_current=9_000_000,
        revenue_prior=2_000_000,
    )
    assert "Customers increased from 40 to 90, and average revenue per customer increased from $50.00k to $100.00k." in text
    assert "forecast" not in text


def test_yoy_paragraph_says_count_average_and_mix() -> None:
    stamp = compare_customer_stocks(_rows_now(), _rows_then(), materiality=10_000)
    prose = write_standard_paragraph(build_revenue_evidence(_section("yoy", comparison=stamp)))
    assert "Customers were unchanged at 3, and average revenue per customer increased from $1.61m to $2.37m." in prose
    assert "New business is the majority of the increase" in prose
    assert "4000 Subscription Revenue increased $2.27m to $7.11m." in prose
    assert "forecast" not in prose.casefold()
    assert "budget" not in prose.casefold()
    assert "Clearwater" not in prose
    assert "Acme" not in prose
    assert "Messages is new versus last year" in prose
    assert "continuity note" not in prose.casefold()
    # Ending ARR is not presented as the recognized-revenue variance.
    assert "driven by Clearwater" not in prose


def test_yoy_without_both_stocks_does_not_name_a_customer(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.api.commentary_routes.get_organization_or_404",
        lambda db, org, module="board_export": object(),
    )
    monkeypatch.setattr(
        "app.services.commentary.revenue_rollup._load_customer_ending_rows",
        lambda db, org, period: [],
    )
    attached = _customers_for_member(_section("yoy"), object())
    assert attached.customer_comparison is None
    prose = write_standard_paragraph(build_revenue_evidence(attached))
    assert "Clearwater" not in prose
    assert "Customers" not in prose
    feeds = [item.get("feed_id") for item in (build_revenue_evidence(attached).get("reporting_queue") or [])]
    assert "customer_arr_history" in feeds


def test_the_rollup_route_loads_yoy_customer_stocks(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.api.commentary_routes.get_organization_or_404",
        lambda db, org, module="board_export": object(),
    )

    def rows(db, org, period):
        if str(period).startswith("2025"):
            return _rows_then()
        return _rows_now()

    monkeypatch.setattr("app.services.commentary.revenue_rollup._load_customer_ending_rows", rows)
    attached = _customers_for_member(_section("yoy"), object())
    assert attached.events == []
    assert attached.customer_comparison["buckets"]["expansion"]["lead"] == "Clearwater"
    prose = write_standard_paragraph(build_revenue_evidence(attached))
    assert "Clearwater" not in prose
    assert "New business is the majority of the increase" in prose
    assert uuid.UUID(ORG)


def test_a_footed_book_explains_who_stayed_left_and_joined() -> None:
    from app.services.commentary.customer_comparison import customer_comparison_clause

    stamp = compare_customer_stocks(_rows_now(), _rows_then(), materiality=10_000)
    assert stamp is not None
    stamp["source"] = "subscription_book"
    stamp["new_business_compare"] = {
        "customers": 12,
        "amount": 1_039_701,
        "customers_prior": 10,
        "amount_prior": 867_297,
        "prior_month": "July 2025",
    }
    stamp["renewal_cohort"] = {
        "started": 18,
        "renewed": 15,
        "flat": 11,
        "stepped": 4,
        "started_month": "January 2025",
        "renewed_month": "January 2026",
        "average_step": 45.2,
    }
    text = customer_comparison_clause(stamp, revenue_current=7_110_000, revenue_prior=4_840_000)
    assert "Average ending ARR increased from $160.00k to $233.33k." in text
    assert "2 customers were in both months." in text
    assert "1 customer left, averaging $50.00k of ending ARR, and 1 joined, averaging $220.00k." in text
    assert "New business was 12 customers and $1.04m, against 10 customers and $867.30k in July 2025." in text
    assert "Of the 18 customers who started in January 2025, 15 renewed in January 2026 and 11 of those renewals were flat." in text
    assert "4 renewed with expansion or contraction, averaging 45.2% of the renewed ARR." in text
    assert "New business is the majority" not in text
    assert "price" not in text.casefold()
    assert "Clearwater" not in text


def test_a_month_without_renewals_does_not_invent_a_cohort() -> None:
    from app.services.commentary.customer_comparison import customer_comparison_clause

    stamp = compare_customer_stocks(_rows_now(), _rows_then(), materiality=10_000)
    assert stamp is not None
    stamp["source"] = "subscription_book"
    stamp["renewal_cohort"] = {
        "started": 10,
        "renewed": 0,
        "flat": 0,
        "stepped": 0,
        "started_month": "July 2025",
        "renewed_month": "July 2026",
    }
    text = customer_comparison_clause(stamp, revenue_current=7_110_000, revenue_prior=4_840_000)
    assert "renewed" not in text.casefold()


def test_stayers_are_split_into_expansion_and_contraction() -> None:
    from app.services.commentary.customer_comparison import customer_comparison_clause

    stamp = compare_customer_stocks(_rows_now(), _rows_then(), materiality=10_000)
    assert stamp is not None
    stamp["source"] = "subscription_book"
    text = customer_comparison_clause(stamp, revenue_current=7_110_000, revenue_prior=4_840_000)
    assert "2 customers were in both months." in text
    assert "1 customer expanded by $150.00k and 1 customer contracted by $100.00k, so their ending ARR rose from $430.00k to $480.00k." in text
    assert "Clearwater" not in text


def test_a_lower_retention_rate_cites_the_mix() -> None:
    from app.services.commentary.customer_comparison import customer_comparison_clause

    stamp = compare_customer_stocks(_rows_now(), _rows_then(), materiality=10_000)
    assert stamp is not None
    stamp["retention"] = {"current": 0.972, "prior": 1.004}
    stamp["retention_mix"] = {
        "prior_label": "July 2025",
        "current": {
            "new_customers": {"amount": 1_000_000},
            "expansion": {"amount": 200_000},
            "contraction": {"amount": 300_000},
            "churn": {"amount": 500_000},
            "beginning": {"amount": 10_000_000},
        },
        "prior": {
            "new_customers": {"amount": 800_000},
            "expansion": {"amount": 700_000},
            "contraction": {"amount": 100_000},
            "churn": {"amount": 200_000},
            "beginning": {"amount": 10_000_000},
        },
    }
    text = customer_comparison_clause(stamp, revenue_current=7_110_000, revenue_prior=4_840_000)
    assert "Net dollar retention decreased from 100.4% to 97.2%, 320 basis points." in text
    assert "Churn and contraction were 67% of new business and expansion, against 20% in July 2025." in text
    assert "Expansion was 2.0% of the starting book, against 7.0%." in text


def test_year_over_year_marketing_uses_the_loaded_sides_only() -> None:
    from app.services.commentary.customer_comparison import customer_comparison_clause

    stamp = compare_customer_stocks(_rows_now(), _rows_then(), materiality=10_000)
    assert stamp is not None
    stamp["marketing"] = {
        "compared_with": "July 2025",
        "pipeline": 3_080_000,
        "pipeline_compared": 6_040_000,
        "mql": 100,
        "sql": 82,
        "mql_compared": 100,
        "sql_compared": 73,
        "spend": 210_000,
        "spend_compared": 340_000,
        "channel": {"name": "Search", "rate": 0.41, "rate_compared": 0.22},
    }
    text = customer_comparison_clause(stamp, revenue_current=7_110_000, revenue_prior=4_840_000)
    assert "Pipeline created is $3.08m against $6.04m in July 2025." in text
    assert "MQL conversion is 82% against 73% in July 2025." in text
    assert "Marketing spend is $210.00k against $340.00k in July 2025." in text
    assert "Each dollar of marketing spend created $14.67 of pipeline, against $17.76 in July 2025." in text
    assert "Search closed 41% of the pipeline it created, against 22% in July 2025." in text
    assert "Clearwater" not in text
