"""Explain a month whose GL cash walk does not reach ending cash.

The walk places every GL account on a line (``cash_walk_gl``). A gap is an account no
line places, or a month whose GL entries do not net to zero. It is never plugged into
Other operating.
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.services.dashboard.query_utils import table_exists
from app.services.reporting.account_maps import APPLY_LINES, load_account_maps
from app.services.reporting.gl_income_statement import classify_gl_line
from app.services.reporting.gl_one_book import ONE_BOOK_SQL
from app.services.warehouse.compile_schedules import (
    NONCASH_ACCOUNT_TOKENS,
    _dec,
    cash_costs,
    is_noncash_account_name,
    money,
)


def _close_walk(db: Session, organization_id: uuid.UUID, period: str) -> dict[str, float] | None:
    from app.services.reporting.cash_walk_gl import gl_cash_walk

    month = str(period or "")[:7]
    if len(month) != 7 or month[4] != "-":
        return None
    return gl_cash_walk(db, organization_id, "actual").get(month)


def bridge_residual_breakdown(
    db: Session,
    organization_id: uuid.UUID,
    period: str,
) -> dict[str, Any]:
    """The month's walk lines, what they miss ending cash by, and the accounts no line places."""
    from app.services.reporting.cash_walk_gl import UNMAPPED, walk_accounts, walk_gap

    month = str(period or "")[:7]
    walk = _close_walk(db, organization_id, month)
    gap = walk_gap(walk) if walk else None
    if walk is None or gap is None:
        return {
            "period": month,
            "bridge": None,
            "residual": None,
            "cash_true": {},
            "missing_cash_true": [],
            "unbucketed_gl": [],
            "how_to_clear": [],
        }

    unmapped = [
        {
            "account_number": account["account_number"],
            "account_group": account["account_group"],
            "account_name": account["account_name"],
            "amount": money(account["amount"]),
            "suggested_line": None,
        }
        for account in walk_accounts(db, organization_id, "actual", month).get(UNMAPPED, [])
    ]
    how: list[str] = []
    if unmapped:
        how.append("Map the accounts below. Until an account is mapped, its cash is not on any line of the cash walk.")
    unbalanced = round(gap - float(walk.get(UNMAPPED) or 0.0), 2)
    if abs(unbalanced) >= 0.005:
        how.append(
            f"The GL entries for this month do not net to zero. They are off by {money(_dec(unbalanced))}. "
            "Correct the GL load for this month. Do not plug Other operating."
        )
    if not how:
        how.append("The cash walk adds to ending cash. Nothing to clear.")
    return {
        "period": month,
        "bridge": {key: str(value) for key, value in walk.items()},
        "residual": money(_dec(gap)),
        "cash_true": {},
        "missing_cash_true": [],
        "unbucketed_gl": unmapped[:40],
        "how_to_clear": how,
    }


def _unbucketed_gl_rows(
    db: Session, organization_id: uuid.UUID, period: str
) -> list[dict[str, Any]]:
    if not table_exists(db, "gl_actuals"):
        return []
    maps = load_account_maps(db, organization_id)
    rows = db.execute(
        text(
            f"""
            select coalesce(account_number, '') as account_number,
                   coalesce(account_group, '') as account_group,
                   coalesce(account_name, '') as account_name,
                   sum(cast(amount as numeric)) as amount
            from gl_actuals
            where organization_id = :org
              and lower(version) = 'actual'
              and to_char(period, 'YYYY-MM') = :period
              and {ONE_BOOK_SQL}
            group by 1, 2, 3
            having abs(sum(cast(amount as numeric))) > 0.005
            order by abs(sum(cast(amount as numeric))) desc
            """
        ),
        {"org": str(organization_id), "period": period},
    ).mappings().all()

    classified = cash_costs(
        [(str(r["account_group"]), str(r["account_name"]), r["amount"]) for r in rows],
        account_maps=maps,
        account_numbers=[str(r["account_number"]) for r in rows],
    )
    # Rebuild per-row classification the same way cash_costs does for listing.
    out: list[dict[str, Any]] = []
    for raw in rows:
        account = str(raw["account_number"] or "").strip()
        group = str(raw["account_group"] or "")
        name = str(raw["account_name"] or "")
        amount = _dec(raw["amount"])
        mapped = maps.get(account, "").strip().lower() if account else ""
        bucket = _row_bucket(mapped, group, name)
        if bucket:
            continue
        # Non-cash P&L (D&A, SBC, …) is not a cash-bridge mapping gap.
        if is_noncash_account_name(name):
            continue
        # Skip pure BS / revenue / cash spine noise from the residual helper list.
        # Accrued / other liabilities / deferred commissions are BS rollforward
        # accounts, not cash-bridge buckets — mapping them to other_operating
        # would invent cash outflows and break a footed bridge.
        kind = group.strip().lower()
        if kind in {
            "revenue",
            "cash",
            "ar",
            "ap",
            "equity",
            "deferred revenue",
            "pp&e",
            "current assets",
            "other liabilities",
            "other assets",
            "deferred commissions",
            "debt",
            "fixed assets",
            "property and equipment",
        }:
            continue
        out.append(
            {
                "account_number": account,
                "account_group": group,
                "account_name": name,
                "amount": money(amount),
                "suggested_line": _suggest_bridge_line(group, name),
            }
        )
    _ = classified  # retained for future parity checks
    return out


def _row_bucket(mapped: str, group: str, name: str) -> str | None:
    if mapped in {
        "payroll",
        "commission",
        "vendor",
        "interest",
        "tax",
        "other_operating",
        "exclude",
        "revenue",
    }:
        return mapped
    kind = str(group or "").strip().lower()
    label = str(name or "").strip().lower()
    if "commission" in label:
        return "commission"
    if kind == "labor" or (kind == "cogs" and "labor" in label):
        return "payroll"
    if kind == "interest":
        return "interest"
    if kind == "taxes":
        return "tax"
    if kind in {
        "marketing expense",
        "technology expense",
        "g&a expense",
        "sales expense",
        "r&d expense",
        "research and development",
        "rd expense",
    } or (kind == "cogs" and "labor" not in label):
        return "vendor"
    return None


def _suggest_bridge_line(group: str, name: str) -> str | None:
    return _row_bucket("", group, name)


# Back-compat alias — prefer NONCASH_ACCOUNT_TOKENS / is_noncash_account_name.
_NONCASH_TOKENS = NONCASH_ACCOUNT_TOKENS


def _is_noncash(name: str) -> bool:
    return is_noncash_account_name(name)


def read_bridge_residual(
    db: Session, organization_id: uuid.UUID, period: str
) -> Decimal | None:
    """Ending cash less the GL cash walk for the month, or None when the month has no walk."""
    from app.services.reporting.cash_walk_gl import walk_gap

    walk = _close_walk(db, organization_id, period)
    gap = walk_gap(walk) if walk else None
    return None if gap is None else _dec(gap)


def cash_bridge_mapping_candidates(
    db: Session,
    organization_id: uuid.UUID,
    period: str,
    *,
    residual: Decimal | None = None,
) -> list[dict[str, Any]]:
    """GL accounts to open in Mapping when named cash lines miss ending cash.

    Statement classification can be complete while the cash bridge still fails.
    ERPs hand unbalanced books — Mapping must still surface review items.
    """
    month = str(period or "")[:7]
    if len(month) != 7 or month[4] != "-" or not table_exists(db, "gl_actuals"):
        return []
    if residual is None:
        residual = read_bridge_residual(db, organization_id, month)
    if residual is None or abs(residual) < Decimal("0.005"):
        return []

    maps = load_account_maps(db, organization_id)
    rows = db.execute(
        text(
            f"""
            select coalesce(account_number, '') as account_number,
                   coalesce(account_name, '') as account_name,
                   coalesce(account_group, '') as account_group,
                   coalesce(expense_type, '') as expense_type,
                   coalesce(statement, '') as statement,
                   coalesce(statement_category, '') as statement_category,
                   coalesce(category, '') as category,
                   coalesce(department, '') as department,
                   sum(cast(amount as numeric)) as amount
            from gl_actuals
            where organization_id = :org
              and lower(version) = 'actual'
              and to_char(period, 'YYYY-MM') = :period
              and {ONE_BOOK_SQL}
            group by 1, 2, 3, 4, 5, 6, 7, 8
            having abs(sum(cast(amount as numeric))) > 0.005
            """
        ),
        {"org": str(organization_id), "period": month},
    ).mappings().all()

    out: list[dict[str, Any]] = []
    for raw in rows:
        account = str(raw["account_number"] or "").strip()
        if not account:
            continue
        saved = (maps.get(account) or "").strip().lower()
        # A map is for the account, not for one month. A later load must not ask again.
        if saved in APPLY_LINES:
            continue
        # The file already places this account on a statement line. Do not ask again.
        placed = classify_gl_line(
            {
                "statement": raw.get("statement"),
                "statement_category": raw.get("statement_category"),
                "category": raw.get("category"),
                "account_group": raw.get("account_group"),
                "expense_type": raw.get("expense_type"),
                "department": raw.get("department"),
                "account_name": raw.get("account_name"),
            }
        )
        if placed not in (None, "", "unmapped"):
            continue
        name = str(raw["account_name"] or "")
        group = str(raw["account_group"] or "")
        expense = str(raw["expense_type"] or "")
        statement = str(raw["statement"] or "")
        amount = _dec(raw["amount"])
        blob = f"{name} {group} {expense}".lower()
        heuristic = _row_bucket("", group, name)
        hint: str | None = None
        reason: str | None = None
        if is_noncash_account_name(name) and heuristic in {
            "vendor",
            "payroll",
            "commission",
        }:
            # Still surface so owners can confirm exclude if a stale map put
            # non-cash into a cash bucket; cash_costs already skips these.
            hint, reason = "exclude", "noncash_in_cash_bucket"
        elif "balance" in statement.lower():
            # Accrued / lease / other liabilities are BS rollforward accounts.
            # Mapping them into a cash-bridge bucket invents cash and breaks a
            # footed bridge — never open them here.
            continue
        elif heuristic in {"vendor", "payroll", "commission"}:
            # Already on the cash spine (AP RF / labor heuristics). Opening them
            # as other_operating for a residual band sweeps CoR/marketing and
            # invents double-counted cash — never hint other_operating here.
            continue
        elif "other" in blob and "income" in statement.lower():
            hint, reason = "other_operating", "other_pnl"
        if not hint:
            continue
        out.append(
            {
                "account_id": account,
                "account_number": account,
                "name": name or account,
                "amount": float(amount),
                "statement_hint": hint,
                "status": "open",
                "reason": reason,
                "cash_bridge_residual": money(residual),
            }
        )

    # When residual is open but the heuristic flood found nothing to map,
    # surface truly unbucketed GL rows (not CoR already in vendor purchases).
    if not out:
        for row in _unbucketed_gl_rows(db, organization_id, month)[:25]:
            suggested = row.get("suggested_line")
            if not suggested or suggested in {"vendor", "payroll", "commission"}:
                continue
            out.append(
                {
                    "account_id": row["account_number"],
                    "account_number": row["account_number"],
                    "name": row.get("account_name") or row["account_number"],
                    "amount": float(_dec(row.get("amount"))),
                    "statement_hint": suggested,
                    "status": "open",
                    "reason": "unbucketed_gl",
                    "cash_bridge_residual": money(residual),
                }
            )

    out.sort(key=lambda row: abs(float(row.get("amount") or 0)), reverse=True)
    return out[:25]
