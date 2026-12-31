"""Accounts and vendors the engines put their plan amounts on when they save.

The engines plan by line. The chart of accounts says which department and account each line posts to, and the
closed books say which vendors stand behind a cost of revenue account. Nothing here changes a planned amount.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.deps.request_context import reset_compare_versions, set_compare_versions
from app.services.dashboard.query_utils import table_exists
from app.services.reporting.account_maps import load_account_maps, stamp_account_maps
from app.services.reporting.gl_income_statement import classify_gl_line, fetch_gl_pl_rows
from app.services.reporting.gl_one_book import ONE_BOOK_SQL
from app.services.reporting.period_utils import prior_period

RUN_RATE_MONTHS = 3
VENDOR_MONTHS = 3
ENGINE_LINES = ("sm", "rd", "ga", "cogs")


def _text(value: Any) -> str:
    return str(value or "").strip()


def _months_back(last: str, count: int) -> list[str]:
    months = [last]
    while len(months) < count:
        months.append(prior_period(months[-1]))
    return sorted(months)


def vendor_shares(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each vendor's share of its cost of revenue account. An account with no named vendor is left out."""
    amounts: dict[tuple[str, str], dict[tuple[str, str], float]] = defaultdict(lambda: defaultdict(float))
    for row in rows:
        if classify_gl_line(row) != "cogs":
            continue
        account = (_text(row.get("department")), _text(row.get("account_number")))
        vendor = (_text(row.get("vendor_id")), _text(row.get("vendor_name")))
        amounts[account][vendor] += float(row.get("amount") or 0.0)
    out: list[dict[str, Any]] = []
    for (department, number), vendors in sorted(amounts.items()):
        total = sum(vendors.values())
        if total <= 0 or not any(vendor_id or name for vendor_id, name in vendors):
            continue
        for (vendor_id, name), amount in sorted(vendors.items(), key=lambda item: -item[1]):
            if abs(amount) < 0.005:
                continue
            out.append(
                {
                    "department": department,
                    "account_number": number,
                    "vendor_id": vendor_id,
                    "vendor_name": name or vendor_id,
                    "share": amount / total,
                }
            )
    return out


def cogs_vendor_shares(db: Session, organization_id: uuid.UUID, as_of: str) -> list[dict[str, Any]]:
    """Vendor shares of cost of revenue over the last three closed months of Actual GL."""
    if not table_exists(db, "gl_actuals"):
        return []
    months = _months_back(as_of, VENDOR_MONTHS)
    rows = [
        dict(row)
        for row in db.execute(
            text(
                f"""
                select statement, statement_category, category, account_group, expense_type, account_number,
                       account_name, department, vendor_id, vendor_name, sum(amount) as amount
                from gl_actuals
                where organization_id = :org and lower(version) = 'actual'
                  and to_char(period, 'YYYY-MM') between :first and :last
                  and {ONE_BOOK_SQL}
                group by 1, 2, 3, 4, 5, 6, 7, 8, 9, 10
                """
            ),
            {"org": str(organization_id), "first": months[0], "last": months[-1]},
        ).mappings()
    ]
    stamp_account_maps(rows, load_account_maps(db, organization_id))
    return vendor_shares(rows)


def account_rows(
    actual: list[dict[str, Any]], forecast: list[dict[str, Any]], *, months: list[str], as_of: str
) -> list[dict[str, Any]]:
    """Expense accounts by line, department and expense type with their monthly run-rate.

    Closed months are Actual and later months are the forecast, the same as the engines' statements. An account
    with no run-rate stays on the list at zero, so a planned severance still has an account to post to.
    """
    window = set(months)
    amounts: dict[tuple[str, ...], float] = defaultdict(float)
    for rows, closed in ((actual, True), (forecast, False)):
        for row in rows:
            line = classify_gl_line(row)
            if line not in ENGINE_LINES:
                continue
            key = (
                line,
                _text(row.get("department")),
                _text(row.get("expense_type")),
                _text(row.get("account_number")),
                _text(row.get("account_name")),
                _text(row.get("account_group")),
            )
            if not all(key):
                continue
            period = _text(row.get("period"))[:7]
            in_window = period in window and (period <= as_of) == closed
            amounts[key] += float(row.get("amount") or 0.0) / len(months) if in_window else 0.0
    fields = ("line", "department", "expense_type", "account_number", "account_name", "account_group")
    return [{**dict(zip(fields, key)), "amount": round(amount, 6)} for key, amount in sorted(amounts.items())]


def budget_account_map(
    db: Session, organization_id: uuid.UUID, *, budget_year: int, as_of: str, forecast_version: str | None
) -> dict[str, Any]:
    """What a budget save needs to put each planned line on its department, account and vendor."""
    months = _months_back(f"{budget_year - 1:04d}-12", RUN_RATE_MONTHS)
    tokens = set_compare_versions(forecast_version, None)
    try:
        actual = fetch_gl_pl_rows(db, organization_id, "Actual")
        forecast = fetch_gl_pl_rows(db, organization_id, "Forecast")
    finally:
        reset_compare_versions(tokens)
    return {
        "budget_year": budget_year,
        "as_of": as_of,
        "months": months,
        "accounts": account_rows(actual, forecast, months=months, as_of=as_of),
        "cogs_vendors": cogs_vendor_shares(db, organization_id, as_of),
        "vendor_months": _months_back(as_of, VENDOR_MONTHS),
    }
