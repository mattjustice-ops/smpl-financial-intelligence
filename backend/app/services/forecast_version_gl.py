"""Forecast version GL detail: department and account rows the P&L and board read."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.models.demo_finance import GlActual
from app.services.reporting.gl_income_statement import (
    build_cogs_detail_rows,
    build_opex_detail_rows,
    classify_gl_line,
    fetch_gl_pl_rows_for_book,
)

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


def forecast_gl_book(
    db: Session,
    organization_id: uuid.UUID,
    as_of: str,
) -> dict[str, dict[str, dict[str, float]]]:
    """Live Forecast GL opex and cost of revenue by department and account, after the close."""
    rows = [
        row
        for row in fetch_gl_pl_rows_for_book(db, organization_id, "Forecast")
        if str(row.get("period") or "")[:7] > as_of
    ]
    return {
        "gl_opex": build_opex_detail_rows(rows),
        "gl_cogs": build_cogs_detail_rows(rows),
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


def write_version_gl_detail(
    db: Session,
    organization_id: uuid.UUID,
    copy_name: str,
    tables: dict[str, list[dict[str, Any]]],
) -> int:
    """Put the version's department and account rows on the copy ledger.

    Statement-total journals stay when the version has no account detail, or when
    that detail does not equal the saved income statement. Detail that foots
    replaces those statement totals so the board does not count the month twice.
    """
    detail = [row for row in (tables.get("forecast_gl_detail") or []) if isinstance(row, dict)]
    income = [row for row in (tables.get("forecast_income_statement") or []) if isinstance(row, dict)]
    foots = footing_lines(detail, income)
    if not foots:
        return 0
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
    written = 0
    for idx, row in enumerate(detail, start=1):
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
                vendor_id="",
                source_file=f"{copy_name}_gl_detail.csv",
                source_record_id=f"{copy_name}-{period}-{idx}",
                amount=Decimal(str(round(signed, 2))),
                currency="USD",
                subsidiary="US Parent",
                source_system="forecast_version_gl",
                notes="Forecast version department and account row",
            )
        )
        written += 1
    db.flush()
    return written
