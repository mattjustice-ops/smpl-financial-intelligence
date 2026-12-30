"""Cash walk from the same GL the statements read.

Beginning and ending cash are the statement cash balances. Named walk lines
are the GL cash-account rows that name that cash movement. A cash row with no
named purpose stays unclassified. A missing named line stays blank. The stored
cash-flow bridge, a payroll register, a payout file, and an AP file do not
fill a walk line.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.deps.request_context import resolve_compare_gl_version
from app.services.dashboard.query_utils import table_exists
from app.services.reporting.gl_balance_sheet import gl_balance_sheet_and_cash_flow_by_period
from app.services.reporting.gl_income_statement import GL_VERSION_BY_SCENARIO
from app.services.reporting.gl_one_book import ONE_BOOK_SQL
from app.services.reporting.period_utils import period_range, prior_period, to_period

NAMED_LINES = (
    "collections",
    "payroll",
    "commission",
    "vendor",
    "tax",
    "interest",
    "other_operating",
    "capex",
    "financing",
)
OUTFLOW_LINES = frozenset(
    {"payroll", "commission", "vendor", "tax", "interest", "other_operating", "capex"}
)
UNCLASSIFIED_MARKERS = (
    "other side of this month",
    "cash movement",
    "cash retained after correcting",
    "cash plug",
    "period cash activity",
)


def classify_cash_note(notes: str, account_name: str = "") -> str:
    """Name the cash movement on one GL cash row, or leave it unclassified."""
    blob = f"{notes or ''} {account_name or ''}".strip().lower()
    if not blob or any(marker in blob for marker in UNCLASSIFIED_MARKERS):
        return "unclassified"
    if "commission" in blob:
        return "commission"
    if "collect" in blob:
        return "collections"
    if "payroll" in blob:
        return "payroll"
    if "vendor" in blob:
        return "vendor"
    if "income tax" in blob or "tax paid" in blob or ("cash paid" in blob and "tax" in blob):
        return "tax"
    if "interest" in blob:
        return "interest"
    if "capex" in blob or "capital expenditure" in blob:
        return "capex"
    if (
        "debt journal" in blob
        or "equity journal" in blob
        or "equity raise" in blob
        or "financing" in blob
    ):
        return "financing"
    if "other operating" in blob:
        return "other_operating"
    return "unclassified"


def _amount(value: Any) -> float:
    return round(float(value or 0), 2)


def walk_lines_from_cash_rows(rows: list[dict[str, Any]]) -> dict[str, float | None]:
    """Classify one month of GL cash rows. A line with no row stays blank."""
    totals: dict[str, float] = defaultdict(float)
    seen: set[str] = set()
    for raw in rows:
        kind = classify_cash_note(str(raw.get("notes") or ""), str(raw.get("account_name") or ""))
        amount = _amount(raw.get("amount"))
        seen.add(kind)
        if kind in OUTFLOW_LINES:
            totals[kind] += -amount
        else:
            totals[kind] += amount
    lines: dict[str, float | None] = {name: None for name in NAMED_LINES}
    lines["unclassified"] = None
    for name in NAMED_LINES:
        if name in seen:
            lines[name] = round(totals[name], 2)
    if "unclassified" in seen:
        lines["unclassified"] = round(totals["unclassified"], 2)
    return lines


def _statement_cash(
    db: Session,
    organization_id: uuid.UUID,
    scenario: str,
) -> tuple[dict[str, float], dict[str, dict[str, float]]]:
    balance, cash_flow = gl_balance_sheet_and_cash_flow_by_period(
        db, organization_id, scenario, roll_from_close=True
    )
    cash = {
        period: float(row["cash"])
        for period, row in balance.items()
        if row.get("cash") is not None
    }
    return cash, cash_flow


def _fetch_cash_rows(
    db: Session,
    organization_id: uuid.UUID,
    version: str,
) -> dict[str, list[dict[str, Any]]]:
    if not table_exists(db, "gl_actuals"):
        return {}
    resolved = resolve_compare_gl_version(version)
    result = db.execute(
        text(
            f"""
            select left(cast(period as text), 7) as period,
                   account_name, notes, amount
            from gl_actuals
            where organization_id = :org
              and lower(version) = lower(:version)
              and account_number = '1000'
              and {ONE_BOOK_SQL}
            """
        ),
        {"org": str(organization_id), "version": resolved},
    ).mappings()
    by_period: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for raw in result:
        period = to_period(str(raw["period"]))
        by_period[period].append(dict(raw))
    return by_period


def build_scenario_cash_walk(
    cash_rows: dict[str, list[dict[str, Any]]],
    statement_cash: dict[str, float],
    cash_flow: dict[str, dict[str, float]],
    allowed: set[str],
) -> dict[str, dict[str, float | None]]:
    """One scenario's walk. Ending cash is the statement cash balance."""
    periods = sorted(set(cash_rows) | set(statement_cash) | set(cash_flow))
    by_period: dict[str, dict[str, float | None]] = {}
    for period in periods:
        if period not in allowed:
            continue
        lines = walk_lines_from_cash_rows(cash_rows.get(period) or [])
        cfs = cash_flow.get(period) or {}
        ending = statement_cash.get(period)
        if ending is None and cfs.get("ending_cash") is not None:
            ending = float(cfs["ending_cash"])
        beginning = cfs.get("beginning_cash")
        if beginning is None:
            prior = prior_period(period)
            if prior in statement_cash:
                beginning = statement_cash[prior]
        row: dict[str, float | None] = dict(lines)
        if beginning is not None:
            row["beginning_cash"] = round(float(beginning), 2)
        if ending is not None:
            row["ending_cash"] = round(float(ending), 2)
        if any(value is not None for value in row.values()):
            by_period[period] = row
    return by_period


def build_cash_walk_data(
    db: Session,
    organization_id: uuid.UUID,
    *,
    start_period: str,
    end_period: str,
) -> dict[str, dict[str, dict[str, float | None]]]:
    """Cash walk by scenario. The lines and the cash balances come from the GL."""
    allowed = set(period_range(start_period, end_period))
    actual_allowed = set(period_range(f"{int(start_period[:4]) - 1}-01", end_period))
    scenarios: dict[str, dict[str, dict[str, float | None]]] = {}
    for scenario, prefix in (("Actual", "actual"), ("Forecast", "forecast"), ("Budget", "budget")):
        version = GL_VERSION_BY_SCENARIO[prefix]
        statement_cash, cash_flow = _statement_cash(db, organization_id, prefix)
        cash_rows = _fetch_cash_rows(db, organization_id, version)
        period_ok = actual_allowed if scenario == "Actual" else allowed
        by_period = build_scenario_cash_walk(cash_rows, statement_cash, cash_flow, period_ok)
        if by_period:
            scenarios[scenario] = by_period
    return scenarios
