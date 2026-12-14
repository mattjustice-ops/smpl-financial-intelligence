"""Executive comparisons cite the reporting engine's sources."""

from app.services.commentary.comparison_sources import arr_window, attach_comparison_sources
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
    assert by_id["ytd"]["path_story"].startswith("Revenue")
    assert by_id["ytd"]["path_story"].endswith(".")
