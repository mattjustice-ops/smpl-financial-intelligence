"""The cash walk is read from the GL and adds to ending cash."""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.services.reporting import cash_walk_gl as walk_mod
from app.services.reporting.cash_walk_gl import (
    UNMAPPED,
    walk_gap,
    walk_line,
    walk_lines_by_period,
    walk_net,
)


def _bs(number: str, name: str, group: str, amount: float, **extra) -> dict:
    return {"period": "2026-09", "statement": "Balance Sheet", "account_number": number, "account_name": name,
            "account_group": group, "expense_type": group, "amount": amount, **extra}


def _pl(number: str, name: str, expense: str, amount: float, category: str = "Operating Expense", dept: str = "Sales") -> dict:
    return {"period": "2026-09", "statement": "Income Statement", "statement_category": category,
            "account_number": number, "account_name": name, "account_group": "", "expense_type": expense,
            "department": dept, "amount": amount}


def _month() -> list[dict]:
    """A balanced month: every entry's other side is in the list, and cash is what is left."""
    rows = [
        _pl("4000", "Subscription Revenue", "Revenue", -1000, category="Revenue"),
        _bs("1100", "Accounts Receivable", "AR", 150),
        _bs("2100", "Deferred Revenue", "Deferred Revenue", -250),
        _pl("6530", "Bad Debt Expense", "Bad Debt", 10, dept="G&A"),
        _bs("1110", "Allowance for Doubtful Accounts", "AR", -10),
        _pl("6000", "Salaries", "Salaries and Wages", 300),
        _pl("6150", "Stock Compensation", "Stock-Based Compensation", 40),
        _bs("3311", "APIC - Stock Compensation", "Equity", -40, department="Balance Sheet Activity"),
        _pl("6200", "Sales Commissions", "Commissions", 60),
        _bs("1250", "Deferred Commissions - Current", "Deferred Commissions", 25),
        _bs("2050", "Accrued Expenses", "Accrued Expenses", -15, names_commission=True),
        _pl("6410", "Cloud Infrastructure", "Cloud Hosting", 200),
        _bs("2000", "Accounts Payable", "AP", -30),
        _bs("1200", "Prepaids", "Current Assets", 12),
        _bs("2050", "Accrued Expenses", "Other Liabilities", -7),
        _pl("7200", "Income Tax", "Tax", 50, category="Tax"),
        _bs("2300", "Income Taxes Payable", "Other Liabilities", -20),
        _pl("7100", "Interest Expense", "Interest", 5, category="Interest"),
        _pl("7000", "Depreciation", "D&A", 33, category="D&A"),
        _bs("1500", "Property and Equipment Net", "PP&E", -33, department="Balance Sheet Activity"),
        _bs("1500", "Property and Equipment Net", "PP&E", 80),
        _bs("3100", "Common Stock / Paid-in Capital", "Equity", -500),
        _bs("2699", "Cash Path Clearing", "Other Liabilities", 9),
    ]
    cash = -sum(row["amount"] for row in rows)
    return rows + [_bs("1000", "Cash", "Cash", cash)]


def test_every_line_is_the_other_side_of_the_cash_entry() -> None:
    month = walk_lines_by_period(_month())["2026-09"]
    assert month == {
        "collections": 1100.0,  # 1,000 earned, 150 not yet paid, 250 billed ahead; bad debt is not cash
        "payroll": 300.0,  # stock compensation is not payroll paid
        "commission": 70.0,  # 60 expensed + 25 deferred - 15 still owed
        "vendor": 175.0,  # 200 - 30 owed + 12 prepaid - 7 accrued
        "tax": 30.0,
        "interest": 5.0,
        "other_operating": 9.0,
        "capex": 80.0,  # depreciation cancels
        "financing": 500.0,
    }


def test_the_lines_add_to_the_change_in_cash() -> None:
    rows = _month()
    cash = next(row["amount"] for row in rows if row["account_number"] == "1000")
    month = walk_lines_by_period(rows)["2026-09"]
    assert walk_net(month) == cash
    assert walk_gap({**month, "beginning_cash": 1000.0, "ending_cash": 1000.0 + cash}) == 0


def test_a_tax_benefit_is_cash_in() -> None:
    month = walk_lines_by_period([_pl("7200", "Income Tax", "Tax", -67, category="Tax")])["2026-09"]
    assert month["tax"] == -67.0
    assert walk_net(month) == 67.0


def test_an_account_stays_in_its_balance_sheet_group() -> None:
    assert walk_line(_bs("2699", "Cash Path Clearing", "Other Liabilities", 1)) == "other_operating"
    assert walk_line(_bs("3100", "Common Stock / Paid-in Capital", "Equity", 1)) == "financing"
    apic = ("3311", "APIC - Stock Compensation", "Equity", 1)
    assert walk_line(_bs(*apic, department="Balance Sheet Activity")) == "other_operating"
    assert walk_line(_bs(*apic)) == "financing"
    assert walk_line(_bs("2500", "Term Loan", "Debt", 1)) == "financing"
    assert walk_line(_bs("2060", "Operating Lease Liabilities", "Other Liabilities", 1)) == "vendor"
    assert walk_line(_bs("2070", "Accrued Payroll Taxes", "Other Liabilities", 1)) == "payroll"
    assert walk_line(_bs("2080", "Accrued Interest", "Other Liabilities", 1)) == "interest"
    assert walk_line(_bs("1000", "Cash", "Cash", 1)) is None


def test_an_unmapped_account_is_the_gap_and_not_other_operating() -> None:
    rows = _month() + [_bs("9999", "Mystery", "Something New", 100)]
    next(row for row in rows if row["account_number"] == "1000")["amount"] -= 100
    cash = next(row["amount"] for row in rows if row["account_number"] == "1000")
    month = walk_lines_by_period(rows)["2026-09"]
    assert month[UNMAPPED] == -100.0
    assert month["other_operating"] == 9.0
    assert walk_gap({**month, "beginning_cash": 0.0, "ending_cash": cash}) == -100.0


def test_unmapped_opex_department_is_still_a_vendor_payment() -> None:
    assert walk_line(_pl("6400", "Software Tools", "Software", 1, dept="Legal Ops")) == "vendor"
    assert walk_line(_pl("8000", "Mystery", "Software", 1, category="Something New")) == UNMAPPED


def test_drill_accounts_add_to_the_line(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(walk_mod, "fetch_walk_rows", lambda *_a, **_k: _month())
    accounts = walk_mod.walk_accounts(None, None, "actual", "2026-09")
    month = walk_lines_by_period(_month())["2026-09"]
    for line in walk_mod.WALK_LINES:
        total = sum((account["amount"] for account in accounts.get(line, [])), Decimal("0"))
        sign = -1 if line in walk_mod.OUTFLOW_LINES else 1
        assert float(total) == sign * month[line], line


def test_walk_uses_statement_cash_and_its_months(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(walk_mod, "fetch_walk_rows", lambda *_a, **_k: _month())
    monkeypatch.setattr(
        walk_mod,
        "gl_balance_sheet_and_cash_flow_by_period",
        lambda *_a, **_k: ({}, {"2026-09": {"beginning_cash": 10.0, "ending_cash": 451.0},
                                "2026-10": {"beginning_cash": 451.0, "ending_cash": 460.0}}),
    )
    walk = walk_mod.gl_cash_walk(None, None, "Actual")
    assert list(walk) == ["2026-09"]
    assert (walk["2026-09"]["beginning_cash"], walk["2026-09"]["ending_cash"]) == (10.0, 451.0)


def test_board_payload_reads_the_walk_and_the_company_cash_floor(monkeypatch: pytest.MonkeyPatch) -> None:
    from uuid import uuid4

    from app.services import company_profile
    from app.services.reporting import three_statement_payload as payload

    row = {"beginning_cash": 1.0, "commission": 350897.69, "ending_cash": 2.0}
    monkeypatch.setattr(
        walk_mod, "gl_cash_walk",
        lambda _db, _org, prefix, **_kw: {"2026-09": dict(row)} if prefix == "actual" else {"2026-10": dict(row)},
    )
    build = lambda: payload.build_cash_bridge_data(None, uuid4(), start_period="2026-01", end_period="2026-12")
    monkeypatch.setattr(company_profile, "company_cash_floor", lambda *_a: 10000000.0)
    out = build()
    assert out["Actual"]["2026-09"] == {**row, "cash_floor": 10000000.0}
    assert out["Forecast"]["2026-10"] == {**row, "cash_floor": 10000000.0}
    monkeypatch.setattr(company_profile, "company_cash_floor", lambda *_a: None)
    assert "cash_floor" not in build()["Forecast"]["2026-10"]


def test_an_old_cash_file_is_refused_and_an_old_copy_is_not_exported_or_loaded() -> None:
    from types import SimpleNamespace
    from uuid import uuid4

    from app.services.demo_csv import loader
    from app.services.forecast_export_book import is_export_table
    from app.services.forecast_version_service import stored_forecast_tables

    for name in ("Actual_cash_flow_bridge.csv", "Budget_cash_flow_bridge.csv", "Forecast_cash_flow_bridge.csv", "Actual_cash_collections.csv"):
        result = loader.load_demo_csv_core(None, uuid4(), b"period,collections\n2026-10,5\n", filename=name)
        assert result.rows_upserted == 0
        assert result.header_error["message"] == loader.RETIRED_CASH_FILE_MESSAGE
    version = SimpleNamespace(levers=None, results={"tables": {"forecast_cash_flow_bridge": [{"period": "2026-10"}], "forecast_gl_detail": [{"period": "2026-10"}]}})
    assert list(stored_forecast_tables(version)) == ["forecast_gl_detail"]
    assert not is_export_table("forecast_cash_flow_bridge")
    assert not loader.RETIRED_CASH_TABLES & {*loader.PROMOTABLE_FORECAST_TABLES, *loader.PROMOTABLE_BUDGET_TABLES}
