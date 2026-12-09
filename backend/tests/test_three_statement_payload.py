"""Unit tests for unified outlook payload helpers."""

from __future__ import annotations

import pytest

from app.services.reporting.three_statement_payload import (
    _calculate_cfs_row,
    _enrich_is,
    _normalize_bs_display,
    _normalize_mrr_metrics,
    _wf_row_from_mrr,
)


def test_actual_arr_keeps_an_unmapped_deal_off_the_named_lines() -> None:
    from app.services.reporting.three_statement_payload import _assemble_actual_arr

    rows = _assemble_actual_arr(
        {"2026-06": {"arr_nb": 10.0}},
        {"2026-06": 4.0},
        {"2026-05": 100.0, "2026-06": 110.0},
    )

    june = rows["2026-06"]
    assert june["arr_bop"] == 100.0
    assert june["arr_nb"] == 10.0
    assert june["arr_eop"] == 110.0
    assert june["arr_unmapped"] == 4.0
    assert "arr_tie_gap" not in june
    short = _assemble_actual_arr({"2026-06": {"arr_nb": 10.0}}, {}, {"2026-05": 100.0, "2026-06": 105.0})
    assert short["2026-06"]["arr_tie_gap"] == -5.0
    opened = _assemble_actual_arr({}, {}, {"2023-12": 52_000_000.0, "2024-01": 52_746_076.99})
    assert opened["2024-01"]["arr_bop"] == 52_000_000.0


def test_normalize_mrr_metrics_derives_net_new_and_retention() -> None:
    metrics = _normalize_mrr_metrics(
        {
            "arr_bop": 86_100_000.0,
            "arr_nb": 1_200_000.0,
            "arr_exp": 500_000.0,
            "arr_react": 100_000.0,
            "arr_cont": 200_000.0,
            "arr_churn": 300_000.0,
            "arr_eop": 87_400_000.0,
        }
    )

    assert metrics["arr_nn"] == 1_300_000.0
    assert round(metrics["grr"], 4) == round((86_100_000 - 200_000 - 300_000) / 86_100_000, 4)
    assert round(metrics["nrr"], 4) == round((86_100_000 + 500_000 + 100_000 - 200_000 - 300_000) / 86_100_000, 4)


def test_build_arr_waterfall_table_uses_actual_through_close() -> None:
    """Actual months through close_month must come from actual_mrr, not forecast."""
    from unittest.mock import MagicMock
    import uuid

    from app.services.reporting.three_statement_payload import build_arr_waterfall_table

    org_id = uuid.uuid4()
    db = MagicMock()

    def fake_read(_db, _org, table_name):
        if table_name == "forecast_mrr_waterfall":
            return [
                {
                    "period": "2026-07",
                    "beginning_arr": 86_100_000.0,
                    "new_business_arr": 1_866_715.0,
                    "expansion_arr": 995_197.0,
                    "contraction_arr": 371_121.0,
                    "churn_arr": 612_563.0,
                    "reactivation_arr": 307_478.0,
                    "ending_arr": 88_076_000.0,
                }
            ]
        return []

    import app.services.reporting.three_statement_payload as payload_mod

    original = payload_mod._read_statement_table
    original_actual = payload_mod.actual_arr_by_period
    payload_mod._read_statement_table = fake_read
    payload_mod.actual_arr_by_period = lambda _db, _org: {
        "2026-06": {
            "arr_bop": 83_445_000.0,
            "arr_nb": 1_920_000.0,
            "arr_exp": 980_000.0,
            "arr_cont": 225_000.0,
            "arr_churn": 115_000.0,
            "arr_react": 95_000.0,
            "arr_eop": 86_100_000.0,
        }
    }
    try:
        table = build_arr_waterfall_table(
            db,
            org_id,
            as_of="2026-06",
            start_period="2026-01",
            end_period="2026-12",
        )
    finally:
        payload_mod._read_statement_table = original
        payload_mod.actual_arr_by_period = original_actual

    assert table["Ending"][5] == 86_100_000.0
    assert table["Ending"][6] == 88_076_000.0
    assert table["Beginning"][5] == 83_445_000.0
    assert not any(k.startswith("Budget_") for k in table)


def test_forecast_arr_rolls_its_own_movements_from_the_actual_close() -> None:
    from app.services.reporting.three_statement_payload import roll_forecast_arr

    def row(bop, nb, eop):
        return {"arr_bop": bop, "arr_nb": nb, "arr_exp": 0.0, "arr_react": 0.0, "arr_cont": 0.0, "arr_churn": 0.0, "arr_eop": eop}

    actual = {"2026-07": row(85_000_000.0, 1_073_691.0, 86_073_691.0)}
    forecast = {
        "2026-07": row(82_000_000.0, 896_379.0, 82_896_379.0),
        "2026-08": row(82_896_379.0, 1_255_858.0, 84_152_237.0),
        "2026-09": row(84_152_237.0, 1_370_027.0, 85_522_264.0),
    }
    rolled = roll_forecast_arr(actual, forecast, as_of="2026-07", periods=["2026-07", "2026-08", "2026-09"])

    assert "2026-07" not in rolled
    assert rolled["2026-08"]["arr_bop"] == 86_073_691.0
    assert rolled["2026-08"]["arr_eop"] == 86_073_691.0 + 1_255_858.0
    assert rolled["2026-09"]["arr_bop"] == rolled["2026-08"]["arr_eop"]
    assert rolled["2026-09"]["arr_eop"] - rolled["2026-09"]["arr_bop"] == forecast["2026-09"]["arr_eop"] - forecast["2026-09"]["arr_bop"]
    assert rolled["2026-08"]["planned_arr_bop"] == 82_896_379.0
    assert forecast["2026-08"]["arr_bop"] == 82_896_379.0


def test_forecast_arr_month_without_its_change_ends_unknown() -> None:
    from app.services.reporting.three_statement_payload import roll_forecast_arr

    actual = {"2026-07": {"arr_eop": 86_073_691.0}}
    forecast = {"2026-08": {"arr_nb": 1_000_000.0}, "2026-09": {"arr_bop": 1.0, "arr_eop": 2.0}}
    rolled = roll_forecast_arr(actual, forecast, as_of="2026-07", periods=["2026-08", "2026-09"])

    assert rolled["2026-08"]["arr_eop"] is None
    assert rolled["2026-09"]["arr_bop"] is None


def test_a_forecast_month_opened_on_the_close_uses_the_actual_prior_balance_sheet() -> None:
    from app.services.reporting.three_statement_payload import _resolve_prior_bs

    forecast = {"2026-07": {"cash": 29_550_669.0}, "2026-08": {"cash": 31_642_026.0}}
    actual = {"2026-07": {"cash": 32_991_166.0}}

    assert _resolve_prior_bs("2026-08", forecast, cross_scenario_bs=actual)["cash"] == 29_550_669.0
    assert _resolve_prior_bs("2026-08", forecast, cross_scenario_bs=actual, closed_through="2026-07")["cash"] == 32_991_166.0
    assert _resolve_prior_bs("2026-09", forecast, cross_scenario_bs=actual, closed_through="2026-07")["cash"] == 31_642_026.0


def _budget_wf_table(budget_rows):
    from unittest.mock import MagicMock
    import uuid

    import app.services.reporting.three_statement_payload as payload_mod

    def fake_read(_db, _org, table_name):
        return budget_rows if table_name == "budget_mrr_waterfall" else []

    original = payload_mod._read_statement_table
    original_actual = payload_mod.actual_arr_by_period
    payload_mod._read_statement_table = fake_read
    payload_mod.actual_arr_by_period = lambda _db, _org: {}
    try:
        return payload_mod.build_arr_waterfall_table(
            MagicMock(), uuid.uuid4(), as_of="2026-06", start_period="2026-01", end_period="2026-03"
        )
    finally:
        payload_mod._read_statement_table = original
        payload_mod.actual_arr_by_period = original_actual


def test_build_arr_waterfall_table_carries_loaded_budget_rows() -> None:
    table = _budget_wf_table([
        {"period": "2026-01", "beginning_arr": 75_000_000.0, "new_business_arr": 1_338_851.0,
         "expansion_arr": 503_649.0, "contraction_arr": 183_600.0, "churn_arr": 432_600.0,
         "reactivation_arr": 0.0, "ending_arr": 76_226_300.0},
        {"period": "2026-03", "beginning_arr": 77_638_750.0, "new_business_arr": 1_821_494.0,
         "expansion_arr": 445_106.0, "contraction_arr": 214_200.0, "churn_arr": 463_500.0,
         "reactivation_arr": 0.0, "ending_arr": 79_227_650.0},
    ])

    assert table["Budget_Beginning"] == [75_000_000.0, None, 77_638_750.0]
    assert table["Budget_New_Business"][0] == 1_338_851.0
    assert table["Budget_Contraction"][0] == -183_600.0
    assert table["Budget_Churn"][2] == -463_500.0
    assert table["Budget_Ending"] == [76_226_300.0, None, 79_227_650.0]
    roll = sum(table[k][0] for k in ("Budget_Beginning", "Budget_New_Business", "Budget_Expansion",
                                     "Budget_Contraction", "Budget_Churn", "Budget_Reactivation"))
    assert roll == table["Budget_Ending"][0]


def test_retention_block_is_monthly_rates_by_scenario() -> None:
    from unittest.mock import MagicMock
    import uuid

    import app.services.reporting.three_statement_payload as payload_mod

    def movement(period, base, exp, cont, churn):
        return {"period": period, "beginning_arr": base, "new_business_arr": 0.0, "expansion_arr": exp,
                "reactivation_arr": 0.0, "contraction_arr": cont, "churn_arr": churn,
                "ending_arr": base + exp - cont - churn}

    tables = {
        "budget_mrr_waterfall": [movement("2026-06", 200.0, 4.0, 2.0, 0.0)],
        "forecast_mrr_waterfall": [movement("2026-06", 100.0, 9.0, 0.0, 0.0), movement("2026-07", 100.0, 0.0, 0.0, 5.0)],
    }
    actual = {
        "2026-05": {"arr_bop": 100.0, "arr_nb": 0.0, "arr_exp": 3.0, "arr_react": 0.0, "arr_cont": 1.0, "arr_churn": 2.0, "arr_eop": 100.0},
        "2026-06": {"arr_bop": 100.0, "arr_nb": 0.0, "arr_exp": 1.0, "arr_react": 0.0, "arr_cont": 1.0, "arr_churn": 1.0, "arr_eop": 99.0},
        "2026-07": {"arr_bop": 100.0, "arr_nb": 0.0, "arr_exp": 9.0, "arr_react": 0.0, "arr_cont": 0.0, "arr_churn": 0.0, "arr_eop": 109.0},
    }
    original = payload_mod._read_statement_table
    original_actual = payload_mod.actual_arr_by_period
    payload_mod._read_statement_table = lambda _db, _org, name: tables.get(name, [])
    payload_mod.actual_arr_by_period = lambda _db, _org: actual
    try:
        block = payload_mod.build_retention_block(
            MagicMock(), uuid.uuid4(), as_of="2026-06", start_period="2026-05", end_period="2026-07"
        )
    finally:
        payload_mod._read_statement_table = original
        payload_mod.actual_arr_by_period = original_actual

    assert block["Actual"] == {"2026-05": {"nrr": 1.0, "grr": 0.97}, "2026-06": {"nrr": 0.99, "grr": 0.98}}
    assert block["Budget"] == {"2026-06": {"nrr": 1.01, "grr": 0.99}}
    assert block["Forecast"] == {"2026-07": {"nrr": 0.95, "grr": 0.95}}


def test_build_arr_waterfall_table_omits_budget_rows_when_no_budget_is_loaded() -> None:
    assert not any(k.startswith("Budget_") for k in _budget_wf_table([]))


def test_wf_row_from_mrr_uses_negative_movement_signs() -> None:
    row = _wf_row_from_mrr(
        {
            "arr_bop": 86_100_000.0,
            "arr_nb": 1_200_000.0,
            "arr_exp": 500_000.0,
            "arr_react": 100_000.0,
            "arr_cont": 200_000.0,
            "arr_churn": 300_000.0,
            "arr_eop": 87_400_000.0,
        }
    )

    assert row["Beginning"] == 86_100_000.0
    assert row["Contraction"] == -200_000.0
    assert row["Churn"] == -300_000.0
    assert row["Ending"] == 87_400_000.0


def test_enrich_is_maps_tax_expense_and_derived_lines() -> None:
    row: dict[str, float | None] = {
        "revenue": 7_350_000.0,
        "gross_profit": 5_145_000.0,
        "sm": 2_499_000.0,
        "rd": 1_176_000.0,
        "ga": 808_500.0,
        "ebitda": 661_500.0,
        "da": 110_250.0,
        "interest": 40_000.0,
        "tax": 102_250.0,
        "net_income": 409_000.0,
    }
    _enrich_is(row)

    assert row["tax"] == 102_250.0
    assert row["op_income"] == 551_250.0
    assert row["pretax"] == 511_250.0


def test_normalize_bs_display_sets_board_aliases_only() -> None:
    row: dict[str, float | None] = {
        "dr": 1_176_000.0,
        "total_liabilities": 4_236_000.0,
        "equity": 51_077_800.0,
    }
    _normalize_bs_display(row)

    assert row["deferred_rev"] == 1_176_000.0
    assert row["total_le"] == 55_313_800.0


def test_bs_field_specs_prefers_short_warehouse_column_names() -> None:
    from app.services.reporting.three_statement_payload import BS_FIELD_SPECS, _period_dict_from_field_specs

    rows = [
        {
            "period": "2026-06",
            "cash": 50_257_902.27,
            "prepaids_and_other_current_assets": "",
            "property_and_equipment_net": None,
            "prepaids_and_other_current": 2_010_000.0,
            "ppe_net": 4_619_250.0,
        }
    ]
    bs = _period_dict_from_field_specs(rows, BS_FIELD_SPECS)["2026-06"]

    assert bs["prepaids"] == 2_010_000.0
    assert bs["prepaids_and_other_current_assets"] == 2_010_000.0
    assert bs["ppe"] == 4_619_250.0
    assert bs["property_and_equipment_net"] == 4_619_250.0


def test_calculate_cfs_row_uses_balance_sheet_deltas() -> None:
    is_row = {"net_income": 409_000.0, "da": 110_250.0, "sbc": 73_500.0}
    prior_bs = {
        "ar": 8_529_083.27,
        "ap": 5_497_518.52,
        "dr": 1_120_000.0,
        "prepaids": 2_025_000.0,
        "ppe": 4_876_500.0,
        "debt": 5_000_000.0,
        "cash": 49_755_808.25,
    }
    bs_row = {
        "ar": 9_065_000.0,
        "ap": 6_048_779.27,
        "dr": 1_176_000.0,
        "prepaids": 2_010_000.0,
        "ppe": 4_913_250.0,
        "debt": 5_000_000.0,
        "cash": 50_287_902.27,
    }

    cfs = _calculate_cfs_row(is_row, bs_row, prior_bs)

    assert cfs["chg_ar"] == pytest.approx(-535_916.73, abs=0.005)
    assert cfs["chg_ap"] == pytest.approx(551_260.75, abs=0.005)
    assert cfs["chg_dr"] == pytest.approx(56_000.0, abs=0.005)
    assert cfs["chg_prepaids"] == pytest.approx(15_000.0, abs=0.005)
    assert cfs["capex"] == pytest.approx(-147_000.0, abs=0.005)
    assert cfs["cfo"] == pytest.approx(679_094.02, abs=0.005)
    assert cfs["net_change"] == pytest.approx(532_094.02, abs=0.005)
    assert cfs["cash_tie_variance"] == pytest.approx(0.0, abs=0.005)
