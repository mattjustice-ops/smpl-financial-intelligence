"""A tie-out check must sum every component of the total it validates.

Both bugs these tests guard against produced the same failure mode: a check
omitted a line the source total included, so correct data was reported as
broken. Thirty of thirty-seven reported failures on the demo org were this,
which is worse than no validation because it trains everyone to ignore the
banner and hides the real breaks among the noise.
"""

from __future__ import annotations

from decimal import Decimal

from app.services.dashboard.waterfall_attribution_service import (
    cash_flow_attribution_view,
)
from app.services.reporting.cash_walk_gl import WALK_LINES, walk_net
from app.services.financial_statements.financial_statement_mapper import (
    BALANCE_SHEET_LINES,
)
from app.services.financial_statements.financial_statement_service import (
    ensure_balance_formulas,
)

def _walk_row(**changes: float) -> dict[str, float]:
    """A cash walk month that foots exactly, with every line populated."""
    row = {
        "collections": 7128500.0,
        "payroll": 2474700.0,
        "commission": 199900.0,
        "vendor": 3662500.0,
        "tax": 102200.0,
        "interest": 40000.0,
        "other_operating": 250000.0,
        "capex": 147000.0,
        "financing": 5000.0,
        **changes,
    }
    return {"beginning_cash": 29497900.0, **row, "ending_cash": 29497900.0 + walk_net(row)}


def _amounts(monkeypatch, scenario: str, period: str, row: dict[str, float]) -> dict[str, Decimal]:
    monkeypatch.setattr("app.services.reporting.cash_walk_gl.gl_cash_walk", lambda *a, **k: {period: row})
    rows = cash_flow_attribution_view(
        None, "00000000-0000-0000-0000-000000000001", scenario=scenario, start_period=period, end_period=period
    )
    assert {r.source_table for r in rows} == {"gl_actuals"}
    return {r.waterfall_type: Decimal(str(r.amount)) for r in rows}


def test_every_walk_line_reaches_the_waterfall(monkeypatch) -> None:
    """No cash line may be dropped on the way to the tie-out.

    Interest and other operating were once never mapped, so the tie-out summed
    eight of ten flows while ending cash reflected all ten.
    """
    row = _walk_row()
    amounts = _amounts(monkeypatch, "Actual", "2026-06", row)
    beginning, ending = amounts.pop("beginning_cash"), amounts.pop("ending_cash")
    assert beginning + sum(amounts.values()) == ending
    assert len(amounts) == len(WALK_LINES)
    assert sum(abs(v) for v in amounts.values()) == sum(Decimal(str(row[line])) for line in WALK_LINES)


def test_a_tax_benefit_adds_cash(monkeypatch) -> None:
    """Budget January tax is negative. That cash comes in, and the ending already includes it."""
    amounts = _amounts(monkeypatch, "Budget", "2026-01", _walk_row(tax=-67167.57))
    beginning, ending = amounts.pop("beginning_cash"), amounts.pop("ending_cash")
    assert amounts["tax_cash_out"] == Decimal("67167.57")
    assert abs(beginning + sum(amounts.values()) - ending) < Decimal("0.01")


def test_balance_check_is_zero_when_the_sheet_balances() -> None:
    """Recomputed totals must include every balance the source carries.

    other_liabilities was omitted from total_liabilities, so a sheet that
    balanced reported a balance_check equal to that omitted amount.
    """
    row = {
        "cash": "30000000.00",
        "accounts_receivable": "9000000.00",
        "prepaids_and_other_current": "2000000.00",
        "ppe_net": "4600000.00",
        "other_assets": "1400000.00",
        "accounts_payable": "6000000.00",
        "deferred_revenue": "1200000.00",
        "debt": "5000000.00",
        "other_liabilities": "2500000.00",
        "equity": "32300000.00",
    }
    out = ensure_balance_formulas(row)

    assert Decimal(str(out["total_assets"])) == Decimal("47000000.00")
    assert Decimal(str(out["total_liabilities"])) == Decimal("14700000.00")
    assert Decimal(str(out["balance_check"])) == Decimal("0"), (
        "a balanced sheet must report balance_check of zero"
    )


def test_other_balances_are_visible_line_items() -> None:
    """A balance folded into a total must also be shown on its own line.

    other_liabilities carried $2.5M that appeared in no line item, so the
    statement could not be reconciled by reading it.
    """
    columns = {m.source_column for m in BALANCE_SHEET_LINES}
    assert "other_assets" in columns
    assert "other_liabilities" in columns
