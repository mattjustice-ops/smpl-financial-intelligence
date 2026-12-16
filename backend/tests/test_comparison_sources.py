"""Executive comparisons cite the reporting engine's sources."""

from app.services.commentary.comparison_sources import _path_parts, _path_story, arr_window, attach_comparison_sources
from app.services.reporting.statement_commentary import build_statement_commentary


def _package():
    ts = {
        "Actual": {
            "is": {
                "2026-01": {"revenue": 70},
                "2026-02": {"revenue": 75},
                "2026-03": {"revenue": 85},
                "2026-04": {"revenue": 90},
                "2026-05": {"revenue": 80},
                "2026-06": {"revenue": 100},
            },
            "bs": {},
            "cfs": {},
        },
        "Budget": {"is": {"2026-06": {"revenue": 90}}, "bs": {}, "cfs": {}},
        "Forecast": {"is": {}, "bs": {}, "cfs": {}},
    }
    history = {
        "is": {
            "2025-01": {"revenue": 30},
            "2025-02": {"revenue": 32},
            "2025-03": {"revenue": 35},
            "2025-04": {"revenue": 40},
            "2025-05": {"revenue": 45},
            "2025-06": {"revenue": 50},
        },
        "heads": {"2025-06": 180},
    }
    return build_statement_commentary(close="2026-06", ts=ts, history=history), ts, history


def test_both_years_come_from_one_waterfall_series():
    series = {
        "2026-06": {"arr_bop": 100, "arr_eop": 130, "arr_nb": 40, "arr_exp": 10, "arr_cont": -5, "arr_churn": -15},
        "2025-06": {"arr_bop": 70, "arr_eop": 90, "arr_nb": 25, "arr_exp": 5, "arr_cont": -2, "arr_churn": -8},
    }
    assert arr_window(series, ["2026-06"])["new_business"] == 40
    assert arr_window(series, ["2025-06"])["new_business"] == 25
    assert arr_window(series, ["2025-06"])["churn"] == 8
    assert arr_window(series, ["2024-06"]) is None


def test_year_over_year_keeps_the_customer_story_beside_the_waterfall():
    package, ts, history = _package()
    waterfalls = {
        "Actual": {
            "2026-06": {"arr_bop": 100, "arr_eop": 130, "arr_nb": 40, "arr_exp": 10, "arr_cont": -5, "arr_churn": -15},
            "2026-05": {"arr_bop": 80, "arr_eop": 100, "arr_nb": 30, "arr_exp": 5, "arr_cont": 0, "arr_churn": -15},
            "2025-06": {"arr_bop": 70, "arr_eop": 90, "arr_nb": 25, "arr_exp": 5, "arr_cont": -2, "arr_churn": -8},
        },
        "Budget": {
            "2026-06": {"arr_bop": 100, "arr_eop": 150, "arr_nb": 60, "arr_exp": 10, "arr_cont": -5, "arr_churn": -15},
        },
    }
    attach_comparison_sources(
        package,
        ts=ts,
        history=history,
        workforce={"months": ["2026-06"], "heads_total": [200], "heads_budget_total": [210]},
        waterfalls=waterfalls,
        customer_story="Ending ARR was held across 10 customers.",
        load_customer_story=False,
    )
    by_id = {item["id"]: item["sources"] for item in package["comparisons"]}
    assert by_id["yoy"]["customer_story"] == "Ending ARR was held across 10 customers."
    assert by_id["yoy"]["arr"]["base"]["new_business"] == 25
    assert by_id["yoy"]["headcount"]["prior"] == 180
    assert by_id["yoy"]["headcount"]["current"] == 200
    assert by_id["budget"]["arr"]["base"]["new_business"] == 60
    assert "customer_story" not in by_id["budget"]
    assert by_id["budget"]["headcount"]["prior"] == 210
    assert by_id["mom"]["arr"]["base"]["new_business"] == 30
    assert by_id["ytd"]["revenue_path"].startswith("Revenue")
    assert "Net new ARR" not in by_id["ytd"]["revenue_path"]
    assert by_id["ytd"]["path_story"].startswith("Revenue")
    assert by_id["ytd"]["path_story"].endswith(".")


def test_year_to_date_headcount_is_the_same_months_last_year():
    from app.services.commentary.comparison_sources import _headcount

    counted = _headcount(
        {
            "months": ["2026-07"],
            "heads_total": [224],
            "ytd_headcount": {
                "current_sum": 1530,
                "prior_sum": 1319,
                "months": 7,
                "current_from": "2026-01",
                "current_to": "2026-07",
                "prior_from": "2025-01",
                "prior_to": "2025-07",
            },
        },
        {"2025-12": 212},
        "ytd",
        ["2026-01", "2026-07"],
        ["2025-01", "2025-07"],
    )
    assert counted["current_sum"] == 1530
    assert counted["prior_sum"] == 1319
    assert counted["prior_from"] == "2025-01"
    assert counted["current_to"] == "2026-07"
    assert "prior_period" not in counted
    assert counted["prior"] != 212
    missing = _headcount(
        {"months": ["2026-07"], "heads_total": [224]},
        {"2025-12": 212},
        "ytd",
        ["2026-01", "2026-07"],
        ["2025-01", "2025-07"],
    )
    assert missing is None


def test_budget_path_movements_are_the_year_not_the_close_month():
    months = [f"2026-{month:02d}" for month in range(1, 7)]

    def row(new_business: int) -> dict:
        return {"arr_bop": 1, "arr_eop": 1, "arr_nb": new_business, "arr_exp": 0, "arr_cont": 0, "arr_churn": 0}

    actual = {month: row(10_000_000 if month != "2026-06" else 1_000_000) for month in months}
    budget = {month: row(20_000_000) for month in months}
    kwargs = dict(
        current={"new_business": 999, "expansion": 0, "contraction": 0, "churn": 0},
        base={"new_business": 1, "expansion": 0, "contraction": 0, "churn": 0},
        waterfalls={"Actual": actual, "Budget": budget},
    )
    revenue, arr = _path_parts({}, {}, "budget", "2026-06", **kwargs)
    text = _path_story({}, {}, "budget", "2026-06", **kwargs)
    assert revenue == ""
    assert arr.startswith("Net new ARR")
    assert "not following" not in arr
    assert "in in the budget" not in text
    assert "$10.00M" in arr
    assert "$999" not in text
    assert "over the period" not in arr


def test_a_period_within_ten_percent_leads_with_the_two_totals():
    from app.services.commentary.comparison_sources import _discussion_money
    from app.services.commentary.operating_window import board_path_sentence

    text = board_path_sentence(
        {
            "subject": "Net new ARR",
            "compared_with": "in the budget",
            "labels": ["January", "February", "March", "April", "May", "June", "July"],
            "current": [1_850_000] * 6 + [770_000],
            "baseline": [1_800_000] * 6 + [2_060_000],
        },
        _discussion_money,
    )
    assert text.startswith("Net new ARR is in line with the budget over the period, $11.87M against $12.86M in the budget")
    assert "running lower" not in text.split(". ")[0]
    assert "July" in text


def test_retention_composition_counts_who_stayed_and_skips_a_stock_that_does_not_foot():
    from app.services.commentary.customer_comparison import composition_clause

    stamp = {
        "bridge_foots": True,
        "stayers": 2,
        "stayer_arr": 110,
        "stayer_arr_prior": 100,
        "left": 1,
        "joined": 1,
        "buckets": {
            "expansion": {"amount": 20, "count": 1},
            "contraction": {"amount": 10, "count": 1},
            "churn": {"amount": 40, "count": 1},
            "new_customers": {"amount": 50, "count": 1},
        },
    }
    text = composition_clause(stamp, lambda amount: f"${amount:.0f}")
    assert "2 customers were in both months" in text
    assert "1 customer left, averaging $40" in text
    assert "1 joined, averaging $50" in text
    assert composition_clause({"bridge_foots": False, "stayers": 2}, lambda amount: "") == ""
