"""Closed-month cash bridge commissions cash is the GL cash line."""

from uuid import uuid4

from app.services.reporting.three_statement_payload import _read_actual_commission_cash_from_gl


def test_missing_gl_commission_cash_is_zero(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.services.warehouse.compile_schedules._gl_commission_cash_paid",
        lambda db, organization_id, period: None,
    )
    scenarios = {
        "Actual": {
            "2026-07": {
                "beginning_cash": 30000000.00,
                "collections": 4000000.00,
                "payroll": 3335106.16,
                "commission": 288872.31,
                "vendor": 3537812.17,
                "tax": 0.0,
                "interest": 0.0,
                "other_operating": 0.0,
                "capex": 0.0,
                "financing": 0.0,
                "ending_cash": 33272810.69,
            },
            "2026-09": {"commission": 350897.69, "ending_cash": 36626825.93},
        },
        "Forecast": {"2026-10": {"commission": 188999.94}},
    }
    _read_actual_commission_cash_from_gl(None, uuid4(), scenarios)
    assert scenarios["Actual"]["2026-07"]["commission"] == 0.0
    assert scenarios["Actual"]["2026-09"]["commission"] == 0.0
    assert scenarios["Forecast"]["2026-10"]["commission"] == 188999.94
    july = scenarios["Actual"]["2026-07"]
    walk = (
        july["beginning_cash"]
        + july["collections"]
        - july["payroll"]
        - july["commission"]
        - july["vendor"]
        - july["tax"]
        - july["interest"]
        - july["other_operating"]
        - july["capex"]
        + july["financing"]
    )
    assert july["unexplained"] == round(july["ending_cash"] - walk, 2)
    assert round(walk + july["unexplained"], 2) == july["ending_cash"]


def test_gl_commission_cash_line_is_the_bridge_amount(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.services.warehouse.compile_schedules._gl_commission_cash_paid",
        lambda db, organization_id, period: 0 if period == "2026-07" else None,
    )
    scenarios = {"Actual": {"2026-07": {"commission": 288872.31}}}
    _read_actual_commission_cash_from_gl(None, uuid4(), scenarios)
    assert scenarios["Actual"]["2026-07"]["commission"] == 0.0
