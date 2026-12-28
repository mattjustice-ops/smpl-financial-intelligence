"""Saved forecast versions show Reactivation on the movement line."""

from types import SimpleNamespace

from app.services.forecast_version_service import stored_forecast_tables
from app.services.forecast_waterfall_movements import normalize_forecast_waterfall_tables


def _october_old_display() -> dict:
    return {
        "forecast_mrr_waterfall": [
            {
                "period": "2026-10",
                "beginning_arr": 87934517.97,
                "new_business_arr": 1326141.73,
                "expansion_arr": 489075.13,
                "reactivation_arr": 0,
                "contraction_arr": 24618.55,
                "churn_arr": 480000,
                "net_new_arr": 1310598.31,
                "ending_arr": 89245116.28,
            }
        ],
        "forecast_opportunities": [
            {"forecast_period": "2026-10", "opportunity_type": "New Business", "weighted_arr": 1029168.63},
            {"forecast_period": "2026-10", "opportunity_type": "Expansion", "weighted_arr": 546999.03},
            {"forecast_period": "2026-10", "opportunity_type": "Reactivation", "weighted_arr": 239049.20},
            {"forecast_period": "2026-10", "opportunity_type": "Contraction", "weighted_arr": 24618.55},
            {"forecast_period": "2026-10", "opportunity_type": "Churn", "weighted_arr": 240729.24},
        ],
    }


def test_old_saved_display_puts_winback_on_reactivation() -> None:
    tables = normalize_forecast_waterfall_tables(_october_old_display(), {"nb": 1, "exp": 1, "churn": 1})
    row = tables["forecast_mrr_waterfall"][0]
    assert row["new_business_arr"] == 1029168.63
    assert row["expansion_arr"] == 546999.03
    assert row["reactivation_arr"] == 239049.20
    assert row["contraction_arr"] == 24618.55
    assert row["churn_arr"] == 480000
    assert row["ending_arr"] == 89245116.28
    walked = (
        row["beginning_arr"]
        + row["new_business_arr"]
        + row["expansion_arr"]
        + row["reactivation_arr"]
        - row["contraction_arr"]
        - row["churn_arr"]
    )
    assert abs(walked - row["ending_arr"]) < 0.02


def test_november_no_start_stays_in_churn_so_ending_arr_holds() -> None:
    tables = normalize_forecast_waterfall_tables(
        {
            "forecast_mrr_waterfall": [
                {
                    "period": "2026-11",
                    "beginning_arr": 89245116.28,
                    "new_business_arr": 1317635.96,
                    "expansion_arr": 566383.04,
                    "reactivation_arr": 0,
                    "contraction_arr": 26270.25,
                    "churn_arr": 462595.71,
                    "ending_arr": 90640269.32,
                }
            ],
            "forecast_opportunities": [
                {"forecast_period": "2026-11", "opportunity_type": "New Business", "weighted_arr": 1189682.98},
                {"forecast_period": "2026-11", "opportunity_type": "Expansion", "weighted_arr": 566383.04},
                {"forecast_period": "2026-11", "opportunity_type": "Reactivation", "weighted_arr": 165569.11},
                {"forecast_period": "2026-11", "opportunity_type": "Contraction", "weighted_arr": 46482.09},
            ],
        },
        {"nb": 1, "exp": 1},
    )
    row = tables["forecast_mrr_waterfall"][0]
    assert row["reactivation_arr"] == 165569.11
    assert row["contraction_arr"] == 46482.09
    assert row["churn_arr"] == 480000
    assert row["ending_arr"] == 90640269.32


def test_movement_lines_already_on_the_version_stay() -> None:
    tables = {
        "forecast_mrr_waterfall": [
            {
                "period": "2026-10",
                "beginning_arr": 100,
                "new_business_arr": 40,
                "expansion_arr": 10,
                "reactivation_arr": 5,
                "contraction_arr": 2,
                "churn_arr": 3,
                "ending_arr": 150,
            }
        ],
        "forecast_opportunities": [
            {"forecast_period": "2026-10", "opportunity_type": "New Business", "weighted_arr": 40},
            {"forecast_period": "2026-10", "opportunity_type": "Expansion", "weighted_arr": 10},
            {"forecast_period": "2026-10", "opportunity_type": "Reactivation", "weighted_arr": 5},
            {"forecast_period": "2026-10", "opportunity_type": "Contraction", "weighted_arr": 2},
        ],
    }
    row = normalize_forecast_waterfall_tables(tables)["forecast_mrr_waterfall"][0]
    assert row["new_business_arr"] == 40
    assert row["reactivation_arr"] == 5
    assert row["churn_arr"] == 3


def test_export_reads_the_movement_lines() -> None:
    version = SimpleNamespace(results={"tables": _october_old_display()}, levers={"nb": 1, "exp": 1})
    row = stored_forecast_tables(version)["forecast_mrr_waterfall"][0]
    assert float(row["reactivation_arr"]) == 239049.20
    assert float(row["new_business_arr"]) == 1029168.63
