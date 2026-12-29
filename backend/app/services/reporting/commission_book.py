"""Commission amounts already on the ledger for the outlook."""

from __future__ import annotations

import re
import uuid
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.services.dashboard.query_utils import table_exists
from app.services.reporting.period_utils import to_period

_STAMP = re.compile(r" · \d{4}-\d{2}$")


def _amount(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(Decimal(str(value)))
    except (InvalidOperation, ValueError):
        return None


def _one_book(row: Any, rows: list[Any]) -> bool:
    """Keep one ledger copy of a month. A later close file does not replace an earlier book."""
    load_name = str(row.get("load_name") or "")
    if not load_name or not _STAMP.search(load_name):
        return True
    period = _period(row.get("period"))
    stamp = load_name[-7:]
    if period == stamp:
        return True
    for kept in rows:
        if _period(kept.get("period")) != period:
            continue
        kept_name = str(kept.get("load_name") or "")
        if not kept_name:
            return False
        if _STAMP.search(kept_name) and kept_name[-7:] < stamp:
            return False
    return True


def _period(value: Any) -> str | None:
    if value in (None, ""):
        return None
    try:
        return to_period(value)
    except (TypeError, ValueError):
        text_value = str(value).strip()
        return text_value[:7] if len(text_value) >= 7 else None


def _gl_book(db: Session, organization_id: uuid.UUID, version: str) -> dict[str, Any]:
    """Closed and loaded months from the ledger. Schedule and roll-forward files are not read."""
    from app.api.deps.request_context import resolve_compare_gl_version

    if not table_exists(db, "gl_actuals"):
        return {"months": {}}
    ledger = resolve_compare_gl_version(version)
    rows = list(
        db.execute(
            text(
                """
                select period, account_number, account_name, amount, notes, load_name
                from gl_actuals
                where organization_id = :org
                  and lower(version) = lower(:version)
                  and (
                    account_number in ('1000', '1250', '1550', '6200', '6210')
                    or lower(coalesce(account_name, '')) like 'sales commissions%'
                  )
                """
            ),
            {"org": str(organization_id), "version": ledger},
        ).mappings()
    )
    rows = [row for row in rows if _one_book(row, rows)]

    activity: dict[str, dict[str, Decimal]] = defaultdict(
        lambda: {
            "current": Decimal("0"),
            "noncurrent": Decimal("0"),
            "expense": Decimal("0"),
            "paid": Decimal("0"),
            "paid_seen": Decimal("0"),
        }
    )
    for row in rows:
        period = _period(row.get("period"))
        if not period:
            continue
        amount = Decimal(str(row.get("amount") or 0))
        account = str(row.get("account_number") or "")
        month = activity[period]
        if account == "1250":
            month["current"] += amount
        elif account == "1550":
            month["noncurrent"] += amount
        elif account in {"6200", "6210"} or str(row.get("account_name") or "").lower().startswith("sales commissions"):
            month["expense"] += amount
        elif account == "1000" and "commission" in f"{row.get('notes') or ''} {row.get('account_name') or ''}".lower():
            month["paid"] += abs(amount)
            month["paid_seen"] += 1

    months: dict[str, dict[str, Any]] = {}
    ending_current = Decimal("0")
    ending_noncurrent = Decimal("0")
    for period in sorted(activity):
        month = activity[period]
        beginning = ending_current + ending_noncurrent
        ending_current += month["current"]
        ending_noncurrent += month["noncurrent"]
        ending = ending_current + ending_noncurrent
        months[period] = {
            "beginning": float(beginning),
            "ending": float(ending),
            "current": float(ending_current),
            "noncurrent": float(ending_noncurrent),
            "expense": float(month["expense"]),
            "paid": float(month["paid"]) if month["paid_seen"] else None,
            "source": "gl_actuals",
        }
    return {"months": months, "source": "gl_actuals"}


def build_commission_book(db: Session, organization_id: uuid.UUID) -> dict[str, Any]:
    """Commission book from the ledger. A commission schedule or roll-forward file is not read."""
    return {
        "Actual": _gl_book(db, organization_id, "Actual"),
        "Forecast": _gl_book(db, organization_id, "Forecast"),
    }


def build_commission_expense(db: Session, organization_id: uuid.UUID) -> dict[str, dict[str, float]]:
    """Commission expense already on the ledger, by scenario and month.

    The account name is Sales Commissions. Account 6200 is not used: a forecast
    copy posts general and administrative expense to 6200.
    """
    from app.api.deps.request_context import resolve_compare_gl_version
    from app.services.reporting.gl_one_book import ONE_BOOK_SQL

    if not table_exists(db, "gl_actuals"):
        return {"Actual": {}, "Forecast": {}}
    out: dict[str, dict[str, float]] = {}
    for scenario, version in (("Actual", "Actual"), ("Forecast", "Forecast")):
        ledger = resolve_compare_gl_version(version)
        rows = db.execute(
            text(
                f"""
                select to_char(period, 'YYYY-MM') as period, sum(amount) as amount
                from gl_actuals
                where organization_id = :org
                  and lower(version) = lower(:version)
                  and lower(coalesce(account_name, '')) like 'sales commissions%'
                  and {ONE_BOOK_SQL}
                group by 1
                order by 1
                """
            ),
            {"org": str(organization_id), "version": ledger},
        ).mappings()
        months: dict[str, float] = {}
        for row in rows:
            amount = _amount(row.get("amount"))
            period = _period(row.get("period"))
            if period and amount is not None:
                months[period] = amount
        out[scenario] = months
    return out
