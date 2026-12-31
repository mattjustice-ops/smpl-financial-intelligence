"""Balance sheet and cash flow built from GL detail (gl_actuals).

Method: docs/soc2/controls/financial_dashboard_cf_re_logic.md.

  * Balance sheet rows in the GL are activity. Rows with source_system "Opening Balance"
    are the opening trial balance at the cutoff month. A balance is opening + all
    activity through the month.
  * Retained earnings is never read from GL activity: it is the opening retained
    earnings plus GL net income from the month after the cutoff through the prior
    month. The current month's net income is its own line.
  * Cash flow (indirect): net income, plus non-cash items, plus working capital changes,
    then investing and financing. Non-cash items are the balance sheet activity tagged
    department "Balance Sheet Activity" (depreciation against PP&E, stock comp credited
    to APIC, ...), shown as D&A (from the P&L), stock comp and other. Tagged activity is
    excluded from working capital, investing and financing.
  * Checks: CFO = NI + non-cash + working capital; net = CFO + investing + financing;
    ending = beginning + net; ending = balance sheet cash.
  * Forecast balances continue from Actual. Budget does too, except a later budget
    year that does not continue a prior December on the budget ledger: that year
    continues from the Forecast ledger through the December before it.

Sign rule: GL amounts are debit-positive. Liabilities and equity are shown positive.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from typing import Any, Iterable

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.services.dashboard.query_utils import table_exists
from app.services.reporting.gl_one_book import ONE_BOOK_SQL
from app.services.reporting.gl_income_statement import (
    GL_VERSION_BY_SCENARIO,
    build_income_statement_rows,
    fetch_gl_pl_rows,
)

OPENING_SOURCE = "opening balance"
NON_CASH_DEPARTMENT = "balance sheet activity"

BS_LINE_BY_TYPE: dict[str, str] = {
    "cash": "cash",
    "accounts receivable": "accounts_receivable",
    "ar": "accounts_receivable",
    "prepaids": "prepaids_and_other_current_assets",
    "current assets": "prepaids_and_other_current_assets",
    "deferred commissions": "deferred_commissions_current",
    "deferred commissions noncurrent": "deferred_commissions_noncurrent",
    "fixed assets": "property_and_equipment_net",
    "pp&e": "property_and_equipment_net",
    "property and equipment": "property_and_equipment_net",
    "construction in progress": "property_and_equipment_net",
    "cip": "property_and_equipment_net",
    "accumulated depreciation": "accumulated_depreciation",
    "other assets": "other_assets",
    "accounts payable": "accounts_payable",
    "ap": "accounts_payable",
    "accrued expenses": "other_liabilities",
    "accrued": "other_liabilities",
    "deferred revenue": "deferred_revenue",
    "debt": "debt",
    "other liabilities": "other_liabilities",
    "equity": "equity",
}

ASSET_LINES = (
    "cash",
    "accounts_receivable",
    "prepaids_and_other_current_assets",
    "deferred_commissions_current",
    "property_and_equipment_net",
    "deferred_commissions_noncurrent",
    "other_assets",
)
LIABILITY_LINES = ("accounts_payable", "deferred_revenue", "debt", "other_liabilities")
EQUITY_LINES = ("paid_in_capital", "apic_stock_compensation", "retained_earnings_account")

# Capitalized contract costs (ASC 340-40) are operating: payouts are operating cash out and
# amortization is in the P&L, so both portions move through working capital, not investing.
WORKING_CAPITAL = {
    "accounts_receivable": "change_in_accounts_receivable",
    "prepaids_and_other_current_assets": "change_in_prepaids",
    "deferred_commissions_current": "change_in_deferred_commissions",
    "deferred_commissions_noncurrent": "change_in_deferred_commissions",
    "accounts_payable": "change_in_accounts_payable",
    "deferred_revenue": "change_in_deferred_revenue",
    "other_liabilities": "change_in_other_liabilities",
}
INVESTING = {"property_and_equipment_net": "capital_expenditures", "other_assets": "change_in_other_assets"}
FINANCING = {"debt": "debt_issuance_repayment", "paid_in_capital": "equity_issuance"}
NON_CASH_LABEL = {"apic_stock_compensation": "stock_based_compensation"}


def _norm(value: Any) -> str:
    return str(value or "").strip().lower()


def classify_bs_line(row: dict[str, Any]) -> str | None:
    """Balance sheet line for one GL row; ``None`` for P&L rows, ``unmapped`` if unknown."""
    if "balance" not in _norm(row.get("statement")):
        return None
    mapped = _norm(row.get("mapped_line"))
    if mapped == "exclude":
        return None
    mapped_line = {
        "cash": "cash",
        "ar": "accounts_receivable",
        "ap": "accounts_payable",
        "deferred_revenue": "deferred_revenue",
    }.get(mapped)
    if mapped_line:
        return mapped_line
    line = BS_LINE_BY_TYPE.get(_norm(row.get("expense_type"))) or BS_LINE_BY_TYPE.get(_norm(row.get("account_group")))
    if line != "equity":
        return line or "unmapped"
    name = _norm(row.get("account_name"))
    if "retained" in name:
        return "retained_earnings_account"
    if "stock comp" in name or "sbc" in name:
        return "apic_stock_compensation"
    return "paid_in_capital"


def opening_retained_earnings(bs_rows: Iterable[dict[str, Any]]) -> tuple[str | None, bool | None]:
    """Opening trial balance month and whether it splits retained earnings out of equity.

    ``(None, None)`` without an opening trial balance. Without the split, opening equity is all
    paid-in capital and retained earnings counts only net income after the opening month.
    """
    opening = [r for r in bs_rows if _norm(r.get("source_system")) == OPENING_SOURCE]
    if not opening:
        return None, None
    cutoff = max(str(r.get("period") or "")[:7] for r in opening)
    return cutoff, any(classify_bs_line(r) == "retained_earnings_account" for r in opening)


def gl_opening_retained_earnings(db: Session, organization_id: uuid.UUID) -> tuple[str | None, bool | None]:
    """``opening_retained_earnings`` for the Actual GL, which every version's balances continue from."""
    return opening_retained_earnings(fetch_gl_bs_rows(db, organization_id, "Actual"))


def build_balance_sheet_and_cash_flow(
    bs_rows: Iterable[dict[str, Any]],
    pl_rows: Iterable[dict[str, Any]],
) -> tuple[dict[str, dict[str, float]], dict[str, dict[str, float]]]:
    """Monthly balance sheet and cash flow (mapper column names) from GL rows."""
    bs_rows = list(bs_rows)
    income = build_income_statement_rows(pl_rows)
    opening = {str(r.get("period") or "")[:7] for r in bs_rows if _norm(r.get("source_system")) == OPENING_SOURCE}
    cutoff = max(opening) if opening else None

    activity: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    non_cash: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    retained_base = 0.0
    for r in bs_rows:
        period = str(r.get("period") or "")[:7]
        line = classify_bs_line(r)
        if not period or line is None:
            continue
        amount = float(r.get("amount") or 0.0)
        is_opening = _norm(r.get("source_system")) == OPENING_SOURCE
        if line == "retained_earnings_account":
            if is_opening:
                retained_base += -amount
            continue
        if line == "accumulated_depreciation":
            # A contra-asset role nets into property and equipment. Its credit is non-cash,
            # so investing keeps the capex debit rather than the net change in the asset accounts.
            line = "property_and_equipment_net"
            activity[period][line] += amount
            if not is_opening:
                non_cash[period][line] += amount
            continue
        activity[period][line] += amount
        if not is_opening and _norm(r.get("department")) == NON_CASH_DEPARTMENT:
            non_cash[period][line] += amount

    periods = sorted(set(activity) | {p for p in income if cutoff is None or p > cutoff})
    running: dict[str, float] = defaultdict(float)
    retained = retained_base
    balance: dict[str, dict[str, float]] = {}
    cash_flow: dict[str, dict[str, float]] = {}
    prior_cash: float | None = None
    for p in periods:
        for line, amount in activity[p].items():
            running[line] += amount
        net_income = income.get(p, {}).get("net_income", 0.0) if cutoff is None or p > cutoff else 0.0

        b = {line: running[line] for line in ASSET_LINES}
        b.update({line: -running[line] for line in LIABILITY_LINES})
        b["paid_in_capital"] = -running["paid_in_capital"]
        b["apic_stock_compensation"] = -running["apic_stock_compensation"]
        b["retained_earnings"] = retained
        b["current_period_net_income"] = net_income
        b["equity"] = b["paid_in_capital"] + b["apic_stock_compensation"] + retained + net_income
        b["total_assets"] = sum(b[line] for line in ASSET_LINES)
        b["total_liabilities"] = sum(b[line] for line in LIABILITY_LINES)
        b["total_liabilities_and_equity"] = b["total_liabilities"] + b["equity"]
        b["balance_check"] = b["total_assets"] - b["total_liabilities_and_equity"]
        if running["unmapped"]:
            b["unmapped"] = running["unmapped"]
        balance[p] = b
        retained += net_income

        if prior_cash is not None:
            cash_flow[p] = _cash_flow_month(p, activity[p], non_cash[p], income.get(p, {}), net_income, prior_cash, b["cash"])
        prior_cash = b["cash"]
    return balance, cash_flow


def _cash_flow_month(
    period: str,
    activity: dict[str, float],
    non_cash: dict[str, float],
    income: dict[str, float],
    net_income: float,
    beginning_cash: float,
    balance_sheet_cash: float,
) -> dict[str, float]:
    cf: dict[str, float] = defaultdict(float)
    cf["beginning_cash"] = beginning_cash
    cf["net_income"] = net_income
    cf["depreciation_and_amortization"] = income.get("da", 0.0)
    non_cash_total = -sum(non_cash.values())
    for line, amount in non_cash.items():
        if line in NON_CASH_LABEL:
            cf[NON_CASH_LABEL[line]] += -amount
    # D&A's balance sheet side (PP&E, prepaids, ...) is tagged non-cash; whatever non-cash
    # activity is not D&A or a labeled item shows as other non-cash.
    cf["other_non_cash"] = non_cash_total - cf["depreciation_and_amortization"] - sum(
        cf[label] for label in NON_CASH_LABEL.values()
    )
    for line, amount in activity.items():
        cash_effect = -(amount - non_cash.get(line, 0.0))
        if line in WORKING_CAPITAL:
            cf[WORKING_CAPITAL[line]] += cash_effect
        elif line in INVESTING:
            cf[INVESTING[line]] += cash_effect
        elif line in FINANCING:
            cf[FINANCING[line]] += cash_effect
        elif line == "apic_stock_compensation":
            cf["equity_issuance"] += cash_effect
        elif line not in ("cash",):
            cf["unclassified"] += cash_effect
    cf["non_cash_total"] = non_cash_total
    cf["working_capital_total"] = sum(cf[k] for k in set(WORKING_CAPITAL.values()))
    cf["net_cash_from_operating_activities"] = net_income + cf["non_cash_total"] + cf["working_capital_total"] + cf["unclassified"]
    cf["net_cash_from_investing_activities"] = sum(cf[k] for k in INVESTING.values())
    cf["net_cash_from_financing_activities"] = sum(cf[k] for k in FINANCING.values())
    cf["net_change_in_cash"] = (
        cf["net_cash_from_operating_activities"]
        + cf["net_cash_from_investing_activities"]
        + cf["net_cash_from_financing_activities"]
    )
    cf["ending_cash"] = beginning_cash + cf["net_change_in_cash"]
    cf["balance_sheet_cash"] = balance_sheet_cash
    cf["cash_check"] = cf["ending_cash"] - balance_sheet_cash
    return dict(cf)


def fetch_gl_bs_rows(db: Session, organization_id: uuid.UUID, version: str) -> list[dict[str, Any]]:
    from app.api.deps.request_context import resolve_compare_gl_version
    from app.services.reporting.read_cache import cached_read

    version = resolve_compare_gl_version(version)

    def load() -> list[dict[str, Any]]:
        return _fetch_gl_bs_rows(db, organization_id, version)

    return cached_read(("gl_bs", str(organization_id), version.lower()), load)


def _fetch_gl_bs_rows(db: Session, organization_id: uuid.UUID, version: str) -> list[dict[str, Any]]:
    if not table_exists(db, "gl_actuals"):
        return []
    result = db.execute(
        text(
            f"""
            select to_char(period, 'YYYY-MM') as period, statement, account_group, expense_type,
                   account_number, account_name, department, source_system, sum(amount) as amount
            from gl_actuals
            where organization_id = :org and lower(version) = lower(:version)
              and lower(coalesce(statement, '')) like 'balance%'
              and {ONE_BOOK_SQL}
            group by 1, 2, 3, 4, 5, 6, 7, 8
            """
        ),
        {"org": str(organization_id), "version": version},
    )
    rows = [dict(r) for r in result.mappings()]
    from app.services.reporting.account_maps import load_account_maps, stamp_account_maps

    stamp_account_maps(rows, load_account_maps(db, organization_id))
    return rows


def chain_rows(
    version: str,
    actual_bs: list[dict[str, Any]],
    actual_pl: list[dict[str, Any]],
    version_bs: list[dict[str, Any]],
    version_pl: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str | None]:
    """Rows for one version: Actual before the version's first balance sheet month, then the version."""
    if version == "Actual":
        return actual_bs, actual_pl, None
    if not version_bs:
        return [], [], None
    start = min(str(r["period"])[:7] for r in version_bs)
    bs = [r for r in actual_bs if str(r["period"])[:7] < start] + version_bs
    pl = [r for r in actual_pl if str(r["period"])[:7] < start] + [r for r in version_pl if str(r["period"])[:7] >= start]
    return bs, pl, start


def last_actual_month(actual_bs: list[dict[str, Any]], actual_pl: list[dict[str, Any]]) -> str | None:
    """The latest month the Actual ledger has activity for. Opening balances are not a month of activity."""
    months = {str(r["period"])[:7] for r in actual_pl}
    months |= {str(r["period"])[:7] for r in actual_bs if _norm(r.get("source_system")) != OPENING_SOURCE}
    return max(months) if months else None


def _month(row: dict[str, Any]) -> str:
    return str(row.get("period") or "")[:7]


def prior_month(period: str) -> str:
    """The calendar month before ``period``. January opens on the prior December."""
    year = int(period[:4])
    month = int(period[5:7])
    if month == 1:
        return f"{year - 1:04d}-12"
    return f"{year:04d}-{month - 1:02d}"


def _rows_from(rows: list[dict[str, Any]], start: str, end: str | None = None) -> list[dict[str, Any]]:
    picked = [row for row in rows if _month(row) >= start]
    if end is None:
        return picked
    return [row for row in picked if _month(row) <= end]


def roll_after_close(
    planned: tuple[dict[str, dict[str, float]], dict[str, dict[str, float]]],
    actual_bs: list[dict[str, Any]],
    actual_pl: list[dict[str, Any]],
    version_bs: list[dict[str, Any]],
    version_pl: list[dict[str, Any]],
    as_of: str | None = None,
) -> tuple[dict[str, dict[str, float]], dict[str, dict[str, float]]]:
    """Open every forecast month on the prior month's actual balance, then keep that month's own entries.

    A forecast month the actuals have already reached still opens on the prior actual month, not on the
    forecast month before it. Months after the close are one chain: the first opens on the actual close,
    and each later month, including January after December, opens on the rolled month before it.
    Nothing from the actual month is copied onto the forecast month's own entries.

    ``as_of`` is the month being closed. Actuals already loaded for a later month are not closed yet at that
    point, so the chain starts from ``as_of``. Blank uses the last actual month.
    """
    close = last_actual_month(actual_bs, actual_pl)
    if close is None or not planned[0]:
        return planned
    if as_of:
        close = min(close, as_of)
    forecast_months = sorted({_month(row) for row in version_bs if _month(row)})
    if not forecast_months:
        return planned

    balance = dict(planned[0])
    cash_flow = dict(planned[1])

    def adopt(start: str, end: str | None) -> None:
        # The opening ledger runs through the prior month. For January that month is December.
        opening = prior_month(start)
        built_bs, built_cf = _clip(
            build_balance_sheet_and_cash_flow(
                [row for row in actual_bs if _month(row) <= opening] + _rows_from(version_bs, start, end),
                [row for row in actual_pl if _month(row) <= opening] + _rows_from(version_pl, start, end),
            ),
            start,
        )
        months = [start] if end == start else [
            month for month in forecast_months if month >= start and (end is None or month <= end)
        ]
        for month in months:
            if month in built_bs:
                balance[month] = built_bs[month]
            if month in built_cf:
                cash_flow[month] = built_cf[month]

    for month in forecast_months:
        if month <= close:
            adopt(month, month)
    later = [month for month in forecast_months if month > close]
    if later:
        adopt(later[0], None)
    return balance, cash_flow


def gl_balance_sheet_and_cash_flow_by_period(
    db: Session,
    organization_id: uuid.UUID,
    scenario: str,
    *,
    roll_from_close: bool = False,
    as_of: str | None = None,
) -> tuple[dict[str, dict[str, float]], dict[str, dict[str, float]]]:
    """Monthly balance sheet and cash flow for ``actual`` / ``budget`` / ``forecast`` from the GL.

    With ``roll_from_close`` every Forecast month opens on the prior Actual month when that month is closed,
    and later months chain from there, including January on December (``roll_after_close``). Without it each
    Forecast month continues from the Forecast before it. ``as_of`` is the month being closed.
    """
    version = GL_VERSION_BY_SCENARIO[scenario.lower()]
    actual_bs = fetch_gl_bs_rows(db, organization_id, "Actual")
    actual_pl = fetch_gl_pl_rows(db, organization_id, "Actual")
    if version == "Budget":
        return _budget_balance_sheet_and_cash_flow(db, organization_id, actual_bs, actual_pl)
    if version == "Actual":
        return build_balance_sheet_and_cash_flow(actual_bs, actual_pl)
    version_bs = fetch_gl_bs_rows(db, organization_id, version)
    version_pl = fetch_gl_pl_rows(db, organization_id, version)
    bs_rows, pl_rows, start = chain_rows(version, actual_bs, actual_pl, version_bs, version_pl)
    planned = _clip(build_balance_sheet_and_cash_flow(bs_rows, pl_rows), start)
    if not roll_from_close:
        return planned
    return roll_after_close(planned, actual_bs, actual_pl, version_bs, version_pl, as_of)


def _clip(
    built: tuple[dict[str, dict[str, float]], dict[str, dict[str, float]]],
    start: str | None,
) -> tuple[dict[str, dict[str, float]], dict[str, dict[str, float]]]:
    balance, cash_flow = built
    if not start:
        return balance, cash_flow
    return (
        {p: v for p, v in balance.items() if p >= start},
        {p: v for p, v in cash_flow.items() if p >= start},
    )


def _budget_balance_sheet_and_cash_flow(
    db: Session,
    organization_id: uuid.UUID,
    actual_bs: list[dict[str, Any]],
    actual_pl: list[dict[str, Any]],
) -> tuple[dict[str, dict[str, float]], dict[str, dict[str, float]]]:
    """Loaded budget months continue from Actual. A later year continues from the selected Forecast.

    The Forecast rows are the comparison chosen for this read. Budget 2027 therefore
    opens on that forecast's year-end, not on a different forecast left in the warehouse.
    """
    budget_bs = fetch_gl_bs_rows(db, organization_id, "Budget")
    budget_pl = fetch_gl_pl_rows(db, organization_id, "Budget")
    if not budget_bs:
        return {}, {}
    months = sorted({str(r["period"])[:7] for r in budget_bs})
    years = sorted({m[:4] for m in months})
    forecast_bs, forecast_pl, _ = chain_rows(
        "Forecast",
        actual_bs,
        actual_pl,
        fetch_gl_bs_rows(db, organization_id, "Forecast"),
        fetch_gl_pl_rows(db, organization_id, "Forecast"),
    )
    forecast_months = {str(r["period"])[:7] for r in forecast_bs}
    balance: dict[str, dict[str, float]] = {}
    cash_flow: dict[str, dict[str, float]] = {}
    for year in years:
        prior_dec = f"{int(year) - 1}-12"
        rows_bs = [r for r in budget_bs if str(r["period"])[:7].startswith(year)]
        rows_pl = [r for r in budget_pl if str(r["period"])[:7].startswith(year)]
        if prior_dec not in months and prior_dec in forecast_months:
            start = f"{year}-01"
            bs = [r for r in forecast_bs if str(r["period"])[:7] < start] + rows_bs
            pl = [r for r in forecast_pl if str(r["period"])[:7] < start] + rows_pl
        else:
            bs, pl, start = chain_rows("Budget", actual_bs, actual_pl, rows_bs, rows_pl)
        year_bs, year_cf = _clip(build_balance_sheet_and_cash_flow(bs, pl), start)
        balance.update({p: v for p, v in year_bs.items() if p.startswith(year)})
        cash_flow.update({p: v for p, v in year_cf.items() if p.startswith(year)})
    return balance, cash_flow
