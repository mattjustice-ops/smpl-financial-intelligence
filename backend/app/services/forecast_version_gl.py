"""Forecast version GL detail: department and account rows the P&L and board read."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, text
from sqlalchemy.orm import Session

from app.models.demo_finance import GlActual
from app.services.dashboard.query_utils import table_exists
from app.services.reporting.board_workforce import base_forecast_reqs
from app.services.reporting.engine_accounts import cogs_vendor_shares
from app.services.reporting.gl_income_statement import (
    build_cogs_detail_rows,
    build_opex_detail_rows,
    classify_gl_line,
    fetch_gl_pl_rows_for_book,
)
from app.services.reporting.gl_one_book import ONE_BOOK_SQL

_LINE_IS = {
    "revenue": ("revenue",),
    "cogs": ("cost_of_revenue", "cogs"),
    "sm": ("sales_and_marketing", "sm"),
    "rd": ("research_and_development", "rd"),
    "ga": ("general_and_administrative", "ga"),
    "da": ("depreciation_and_amortization", "da"),
    "interest": ("interest_expense", "interest"),
    "tax": ("tax_expense", "tax"),
}
_STATEMENT_ACCOUNTS = {
    "Revenue",
    "Cost of Revenue",
    "Sales and Marketing",
    "Research and Development",
    "General and Administrative",
    "Depreciation and Amortization",
    "Interest Expense",
    "Income Tax",
}
_STATEMENT_NAMES = {
    "revenue": "Revenue",
    "cogs": "Cost of Revenue",
    "sm": "Sales and Marketing",
    "rd": "Research and Development",
    "ga": "General and Administrative",
    "da": "Depreciation and Amortization",
    "interest": "Interest Expense",
    "tax": "Income Tax",
}
_ACCOUNT_GROUP = {
    "revenue": "Revenue",
    "cogs": "COGS",
    "sm": "S&M",
    "rd": "R&D",
    "ga": "G&A",
    "da": "D&A",
    "interest": "Interest",
    "tax": "Tax",
}
_STATEMENT_CATEGORY = {
    "revenue": "Revenue",
    "cogs": "COGS",
    "sm": "Operating Expense",
    "rd": "Operating Expense",
    "ga": "Operating Expense",
    "da": "D&A",
    "interest": "Interest",
    "tax": "Tax",
}


def _book_rows(
    db: Session,
    organization_id: uuid.UUID,
    version: str,
    *,
    after: str | None = None,
    through: str | None = None,
    balance_sheet_only: bool = False,
) -> list[dict[str, Any]]:
    """One ledger version, every statement. A selected reporting copy does not replace this book."""
    if not table_exists(db, "gl_actuals"):
        return []
    clauses = [
        "organization_id = :org",
        "lower(version) = lower(:version)",
        ONE_BOOK_SQL,
    ]
    params: dict[str, Any] = {"org": str(organization_id), "version": version}
    if after:
        clauses.append("to_char(period, 'YYYY-MM') > :after")
        params["after"] = after
    if through:
        clauses.append("to_char(period, 'YYYY-MM') <= :through")
        params["through"] = through
    if balance_sheet_only:
        clauses.append("lower(coalesce(statement, '')) like 'balance%'")
    result = db.execute(
        text(
            f"""
            select to_char(period, 'YYYY-MM') as period, statement, statement_category, category,
                   account_group, expense_type, account_number, account_name, department,
                   source_system, notes, sum(amount) as amount
            from gl_actuals
            where {' and '.join(clauses)}
            group by 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11
            order by 1, 7, 8, 9
            """
        ),
        params,
    )
    return [dict(row) for row in result.mappings()]


def base_forecast_funnel(db: Session, organization_id: uuid.UUID, as_of: str) -> dict[str, dict[str, dict[str, float]]]:
    """``{period: {channel: {sqls, sals, opportunities_created}}}`` on the base forecast file, for months after the close.

    A loaded version's rows are left out: versions saved before these fields were kept have them blank.
    """
    if not table_exists(db, "forecast_marketing_pipeline"):
        return {}
    rows = db.execute(
        text("select * from forecast_marketing_pipeline where cast(organization_id as text) = :org"),
        {"org": str(organization_id)},
    ).mappings()
    out: dict[str, dict[str, dict[str, float]]] = {}
    for row in rows:
        period = str(row.get("period") or "")[:7]
        channel = str(row.get("marketing_channel") or "").strip()
        if period <= as_of or not channel or str(row.get("forecast_version_id") or "").strip():
            continue
        values = {
            key: float(row[key])
            for key in ("sqls", "sals", "opportunities_created")
            if row.get(key) not in (None, "")
        }
        if values:
            out.setdefault(period, {})[channel] = values
    return out


def base_forecast_arr(db: Session, organization_id: uuid.UUID, as_of: str) -> dict[str, dict[str, float | None]]:
    """ARR movements by month on the base forecast file, for months after the close.

    These are the contract event totals the forecast engine holds. A loaded version's rows are left out, so an
    amount changed on that version is not counted again on top of itself.
    """
    from app.services.reporting.three_statement_payload import _aggregate_mrr_by_period, _normalize_mrr_metrics

    if not table_exists(db, "forecast_mrr_waterfall"):
        return {}
    rows = db.execute(
        text("select * from forecast_mrr_waterfall where cast(organization_id as text) = :org"),
        {"org": str(organization_id)},
    ).mappings()
    base = [
        dict(row)
        for row in rows
        if str(row.get("period") or "")[:7] > as_of
        and not str(row.get("forecast_version_id") or "").strip()
        and str(row.get("version") or "Forecast").strip().lower() == "forecast"
    ]
    return {period: _normalize_mrr_metrics(row) for period, row in sorted(_aggregate_mrr_by_period(base).items())}


def forecast_gl_book(
    db: Session,
    organization_id: uuid.UUID,
    as_of: str,
) -> dict[str, Any]:
    """Live Forecast GL after the close, plus the Actual close balances those months open on."""
    rows = [
        row
        for row in fetch_gl_pl_rows_for_book(db, organization_id, "Forecast")
        if str(row.get("period") or "")[:7] > as_of
    ]
    gl_rows = _book_rows(db, organization_id, "Forecast", after=as_of)
    close_balances = _book_rows(
        db,
        organization_id,
        "Actual",
        through=as_of,
        balance_sheet_only=True,
    )
    rolled: dict[str, dict[str, Any]] = {}
    for row in close_balances:
        key = str(row.get("account_number") or "")
        if not key:
            continue
        held = rolled.setdefault(
            key,
            {
                "account_number": key,
                "account_name": row.get("account_name"),
                "statement": row.get("statement") or "Balance Sheet",
                "statement_category": row.get("statement_category") or row.get("category"),
                "account_group": row.get("account_group"),
                "expense_type": row.get("expense_type"),
                "amount": 0.0,
            },
        )
        held["amount"] = float(held["amount"]) + float(row.get("amount") or 0.0)
    return {
        "gl_opex": build_opex_detail_rows(rows),
        "gl_cogs": build_cogs_detail_rows(rows),
        "gl_rows": gl_rows,
        "close_balances": list(rolled.values()),
        "cogs_vendors": cogs_vendor_shares(db, organization_id, as_of),
        "open_reqs": base_forecast_reqs(db, organization_id, as_of),
        "funnel": base_forecast_funnel(db, organization_id, as_of),
        "arr_goal": base_forecast_arr(db, organization_id, as_of),
    }


def _num(row: dict[str, Any], *keys: str) -> float | None:
    for key in keys:
        raw = row.get(key)
        if raw not in (None, ""):
            return float(raw)
    return None


def _detail_line(row: dict[str, Any]) -> str | None:
    line = str(row.get("line_type") or "").strip().lower()
    mapped = {
        "revenue": "revenue",
        "cogs": "cogs",
        "cost of revenue": "cogs",
        "sm": "sm",
        "sales and marketing": "sm",
        "rd": "rd",
        "research and development": "rd",
        "ga": "ga",
        "general and administrative": "ga",
        "da": "da",
        "d&a": "da",
        "depreciation and amortization": "da",
        "interest": "interest",
        "interest expense": "interest",
        "tax": "tax",
        "tax expense": "tax",
        "income tax": "tax",
    }.get(line)
    if mapped:
        return mapped
    return classify_gl_line(
        {
            "statement": row.get("statement") or "Income Statement",
            "statement_category": row.get("statement_category") or row.get("line_type"),
            "account_group": row.get("account_group"),
            "department": row.get("department"),
            "account_name": row.get("account_name") or row.get("gl_account"),
        }
    )


def footing_lines(
    detail: list[dict[str, Any]],
    income: list[dict[str, Any]],
) -> dict[str, set[str]]:
    """Periods and statement lines whose department and account rows equal the saved income statement."""
    if not detail or not income:
        return {}
    by_period: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    covered: dict[str, set[str]] = defaultdict(set)
    for row in detail:
        period = str(row.get("period") or "")[:7]
        line = _detail_line(row)
        if not period or line not in _LINE_IS:
            continue
        amount = _num(row, "forecast_amount", "amount")
        if amount is None:
            continue
        by_period[period][line] += amount
        covered[period].add(line)
    income_by_period = {str(row.get("period") or "")[:7]: row for row in income}
    foots: dict[str, set[str]] = {}
    for period, lines in covered.items():
        saved = income_by_period.get(period)
        if not saved:
            continue
        kept: set[str] = set()
        for line in lines:
            expected = _num(saved, *_LINE_IS[line])
            if expected is None:
                continue
            got = by_period[period][line]
            if line == "revenue":
                got = abs(got)
                expected = abs(expected)
            if abs(got - expected) <= 1:
                kept.add(line)
        if kept:
            foots[period] = kept
    return foots


def detail_foots_income(detail: list[dict[str, Any]], income: list[dict[str, Any]]) -> bool:
    """True when every covered statement line equals the saved income statement."""
    foots = footing_lines(detail, income)
    if not foots:
        return False
    covered: dict[str, set[str]] = defaultdict(set)
    for row in detail:
        period = str(row.get("period") or "")[:7]
        line = _detail_line(row)
        if period and line in _LINE_IS:
            covered[period].add(line)
    return all(covered[period] <= foots.get(period, set()) for period in covered)


_LINE_LABEL = {
    "revenue": "Revenue",
    "cogs": "Cost of revenue",
    "sm": "Sales & Marketing",
    "rd": "Research & Development",
    "ga": "General & Administrative",
    "da": "Depreciation",
    "interest": "Interest",
    "tax": "Tax",
}


def version_detail_problems(tables: dict[str, list[dict[str, Any]]], *, scenario: str = "forecast") -> list[str]:
    """Why a version's own accounts cannot stand behind its income statement. Empty when they can."""
    income = [row for row in (tables.get(f"{scenario}_income_statement") or []) if isinstance(row, dict)]
    detail = [row for row in (tables.get(f"{scenario}_gl_detail") or []) if isinstance(row, dict)]
    if not income:
        return []
    if not detail:
        return ["This version has no department and account rows."]
    foots = footing_lines(detail, income)
    problems: list[str] = []
    for saved in income:
        period = str(saved.get("period") or "")[:7]
        for line, keys in _LINE_IS.items():
            amount = _num(saved, *keys)
            if amount is None or line in foots.get(period, set()):
                continue
            covered = any(str(row.get("period") or "")[:7] == period and _detail_line(row) == line for row in detail)
            if abs(amount) > 1 or covered:
                problems.append(f"{period} {_LINE_LABEL[line]}: the accounts do not equal the income statement.")
    for row in detail:
        if _is_balance_sheet_detail(row):
            continue
        missing = [
            key.replace("_", " ")
            for key in ("department", "account_number", "account_name", "expense_type")
            if not str(row.get(key) or "").strip()
        ]
        if missing:
            name = str(row.get("account_name") or row.get("gl_account") or "An account")
            problems.append(f"{str(row.get('period') or '')[:7]} {name}: no {', '.join(missing)}.")
    return problems


def _is_balance_sheet_detail(row: dict[str, Any]) -> bool:
    statement = str(row.get("statement") or "").strip().lower()
    line = str(row.get("line_type") or "").strip().lower()
    return "balance" in statement or line in {"bs", "balance sheet", "cash"}


def _write_balance_sheet_detail(
    db: Session,
    organization_id: uuid.UUID,
    copy_name: str,
    detail: list[dict[str, Any]],
) -> int:
    """Replace the copy's balance sheet journals with the version's account rows."""
    rows = [row for row in detail if _is_balance_sheet_detail(row)]
    if not rows:
        return 0
    periods = sorted({str(row.get("period") or "")[:7] for row in rows if str(row.get("period") or "")[:7]})
    for period in periods:
        year, month = int(period[:4]), int(period[5:7])
        db.execute(
            delete(GlActual).where(
                GlActual.organization_id == organization_id,
                GlActual.version == copy_name,
                GlActual.period == date(year, month, 1),
                GlActual.statement == "Balance Sheet",
            )
        )
    written = 0
    for idx, row in enumerate(rows, start=1):
        period = str(row.get("period") or "")[:7]
        amount = _num(row, "forecast_amount", "amount")
        account = str(row.get("account_name") or row.get("gl_account") or "").strip()
        if not period or amount is None or not account:
            continue
        year, month = int(period[:4]), int(period[5:7])
        db.add(
            GlActual(
                organization_id=organization_id,
                period=date(year, month, 1),
                version=copy_name,
                account_number=str(row.get("account_number") or row.get("gl_account") or account)[:64],
                account_name=account,
                statement="Balance Sheet",
                statement_category=str(row.get("statement_category") or "Assets"),
                account_group=str(row.get("account_group") or ""),
                expense_type=str(row.get("expense_type") or row.get("account_group") or ""),
                department=str(row.get("department") or ""),
                cost_center="",
                sub_department="",
                vendor_id="",
                source_file=f"{copy_name}_gl_detail.csv",
                source_record_id=f"{copy_name}-{period}-bs-{idx}",
                amount=Decimal(str(round(amount, 2))),
                currency="USD",
                subsidiary="US Parent",
                source_system="forecast_version_gl",
                notes=str(row.get("notes") or "Forecast version balance sheet account row"),
            )
        )
        written += 1
    db.flush()
    return written


def write_version_gl_detail(
    db: Session,
    organization_id: uuid.UUID,
    copy_name: str,
    tables: dict[str, list[dict[str, Any]]],
    *,
    scenario: str = "forecast",
) -> int:
    """Put the version's department, account and vendor rows on the copy ledger.

    Statement-total journals stay when the version has no account detail, or when
    that detail does not equal the saved income statement. Detail that foots
    replaces those statement totals so the board does not count the month twice.
    Balance sheet and cash accounts replace the statement journals for those months.
    """
    detail = [row for row in (tables.get(f"{scenario}_gl_detail") or []) if isinstance(row, dict)]
    income = [row for row in (tables.get(f"{scenario}_income_statement") or []) if isinstance(row, dict)]
    written = _write_balance_sheet_detail(db, organization_id, copy_name, detail)
    foots = footing_lines(detail, income)
    if not foots:
        return written
    for period, lines in foots.items():
        drop_names = {_STATEMENT_NAMES[line] for line in lines if line in _STATEMENT_NAMES}
        if not drop_names:
            continue
        year, month = int(period[:4]), int(period[5:7])
        db.execute(
            delete(GlActual).where(
                GlActual.organization_id == organization_id,
                GlActual.version == copy_name,
                GlActual.period == date(year, month, 1),
                GlActual.account_name.in_(drop_names),
            )
        )
    for idx, row in enumerate(detail, start=1):
        if _is_balance_sheet_detail(row):
            continue
        period = str(row.get("period") or "")[:7]
        line = _detail_line(row)
        amount = _num(row, "forecast_amount", "amount")
        if not period or line not in foots.get(period, set()) or amount is None:
            continue
        account = str(row.get("account_name") or row.get("gl_account") or "").strip()
        department = str(row.get("department") or "").strip()
        if not account or (account in _STATEMENT_ACCOUNTS and not department):
            continue
        signed = -abs(amount) if line == "revenue" else amount
        year, month = int(period[:4]), int(period[5:7])
        db.add(
            GlActual(
                organization_id=organization_id,
                period=date(year, month, 1),
                version=copy_name,
                account_number=str(row.get("account_number") or row.get("gl_account") or account)[:64],
                account_name=account,
                statement="Income Statement",
                statement_category=_STATEMENT_CATEGORY.get(line, "Operating Expense"),
                account_group=str(row.get("account_group") or _ACCOUNT_GROUP.get(line, "")),
                expense_type=str(row.get("expense_type") or ""),
                department=department,
                cost_center="",
                sub_department="",
                vendor_id=str(row.get("vendor_id") or "").strip(),
                vendor_name=str(row.get("vendor_name") or "").strip() or None,
                source_file=f"{copy_name}_gl_detail.csv",
                source_record_id=f"{copy_name}-{period}-{idx}",
                amount=Decimal(str(round(signed, 2))),
                currency="USD",
                subsidiary="US Parent",
                source_system=f"{scenario}_version_gl",
                notes=f"{scenario.capitalize()} version department and account row",
            )
        )
        written += 1
    db.flush()
    return written
