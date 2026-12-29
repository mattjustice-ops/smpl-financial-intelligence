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
            "2026-07": {"commission": 288872.31, "ending_cash": 33272810.69},
            "2026-09": {"commission": 350897.69, "ending_cash": 36626825.93},
        },
        "Forecast": {"2026-10": {"commission": 188999.94}},
    }
    _read_actual_commission_cash_from_gl(None, uuid4(), scenarios)
    assert scenarios["Actual"]["2026-07"]["commission"] == 0.0
    assert scenarios["Actual"]["2026-09"]["commission"] == 0.0
    assert scenarios["Forecast"]["2026-10"]["commission"] == 188999.94


def test_gl_commission_cash_line_is_the_bridge_amount(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.services.warehouse.compile_schedules._gl_commission_cash_paid",
        lambda db, organization_id, period: 0 if period == "2026-07" else None,
    )
    scenarios = {"Actual": {"2026-07": {"commission": 288872.31}}}
    _read_actual_commission_cash_from_gl(None, uuid4(), scenarios)
    assert scenarios["Actual"]["2026-07"]["commission"] == 0.0
