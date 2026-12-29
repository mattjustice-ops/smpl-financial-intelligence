"""Engine statement rows become the ledger the Board reads."""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.services.reporting.engine_ledger import _existing_balances, ledger_rows
from app.services.reporting.gl_balance_sheet import build_balance_sheet_and_cash_flow


def _open(expense_type: str, amount: float, *, name: str = "") -> dict:
    return {
        "period": "2026-12",
        "statement": "Balance Sheet",
        "expense_type": expense_type,
        "account_group": expense_type,
        "account_name": name or expense_type,
        "department": "",
        "source_system": "Opening Balance",
        "amount": amount,
    }


def test_promoted_journals_match_the_engine_and_use_the_capex_debit():
    prior = {
        "cash": Decimal("1000"), "ar": Decimal("100"), "prepaids": Decimal("50"),
        "dc_current": Decimal("0"), "dc_noncurrent": Decimal("0"), "ppe": Decimal("200"),
        "other_assets": Decimal("0"), "ap": Decimal("80"), "dr": Decimal("60"),
        "debt": Decimal("500"), "other_liabilities": Decimal("40"), "accrued": Decimal("0"),
        "equity": Decimal("670"),
    }
    income = {"2027-01": {
        "revenue": "300", "cost_of_revenue": "80", "sales_and_marketing": "43",
        "research_and_development": "20", "general_and_administrative": "10",
        "depreciation_and_amortization": "5", "interest_expense": "4", "tax_expense": "0",
        "net_income": "138",
    }}
    balance = {"2027-01": {
        "cash": "1137", "accounts_receivable": "110", "prepaids_and_other_current": "48",
        "deferred_commissions_current": "15", "ppe_net": "207", "accounts_payable": "90",
        "deferred_revenue": "70", "debt": "500", "other_liabilities": "40",
        "accrued_commissions": "6", "equity": "811",
    }}
    cash_flow = {"2027-01": {"capital_expenditures": "-12", "stock_based_compensation": "3"}}
    activity = ledger_rows("Budget", ["2027-01"], income, balance, cash_flow, prior)
    capex = [r for r in activity if r["source_record_id"].endswith("-capex") and r["account_number"] == "1500"]
    interest = [r for r in activity if r["source_record_id"].endswith("-interest_paid")]
    assert capex[0]["amount"] == Decimal("12.00")
    assert interest[0]["amount"] == Decimal("-4.00")
    assert any(r["source_record_id"].endswith("-depreciation") and r["department"] == "Balance Sheet Activity" for r in activity)

    opening = [
        _open("Cash", 1000),
        _open("Accounts Receivable", 100),
        _open("Prepaids", 50),
        _open("Fixed Assets", 200),
        _open("Accounts Payable", -80),
        _open("Deferred Revenue", -60),
        _open("Debt", -500),
        _open("Other Liabilities", -40),
        _open("Equity", -670, name="APIC - Common"),
    ]
    bs_rows = opening + [r for r in activity if "balance" in r["statement"].lower()]
    pl_rows = [r for r in activity if "balance" not in r["statement"].lower()]
    built, flow = build_balance_sheet_and_cash_flow(bs_rows, pl_rows)
    jan = built["2027-01"]
    cf = flow["2027-01"]
    assert jan["cash"] == pytest.approx(1137)
    assert jan["property_and_equipment_net"] == pytest.approx(207)
    assert jan["debt"] == pytest.approx(500)
    assert jan["equity"] == pytest.approx(811)
    assert jan["balance_check"] == pytest.approx(0)
    assert cf["capital_expenditures"] == pytest.approx(-12)
    assert cf["depreciation_and_amortization"] == pytest.approx(5)
    assert cf["cash_check"] == pytest.approx(0)


def test_approved_version_copy_reads_its_own_ledger(monkeypatch):
    import uuid

    seen: dict[str, str] = {}

    def fake_bs(_db, _org, version):
        seen["bs"] = version
        return []

    def fake_pl(_db, _org, version):
        seen["pl"] = version
        return []

    monkeypatch.setattr("app.services.reporting.gl_balance_sheet.fetch_gl_bs_rows", fake_bs)
    monkeypatch.setattr("app.services.reporting.gl_income_statement.fetch_gl_pl_rows", fake_pl)
    copy = "Forecast:11111111-1111-1111-1111-111111111111"
    assert _existing_balances(None, uuid.uuid4(), copy) == {}
    assert seen == {"bs": copy, "pl": copy}

    seen.clear()
    budget_copy = "Budget:22222222-2222-2222-2222-222222222222"
    assert _existing_balances(None, uuid.uuid4(), budget_copy) == {}
    assert seen == {"bs": budget_copy, "pl": budget_copy}


def test_missing_deferred_commissions_do_not_reverse_the_close():
    prior = {
        "cash": Decimal("1000"), "ar": Decimal("100"), "prepaids": Decimal("50"),
        "dc_current": Decimal("1594525.75"), "dc_noncurrent": Decimal("3508799.33"), "ppe": Decimal("200"),
        "other_assets": Decimal("0"), "ap": Decimal("80"), "dr": Decimal("60"),
        "debt": Decimal("500"), "other_liabilities": Decimal("40"), "accrued": Decimal("0"),
        "equity": Decimal("670"),
    }
    income = {"2026-10": {
        "revenue": "300", "cost_of_revenue": "80", "sales_and_marketing": "43",
        "research_and_development": "20", "general_and_administrative": "10",
        "depreciation_and_amortization": "5", "interest_expense": "4", "tax_expense": "0",
        "net_income": "138",
    }}
    balance = {"2026-10": {
        "cash": "1137", "accounts_receivable": "110", "prepaids_and_other_current": "48",
        "ppe_net": "207", "accounts_payable": "90",
        "deferred_revenue": "70", "debt": "500", "other_liabilities": "40",
        "equity": "811",
    }}
    cash_flow = {"2026-10": {"capital_expenditures": "-12", "stock_based_compensation": "3"}}
    activity = ledger_rows("Forecast:copy", ["2026-10"], income, balance, cash_flow, prior)
    assert not [row for row in activity if row["account_number"] in ("1250", "1550")]


def test_live_forecast_balances_still_use_the_scenario_name(monkeypatch):
    import uuid

    called: dict[str, str] = {}

    def fake_scenario(_db, _org, scenario):
        called["scenario"] = scenario
        return {"2026-09": {"cash": 1.0}}, {}

    monkeypatch.setattr(
        "app.services.reporting.engine_ledger.gl_balance_sheet_and_cash_flow_by_period",
        fake_scenario,
    )
    assert _existing_balances(None, uuid.uuid4(), "Forecast") == {"2026-09": {"cash": 1.0}}
    assert called["scenario"] == "forecast"
