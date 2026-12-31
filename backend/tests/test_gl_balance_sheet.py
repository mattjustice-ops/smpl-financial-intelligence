"""Balance sheet and cash flow from GL activity (financial_dashboard_cf_re_logic.md worked example)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.services.reporting.gl_balance_sheet import (
    _clip,
    build_balance_sheet_and_cash_flow,
    chain_rows,
    classify_bs_line,
    last_actual_month,
    opening_retained_earnings,
    prior_month,
    roll_after_close,
)

BSA = "Balance Sheet Activity"


def bs(period, expense_type, amount, *, name="", department="", source="Journal Entry"):
    return {
        "period": period,
        "statement": "Balance Sheet",
        "expense_type": expense_type,
        "account_group": expense_type,
        "account_name": name or expense_type,
        "department": department,
        "source_system": source,
        "amount": amount,
    }


def pl(period, category, amount, *, group="", department=""):
    return {
        "period": period,
        "statement": "Income Statement",
        "statement_category": category,
        "account_group": group,
        "account_name": category,
        "department": department,
        "amount": amount,
    }


def worked_example():
    opening = [
        bs("2022-10", "Cash", 500, source="Opening Balance"),
        bs("2022-10", "Prepaids", 100, source="Opening Balance"),
        bs("2022-10", "Accounts Payable", -50, source="Opening Balance"),
        bs("2022-10", "Equity", -1000, name="APIC - Common", source="Opening Balance"),
        bs("2022-10", "Equity", 450, name="Retained Earnings", source="Opening Balance"),
    ]
    activity = [
        bs("2022-11", "Cash", 200 - 150),
        bs("2022-11", "Prepaids", -10, department=BSA),
        bs("2022-11", "Equity", -20, name="APIC - Stock Comp", department=BSA),
        bs("2022-12", "Cash", 300 - 180),
        bs("2022-12", "Accounts Payable", -40),
        bs("2022-12", "Prepaids", -10, department=BSA),
        bs("2022-12", "Equity", -20, name="APIC - Stock Comp", department=BSA),
    ]
    income = [
        pl("2022-11", "Revenue", -200),
        pl("2022-11", "Operating Expense", 150, group="G&A"),
        pl("2022-11", "Operating Expense", 20, group="G&A"),
        pl("2022-11", "D&A", 10),
        pl("2022-12", "Revenue", -300),
        pl("2022-12", "Operating Expense", 180 + 40, group="G&A"),
        pl("2022-12", "Operating Expense", 20, group="G&A"),
        pl("2022-12", "D&A", 10),
    ]
    return opening + activity, income


def test_worked_example_balance_sheet_rolls_from_opening_balances():
    balance, _ = build_balance_sheet_and_cash_flow(*worked_example())
    nov, dec = balance["2022-11"], balance["2022-12"]
    assert nov["cash"] == 550 and nov["prepaids_and_other_current_assets"] == 90
    assert nov["retained_earnings"] == -450 and nov["current_period_net_income"] == 20
    assert nov["apic_stock_compensation"] == 20 and nov["paid_in_capital"] == 1000
    assert nov["total_assets"] == 640 and nov["balance_check"] == 0
    assert dec["cash"] == 670 and dec["accounts_payable"] == 90
    assert dec["retained_earnings"] == -430 and dec["current_period_net_income"] == 50
    assert dec["total_liabilities_and_equity"] == 750 and dec["balance_check"] == 0


def test_worked_example_cash_flow_passes_the_four_checks():
    _, cash_flow = build_balance_sheet_and_cash_flow(*worked_example())
    nov, dec = cash_flow["2022-11"], cash_flow["2022-12"]
    assert nov["net_income"] == 20
    assert nov["depreciation_and_amortization"] == 10
    assert nov["stock_based_compensation"] == 20
    assert nov["other_non_cash"] == 0
    assert nov["change_in_prepaids"] == 0
    assert nov["net_cash_from_operating_activities"] == 50
    assert (nov["beginning_cash"], nov["ending_cash"], nov["cash_check"]) == (500, 550, 0)
    assert dec["change_in_accounts_payable"] == 40
    assert dec["net_cash_from_operating_activities"] == 120
    assert (dec["ending_cash"], dec["cash_check"]) == (670, 0)
    for month in (nov, dec):
        assert month["net_cash_from_operating_activities"] == pytest.approx(
            month["net_income"] + month["non_cash_total"] + month["working_capital_total"]
        )
        assert month["net_change_in_cash"] == pytest.approx(
            month["net_cash_from_operating_activities"]
            + month["net_cash_from_investing_activities"]
            + month["net_cash_from_financing_activities"]
        )


def test_retained_earnings_ignores_gl_activity_on_the_retained_earnings_account():
    rows, income = worked_example()
    rows.append(bs("2022-12", "Equity", -999, name="Retained Earnings"))
    balance, _ = build_balance_sheet_and_cash_flow(rows, income)
    assert balance["2022-12"]["retained_earnings"] == -430


def test_equity_raise_is_financing_not_operating():
    rows, income = worked_example()
    rows += [bs("2022-12", "Equity", -400, name="APIC - Common"), bs("2022-12", "Cash", 400)]
    balance, cash_flow = build_balance_sheet_and_cash_flow(rows, income)
    assert cash_flow["2022-12"]["equity_issuance"] == 400
    assert cash_flow["2022-12"]["net_cash_from_financing_activities"] == 400
    assert cash_flow["2022-12"]["cash_check"] == 0
    assert balance["2022-12"]["paid_in_capital"] == 1400


def test_debt_draw_is_financing_not_operating():
    rows, income = worked_example()
    rows += [bs("2022-12", "Debt", -1000), bs("2022-12", "Cash", 1000)]
    balance, cash_flow = build_balance_sheet_and_cash_flow(rows, income)
    assert balance["2022-12"]["debt"] == 1000
    assert cash_flow["2022-12"]["debt_issuance_repayment"] == 1000
    assert cash_flow["2022-12"]["equity_issuance"] == 0
    assert cash_flow["2022-12"]["net_cash_from_financing_activities"] == 1000
    assert cash_flow["2022-12"]["cash_check"] == 0


def test_budget_continues_from_actual_balances():
    actual_bs, actual_pl = worked_example()
    budget_bs = [bs("2022-12", "Cash", 70)]
    budget_pl = [pl("2022-12", "Revenue", -70), pl("2022-11", "Revenue", -999)]
    rows, income, start = chain_rows("Budget", actual_bs, actual_pl, budget_bs, budget_pl)
    assert start == "2022-12"
    balance, cash_flow = build_balance_sheet_and_cash_flow(rows, income)
    assert balance["2022-12"]["cash"] == 620
    assert balance["2022-12"]["retained_earnings"] == -430
    assert cash_flow["2022-12"]["cash_check"] == 0


def _forecast_after_actual_close():
    actual_bs, actual_pl = worked_example()
    forecast_bs = [bs("2022-12", "Cash", 10), bs("2023-01", "Cash", 25)]
    forecast_pl = [pl("2022-12", "Revenue", -10), pl("2023-01", "Revenue", -25)]
    rows, income, start = chain_rows("Forecast", actual_bs, actual_pl, forecast_bs, forecast_pl)
    planned = _clip(build_balance_sheet_and_cash_flow(rows, income), start)
    return planned, actual_bs, actual_pl, forecast_bs, forecast_pl


def test_forecast_month_after_the_close_opens_on_the_actual_ledger():
    planned, *books = _forecast_after_actual_close()
    assert planned[0]["2023-01"]["cash"] == 585
    balance, cash_flow = roll_after_close(planned, *books)
    assert balance["2023-01"]["cash"] == 695
    assert cash_flow["2023-01"]["beginning_cash"] == 670
    assert cash_flow["2023-01"]["net_change_in_cash"] == planned[1]["2023-01"]["net_change_in_cash"] == 25
    assert cash_flow["2023-01"]["cash_check"] == 0


def test_forecast_month_the_actuals_reached_stays_as_planned():
    planned, *books = _forecast_after_actual_close()
    balance, cash_flow = roll_after_close(planned, *books)
    assert balance["2022-12"] == planned[0]["2022-12"]
    assert balance["2022-12"]["cash"] == 560
    assert cash_flow["2022-12"] == planned[1]["2022-12"]


def test_each_forecast_month_opens_on_the_prior_actual():
    """A forecast month inside the closed year opens on that prior actual, not on the forecast before it."""
    actual_bs, actual_pl = worked_example()
    forecast_bs = [
        bs("2022-11", "Cash", 4),
        bs("2022-12", "Cash", 10),
        bs("2023-01", "Cash", 25),
    ]
    forecast_pl = [
        pl("2022-11", "Revenue", -4),
        pl("2022-12", "Revenue", -10),
        pl("2023-01", "Revenue", -25),
    ]
    rows, income, start = chain_rows("Forecast", actual_bs, actual_pl, forecast_bs, forecast_pl)
    planned = _clip(build_balance_sheet_and_cash_flow(rows, income), start)
    balance, cash_flow = roll_after_close(planned, actual_bs, actual_pl, forecast_bs, forecast_pl)

    assert cash_flow["2022-11"]["beginning_cash"] == 500
    assert cash_flow["2022-11"]["net_change_in_cash"] == 4
    assert balance["2022-11"]["cash"] == 504
    # December uses November's actual cash (550), not the forecast November ending (504).
    assert cash_flow["2022-12"]["beginning_cash"] == 550
    assert cash_flow["2022-12"]["net_change_in_cash"] == 10
    assert balance["2022-12"]["cash"] == 560
    assert cash_flow["2022-12"]["cash_check"] == 0
    # January uses December's actual cash (670).
    assert prior_month("2023-01") == "2022-12"
    assert cash_flow["2023-01"]["beginning_cash"] == 670
    assert cash_flow["2023-01"]["net_change_in_cash"] == 25
    assert balance["2023-01"]["cash"] == 695
    assert cash_flow["2023-01"]["cash_check"] == 0


def test_an_earlier_close_does_not_open_the_forecast_on_a_month_not_closed_yet():
    """Closing October while November and December actuals are already loaded: the forecast chains from October."""
    actual_bs, actual_pl = worked_example()
    forecast_bs = [bs("2022-11", "Cash", 4), bs("2022-12", "Cash", 10), bs("2023-01", "Cash", 25)]
    forecast_pl = [pl("2022-11", "Revenue", -4), pl("2022-12", "Revenue", -10), pl("2023-01", "Revenue", -25)]
    rows, income, start = chain_rows("Forecast", actual_bs, actual_pl, forecast_bs, forecast_pl)
    planned = _clip(build_balance_sheet_and_cash_flow(rows, income), start)
    balance, cash_flow = roll_after_close(planned, actual_bs, actual_pl, forecast_bs, forecast_pl, "2022-10")

    assert cash_flow["2022-11"]["beginning_cash"] == 500
    assert cash_flow["2022-12"]["beginning_cash"] == balance["2022-11"]["cash"] == 504
    assert cash_flow["2023-01"]["beginning_cash"] == balance["2022-12"]["cash"] == 514
    assert balance["2023-01"]["cash"] == 539
    last = roll_after_close(planned, actual_bs, actual_pl, forecast_bs, forecast_pl)
    assert roll_after_close(planned, actual_bs, actual_pl, forecast_bs, forecast_pl, "2022-12") == last


def test_january_opens_on_rolled_december_when_december_is_still_forecast():
    actual_bs, actual_pl = worked_example()
    actual_bs = [row for row in actual_bs if str(row["period"])[:7] < "2022-12"]
    actual_pl = [row for row in actual_pl if str(row["period"])[:7] < "2022-12"]
    forecast_bs = [bs("2022-12", "Cash", 10), bs("2023-01", "Cash", 25)]
    forecast_pl = [pl("2022-12", "Revenue", -10), pl("2023-01", "Revenue", -25)]
    rows, income, start = chain_rows("Forecast", actual_bs, actual_pl, forecast_bs, forecast_pl)
    planned = _clip(build_balance_sheet_and_cash_flow(rows, income), start)
    balance, cash_flow = roll_after_close(planned, actual_bs, actual_pl, forecast_bs, forecast_pl)

    assert cash_flow["2022-12"]["beginning_cash"] == 550
    assert cash_flow["2022-12"]["net_change_in_cash"] == 10
    assert balance["2022-12"]["cash"] == 560
    assert cash_flow["2023-01"]["beginning_cash"] == 560
    assert cash_flow["2023-01"]["net_change_in_cash"] == planned[1]["2023-01"]["net_change_in_cash"] == 25
    assert balance["2023-01"]["cash"] == 585
    assert cash_flow["2023-01"]["cash_check"] == 0


def test_january_opens_on_december_actual_when_the_forecast_starts_in_january():
    actual_bs, actual_pl = worked_example()
    forecast_bs = [bs("2023-01", "Cash", 25)]
    forecast_pl = [pl("2023-01", "Revenue", -25)]
    rows, income, start = chain_rows("Forecast", actual_bs, actual_pl, forecast_bs, forecast_pl)
    planned = _clip(build_balance_sheet_and_cash_flow(rows, income), start)
    balance, cash_flow = roll_after_close(planned, actual_bs, actual_pl, forecast_bs, forecast_pl)

    assert prior_month("2023-01") == "2022-12"
    assert cash_flow["2023-01"]["beginning_cash"] == 670
    assert cash_flow["2023-01"]["net_change_in_cash"] == 25
    assert balance["2023-01"]["cash"] == 695
    assert cash_flow["2023-01"]["cash_check"] == 0


def test_forecast_without_months_after_the_close_is_unchanged():
    actual_bs, actual_pl = worked_example()
    forecast_bs = [bs("2022-12", "Cash", 10)]
    forecast_pl = [pl("2022-12", "Revenue", -10)]
    rows, income, start = chain_rows("Forecast", actual_bs, actual_pl, forecast_bs, forecast_pl)
    planned = _clip(build_balance_sheet_and_cash_flow(rows, income), start)
    assert roll_after_close(planned, actual_bs, actual_pl, forecast_bs, forecast_pl) == planned


def test_last_actual_month_ignores_opening_balances():
    assert last_actual_month([bs("2022-10", "Cash", 500, source="Opening Balance")], []) is None
    assert last_actual_month(*worked_example()) == "2022-12"


def test_financial_statements_balance_sheet_and_cash_flow_come_from_gl(monkeypatch: pytest.MonkeyPatch):
    from datetime import date
    from decimal import Decimal

    from app.services.financial_statements import financial_statement_service as fs

    built = build_balance_sheet_and_cash_flow(*worked_example())
    monkeypatch.setattr(fs, "gl_balance_sheet_and_cash_flow_by_period", lambda _db, _org, _scenario: built)
    kwargs = dict(scenario="Actual", start_period=date(2022, 11, 1), end_period=date(2022, 12, 1))

    balance = fs.statement(None, None, statement_type="balance_sheet", **kwargs)
    by_line = {(r.period, r.line_item): r for r in balance.rows}
    dec = date(2022, 12, 1)
    assert by_line[(dec, "Cash")].amount == Decimal("670.00")
    assert by_line[(dec, "Retained Earnings")].amount == Decimal("-430.00")
    assert by_line[(dec, "Total Equity")].amount == Decimal("660.00")
    assert by_line[(dec, "Balance Check")].amount == Decimal("0.00")
    assert {r.source_table for r in balance.rows} == {"gl_actuals"}

    cash = fs.statement(None, None, statement_type="cash_flow", **kwargs)
    cf = {(r.period, r.line_item): r.amount for r in cash.rows}
    assert cf[(dec, "Beginning Cash Balance")] == Decimal("550.00")
    assert cf[(dec, "Stock-Based Compensation")] == Decimal("20.00")
    assert cf[(dec, "Ending Cash Balance")] == Decimal("670.00")

    rows = fs.gl_balance_rows(None, None, "Actual", date(2022, 12, 1), date(2022, 12, 1))
    assert rows[0]["prepaids_and_other_current"] == rows[0]["prepaids_and_other_current_assets"] == Decimal("80.00")


def deferred_commission_rows():
    """Dec 2022: pay 60 of commissions (capitalized), amortize 1, reclass 1 to current."""

    def dc(period, expense_type, amount, source="Commissions"):
        return {**bs(period, expense_type, amount, source=source), "account_group": "Deferred Commissions"}

    rows, income = worked_example()
    rows += [
        dc("2022-10", "Deferred Commissions", 12, source="Opening Balance"),
        dc("2022-10", "Deferred Commissions Noncurrent", 48, source="Opening Balance"),
        bs("2022-10", "Equity", -60, name="APIC - Common", source="Opening Balance"),
        bs("2022-12", "Cash", -60),
        dc("2022-12", "Deferred Commissions Noncurrent", 60),
        dc("2022-12", "Deferred Commissions", -1),
        dc("2022-12", "Deferred Commissions", 1),
        dc("2022-12", "Deferred Commissions Noncurrent", -1),
    ]
    income.append(pl("2022-12", "Operating Expense", 1, group="G&A"))
    return rows, income


def test_deferred_commissions_are_assets_and_operating_working_capital():
    balance, cash_flow = build_balance_sheet_and_cash_flow(*deferred_commission_rows())
    nov, dec = balance["2022-11"], balance["2022-12"]
    assert (nov["deferred_commissions_current"], nov["deferred_commissions_noncurrent"]) == (12, 48)
    assert (dec["deferred_commissions_current"], dec["deferred_commissions_noncurrent"]) == (12, 107)
    assert dec["total_assets"] == 670 - 60 + 80 + 12 + 107
    assert dec["balance_check"] == 0 and "unmapped" not in dec
    cf = cash_flow["2022-12"]
    assert cf["change_in_deferred_commissions"] == -59
    assert cf["unclassified"] == 0
    assert cf["net_cash_from_operating_activities"] == 120 - 1 - 59
    assert cf["net_cash_from_investing_activities"] == 0
    assert cf["cash_check"] == 0


def test_statement_validations_include_deferred_commissions(monkeypatch: pytest.MonkeyPatch):
    from datetime import date

    from app.services.financial_statements import financial_statement_service as fs
    from app.services.financial_statements.financial_statement_validation_service import validate_financial_statements

    built = build_balance_sheet_and_cash_flow(*deferred_commission_rows())
    monkeypatch.setattr(fs, "gl_balance_sheet_and_cash_flow_by_period", lambda _db, _org, _scenario: built)
    monkeypatch.setattr(fs, "gl_income_statement_by_period", lambda _db, _org, _scenario: {})
    kwargs = dict(scenario="Actual", start_period=date(2022, 12, 1), end_period=date(2022, 12, 1))
    balance = fs.statement(None, None, statement_type="balance_sheet", **kwargs)
    cash = fs.statement(None, None, statement_type="cash_flow", **kwargs)
    income = fs.statement(None, None, statement_type="income_statement", **kwargs)
    lines = {r.line_item: r.amount for r in balance.rows} | {r.line_item: r.amount for r in cash.rows}
    assert lines["Deferred Commissions - Noncurrent"] == 107
    assert lines["Change in Deferred Commissions"] == -59
    results = {r.validation_name: r.status for r in validate_financial_statements(income, balance, cash)}
    assert results["balance_sheet_total_assets"] == "pass"
    assert results["cash_flow_operating_cash_flow"] == "pass"


def _forecast_schedules(monkeypatch: pytest.MonkeyPatch, rows, income):
    from datetime import date

    from app.services.driver_forecast import balance_sheet_forecast_engine as bse
    from app.services.driver_forecast import operating_cash_bridge as ocb
    from app.services.financial_statements import financial_statement_service as fs

    built = build_balance_sheet_and_cash_flow(rows, income)
    monkeypatch.setattr(fs, "gl_balance_sheet_and_cash_flow_by_period", lambda _db, _org, _scenario: built)
    monkeypatch.setattr(fs, "gl_income_statement_by_period", lambda _db, _org, _scenario: {})
    monkeypatch.setattr(ocb, "gl_income_rows", lambda *_args: [])
    for module in (bse, ocb):
        monkeypatch.setattr(module, "period_type", lambda _p: "actual")
    window = dict(start_period=date(2022, 11, 1), end_period=date(2022, 12, 1))
    bridge = {r["period"]: r for r in ocb.build_operating_cash_bridge(None, None, **window)}
    balance = {r["period"]: r for r in bse.build_balance_sheet_forecast(None, None, **window)}
    return bridge, balance, date(2022, 12, 1)


def test_forecast_schedules_carry_deferred_commissions_and_foot(monkeypatch: pytest.MonkeyPatch):
    from app.services.driver_forecast.operating_cash_bridge import BRIDGE_LINES

    bridge, balance, dec = _forecast_schedules(monkeypatch, *deferred_commission_rows())
    row = bridge[dec]
    assert all(row[line] is not None for line in BRIDGE_LINES)
    assert row["change_in_deferred_commissions"] == -59
    assert row["net_cash_from_operating_activities"] == 60
    assert row["bridge_check"] == 0
    bs_row = balance[dec]
    assert (bs_row["deferred_commissions_current"], bs_row["deferred_commissions_noncurrent"]) == (12, 107)
    assert bs_row["assets_footing_check"] == 0
    assert bs_row["liabilities_footing_check"] == 0
    assert bs_row["balance_check"] == 0


def test_forecast_bridge_shows_unclassified_cash_instead_of_hiding_it(monkeypatch: pytest.MonkeyPatch):
    rows, income = worked_example()
    rows += [bs("2022-12", "Mystery Asset", 25), bs("2022-12", "Cash", -25)]
    bridge, balance, dec = _forecast_schedules(monkeypatch, rows, income)
    assert bridge[dec]["unclassified"] == -25
    assert bridge[dec]["bridge_check"] == 0
    assert balance[dec]["balance_check"] != 0
def test_opening_month_has_no_cash_flow_and_its_cash_is_checked_next_month(monkeypatch: pytest.MonkeyPatch):
    from datetime import date

    from app.services.financial_statements import financial_statement_service as fs
    from app.services.financial_statements.financial_statement_validation_service import validate_financial_statements

    built = build_balance_sheet_and_cash_flow(*deferred_commission_rows())
    monkeypatch.setattr(fs, "gl_balance_sheet_and_cash_flow_by_period", lambda _db, _org, _scenario: built)
    monkeypatch.setattr(fs, "gl_income_statement_by_period", lambda _db, _org, _scenario: {})
    kwargs = dict(scenario="Actual", start_period=date(2022, 10, 1), end_period=date(2022, 12, 1))
    balance = fs.statement(None, None, statement_type="balance_sheet", **kwargs)
    cash = fs.statement(None, None, statement_type="cash_flow", **kwargs)
    income = fs.statement(None, None, statement_type="income_statement", **kwargs)
    oct_, nov, dec = date(2022, 10, 1), date(2022, 11, 1), date(2022, 12, 1)
    assert oct_ not in {r.period for r in cash.rows}

    results = validate_financial_statements(income, balance, cash)
    assert not [(r.validation_name, r.period) for r in results if r.status == "fail"]
    assert not [r for r in results if r.period == oct_ and r.validation_name.startswith("cash_flow")]
    beginning = {r.period: r for r in results if r.validation_name == "cash_flow_beginning_cash_equals_prior_balance_sheet_cash"}
    assert set(beginning) == {nov, dec} and beginning[nov].status == "pass"

    # A month after the opening without a cash flow still fails.
    missing = cash.model_copy(update={"rows": [r for r in cash.rows if r.period != nov]})
    failed = {(r.validation_name, r.period) for r in validate_financial_statements(income, balance, missing) if r.status == "fail"}
    assert ("cash_flow_ending_cash_equals_balance_sheet_cash", nov) in failed

    # Beginning cash that does not pick up the prior month's balance sheet cash fails.
    off = cash.model_copy(update={"rows": [
        r.model_copy(update={"amount": r.amount + 5}) if (r.period, r.line_item) == (dec, "Beginning Cash Balance") else r
        for r in cash.rows
    ]})
    failed = {(r.validation_name, r.period) for r in validate_financial_statements(income, balance, off) if r.status == "fail"}
    assert ("cash_flow_beginning_cash_equals_prior_balance_sheet_cash", dec) in failed


def test_unclassified_gl_balance_sheet_account_fails_validation(monkeypatch: pytest.MonkeyPatch):
    from datetime import date

    from app.services.financial_statements import financial_statement_service as fs

    rows, income = worked_example()
    rows += [bs("2022-12", "Mystery Asset", 25), bs("2022-12", "Cash", -25)]
    built = build_balance_sheet_and_cash_flow(rows, income)
    monkeypatch.setattr(fs, "gl_balance_sheet_and_cash_flow_by_period", lambda _db, _org, _scenario: built)
    monkeypatch.setattr(fs, "gl_opening_retained_earnings", lambda _db, _org: opening_retained_earnings(rows))
    monkeypatch.setattr(fs, "fetch_rows", lambda *_args: [])
    results = fs.source_reconciliation_validations(
        None, None, scenario="Actual", start_period=date(2022, 11, 1), end_period=date(2022, 12, 1)
    )
    failed = {(r.validation_name, r.period) for r in results if r.status == "fail"}
    assert ("gl_balance_sheet_accounts_classified", date(2022, 12, 1)) in failed
    assert ("gl_cash_flow_activity_classified", date(2022, 12, 1)) in failed
    assert not {name for name, period in failed if period == date(2022, 11, 1)}
    assert "opening_retained_earnings_not_in_gl" not in {r.validation_name for r in results}


def test_unknown_balance_sheet_account_is_reported_not_assigned():
    assert classify_bs_line({"statement": "Balance Sheet", "expense_type": "Mystery", "account_group": ""}) == "unmapped"
    assert classify_bs_line({"statement": "Income Statement", "expense_type": "Cash"}) is None


def test_accrued_expenses_are_a_liability():
    assert classify_bs_line(
        {
            "statement": "Balance Sheet",
            "account_name": "Accrued Expenses",
            "expense_type": "Accrued Expenses",
            "account_group": "Accrued Expenses",
        }
    ) == "other_liabilities"


def test_ar_rollforward_subtracts_write_offs(monkeypatch: pytest.MonkeyPatch):
    from datetime import date

    from app.services.financial_statements import financial_statement_service as fs

    def fetch_rows(_session, table, _org, _start, _end):
        if "accounts_receivable" not in table:
            return []
        return [
            {
                "period": date(2026, 1, 1),
                "beginning_accounts_receivable": "100.00",
                "new_billings": "40.00",
                "cash_collections": "30.00",
                "write_offs": "15.00",
                "ending_accounts_receivable": "95.00",
            }
        ]

    monkeypatch.setattr(fs, "fetch_rows", fetch_rows)
    monkeypatch.setattr(fs, "gl_balance_rows", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(fs, "gl_cash_flow_rows", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(fs, "gl_opening_retained_earnings", lambda *_args, **_kwargs: (None, None))
    results = fs.source_reconciliation_validations(
        None,
        None,
        scenario="Actual",
        start_period=date(2026, 1, 1),
        end_period=date(2026, 1, 1),
        as_of_period=date(2026, 6, 1),
    )
    ar = [row for row in results if row.validation_name == "ar_rollforward_ties"]
    assert len(ar) == 1
    assert ar[0].status == "pass"
    assert ar[0].expected_value == Decimal("95.00")


def test_opening_equity_without_retained_earnings_is_flagged_not_split(monkeypatch: pytest.MonkeyPatch):
    from datetime import date

    from app.services.financial_statements import financial_statement_service as fs

    rows, income = worked_example()
    assert opening_retained_earnings(rows) == ("2022-10", True)
    assert opening_retained_earnings([r for r in rows if r["source_system"] != "Opening Balance"]) == (None, None)

    one_total = [r for r in rows if r["account_name"] != "Retained Earnings"]
    one_total = [
        {**r, "amount": -550} if (r["source_system"], r["account_name"]) == ("Opening Balance", "APIC - Common") else r
        for r in one_total
    ]
    assert opening_retained_earnings(one_total) == ("2022-10", False)
    balance, _ = build_balance_sheet_and_cash_flow(one_total, income)
    assert balance["2022-11"]["retained_earnings"] == 0
    assert balance["2022-11"]["paid_in_capital"] == 550
    assert balance["2022-11"]["balance_check"] == pytest.approx(0)

    built = build_balance_sheet_and_cash_flow(one_total, income)
    monkeypatch.setattr(fs, "gl_balance_sheet_and_cash_flow_by_period", lambda _db, _org, _scenario: built)
    monkeypatch.setattr(fs, "gl_opening_retained_earnings", lambda _db, _org: opening_retained_earnings(one_total))
    monkeypatch.setattr(fs, "fetch_rows", lambda *_args: [])
    results = fs.source_reconciliation_validations(
        None, None, scenario="Budget", start_period=date(2022, 11, 1), end_period=date(2022, 12, 1)
    )
    flagged = [r for r in results if r.validation_name == "opening_retained_earnings_not_in_gl"]
    assert [(r.scenario, r.period, r.status, r.variance) for r in flagged] == [("Budget", date(2022, 10, 1), "pass", None)]


def test_capex_debit_is_the_investing_outflow_and_accumulated_depreciation_nets():
    rows = [
        bs("2022-10", "Cash", 1000, source="Opening Balance"),
        bs("2022-10", "Fixed Assets", 500, source="Opening Balance"),
        bs("2022-10", "Accumulated Depreciation", -100, source="Opening Balance"),
        bs("2022-10", "Equity", -1400, name="APIC - Common", source="Opening Balance"),
        bs("2022-11", "Fixed Assets", 80),
        bs("2022-11", "Cash", -80),
        bs("2022-11", "Accumulated Depreciation", -10),
        bs("2022-11", "Debt", -25),
        bs("2022-11", "Cash", 25),
        bs("2022-11", "Cash", -15),
    ]
    income = [pl("2022-11", "D&A", 10), pl("2022-11", "Interest", 15)]
    assert classify_bs_line(rows[2]) == "accumulated_depreciation"
    balance, cash_flow = build_balance_sheet_and_cash_flow(rows, income)
    assert balance["2022-11"]["property_and_equipment_net"] == pytest.approx(470)
    assert balance["2022-11"]["debt"] == pytest.approx(25)
    assert balance["2022-11"]["cash"] == pytest.approx(930)
    nov = cash_flow["2022-11"]
    assert nov["capital_expenditures"] == pytest.approx(-80)
    assert nov["depreciation_and_amortization"] == pytest.approx(10)
    assert nov["debt_issuance_repayment"] == pytest.approx(25)
    assert nov["cash_check"] == pytest.approx(0)
