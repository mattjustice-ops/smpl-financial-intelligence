"""Loaded commission schedule and deferred-commission roll-forward for the outlook."""

from __future__ import annotations

import uuid
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy.orm import Session

from app.services.dashboard.query_utils import fetch_table_rows, table_exists
from app.services.reporting.period_utils import to_period

_PLAN_LABEL = {
    "new business": "New business",
    "expansion": "Expansion",
    "renewal": "Renewal",
}

_SCHEDULE_TABLES = (
    ("Actual", "actual_commission_plans", "actual_commission_schedule", "actual_deferred_commissions_rollforward"),
    ("Forecast", "forecast_commission_plans", "forecast_commission_schedule", "forecast_deferred_commissions_rollforward"),
)


def _amount(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(Decimal(str(value)))
    except (InvalidOperation, ValueError):
        return None


def _period(value: Any) -> str | None:
    if value in (None, ""):
        return None
    try:
        return to_period(value)
    except (TypeError, ValueError):
        text = str(value).strip()
        return text[:7] if len(text) >= 7 else None


def _plan_label(plan: dict[str, Any]) -> str:
    kind = str(plan.get("eligible_opportunity_type") or "").strip()
    return _PLAN_LABEL.get(kind.lower(), kind or str(plan.get("plan_id") or ""))


def _plans_by_id(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    plans: dict[str, dict[str, Any]] = {}
    for row in rows:
        plan_id = str(row.get("plan_id") or "").strip()
        if not plan_id:
            continue
        plans[plan_id] = {
            "plan_id": plan_id,
            "label": _plan_label(row),
            "opportunity_type": str(row.get("eligible_opportunity_type") or "").strip() or None,
        }
    return plans


def _schedule_by_period(
    rows: list[dict[str, Any]],
    plans: dict[str, dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    by_period: dict[str, dict[str, Any]] = {}
    for row in rows:
        period = _period(row.get("period"))
        plan_id = str(row.get("plan_id") or "").strip()
        if not period or not plan_id:
            continue
        month = by_period.setdefault(period, {"plans": {}, "earned": None})
        earned = _amount(row.get("commission_payout"))
        month["plans"][plan_id] = {
            "plan_id": plan_id,
            "label": (plans.get(plan_id) or {}).get("label") or plan_id,
            "base": _amount(row.get("commission_base_arr")),
            "rate": _amount(row.get("commission_rate")),
            "earned": earned,
            "capitalized": _amount(row.get("capitalized_amount")),
            "expensed": _amount(row.get("expensed_amount")),
        }
    for month in by_period.values():
        amounts = [plan.get("earned") for plan in month["plans"].values()]
        if amounts and all(amount is not None for amount in amounts):
            month["earned"] = sum(amounts)
    return by_period


def _rollforward_by_period(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    by_period: dict[str, dict[str, Any]] = {}
    for row in rows:
        period = _period(row.get("period"))
        if not period:
            continue
        by_period[period] = {
            "beginning": _amount(row.get("beginning_deferred_commissions")),
            "capitalized": _amount(row.get("capitalized_commissions")),
            "amortization": _amount(row.get("commission_amortization")),
            "ending": _amount(row.get("ending_deferred_commissions")),
            "current": _amount(row.get("current_portion")),
            "noncurrent": _amount(row.get("noncurrent_portion")),
            "payouts": _amount(row.get("total_commission_payouts")),
            "payroll_tax": _amount(row.get("payroll_tax_on_commissions")),
            "expensed": _amount(row.get("expensed_commissions")),
        }
    return by_period


def _scenario_book(
    db: Session,
    organization_id: uuid.UUID,
    plans_table: str,
    schedule_table: str,
    rollforward_table: str,
) -> dict[str, Any]:
    plans = _plans_by_id(fetch_table_rows(db, plans_table, organization_id) if table_exists(db, plans_table) else [])
    schedule = _schedule_by_period(
        fetch_table_rows(db, schedule_table, organization_id) if table_exists(db, schedule_table) else [],
        plans,
    )
    rollforward = _rollforward_by_period(
        fetch_table_rows(db, rollforward_table, organization_id) if table_exists(db, rollforward_table) else []
    )
    return {
        "plans": list(plans.values()),
        "schedule": schedule,
        "rollforward": rollforward,
    }


def build_commission_book(db: Session, organization_id: uuid.UUID) -> dict[str, Any]:
    """Actual and Forecast commission books as loaded. Missing months stay absent."""
    return {
        scenario: _scenario_book(db, organization_id, plans_table, schedule_table, rollforward_table)
        for scenario, plans_table, schedule_table, rollforward_table in _SCHEDULE_TABLES
    }


def build_commission_expense(db: Session, organization_id: uuid.UUID) -> dict[str, dict[str, float]]:
    """Commission expense already on the ledger, by scenario and month.

    The account name is Sales Commissions. Account 6200 is not used: a forecast
    copy posts general and administrative expense to 6200.
    """
    from sqlalchemy import text

    from app.api.deps.request_context import resolve_compare_gl_version
    from app.services.dashboard.query_utils import table_exists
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
