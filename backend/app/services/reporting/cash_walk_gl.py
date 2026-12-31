"""Cash walk from the GL — the only source of a cash walk line.

Every entry that moves cash has another side: the customer balance, the payable, the
payroll expense, the asset. In a month whose entries balance, the change in cash is the
opposite of everything posted to the other accounts. So each account is placed on one
walk line, and the lines add to the change in cash on the balance sheet.

  * Non-cash entries cancel inside a line: depreciation against PP&E is CapEx, deferred
    commissions against their amortization is commissions, and stock comp against its APIC
    credit is other operating, so it is never shown as payroll paid.
  * An account sits in the group the balance sheet and cash flow statement already use.
    An other-liability account that names no payee is other operating. Equity is financing,
    so financing here is financing on the cash flow statement.
  * Beginning and ending cash are the statement balances.
  * An account no rule places is ``unmapped``. It is reported as the walk's gap, and never
    added to another line.

The stored cash-flow bridge tables, payroll register, payout, vendor-payment and invoice
files do not fill a walk line.

Sign rule: GL amounts are debit-positive. Collections and financing are cash in. The other
lines are cash out, so a negative amount on them is cash that came in.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from decimal import Decimal
from typing import Any, Iterable

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.services.dashboard.query_utils import table_exists
from app.services.reporting.gl_balance_sheet import (
    NON_CASH_DEPARTMENT,
    OPENING_SOURCE,
    classify_bs_line,
    gl_balance_sheet_and_cash_flow_by_period,
)
from app.services.reporting.gl_income_statement import (
    GL_VERSION_BY_SCENARIO,
    LINE_BY_CATEGORY,
    classify_gl_line,
)
from app.services.reporting.gl_one_book import ONE_BOOK_SQL
from app.services.workforce.gl_payroll import COMMISSION_TYPES, PAYROLL_TYPES

INFLOW_LINES = ("collections", "financing")
OUTFLOW_LINES = ("payroll", "commission", "vendor", "tax", "interest", "other_operating", "capex")
WALK_LINES = ("collections", *OUTFLOW_LINES, "financing")
UNMAPPED = "unmapped"

CENT = Decimal("0.01")

STOCK_COMP_TYPES = frozenset({"stock-based compensation", "stock based compensation", "stock compensation"})

LINE_BY_BS_LINE = {
    "accounts_receivable": "collections",
    "deferred_revenue": "collections",
    "deferred_commissions_current": "commission",
    "deferred_commissions_noncurrent": "commission",
    "property_and_equipment_net": "capex",
    "accumulated_depreciation": "capex",
    "prepaids_and_other_current_assets": "vendor",
    "accounts_payable": "vendor",
    "debt": "financing",
    "paid_in_capital": "financing",
}

# Other assets and other liabilities hold several payees. The account name says which one.
# Order matters: "Accrued Payroll Taxes" is payroll, and "Accrued Interest" is interest.
OTHER_BALANCE_TOKENS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("commission", ("commission",)),
    ("payroll", ("payroll", "wage", "salar", "bonus", "vacation", "pto", "benefit", "401")),
    ("tax", ("tax",)),
    ("interest", ("interest",)),
    ("vendor", ("lease", "rent", "accrued", "accrual", "deposit")),
)


def _norm(value: Any) -> str:
    return str(value or "").strip().lower()


def _expense_line(row: dict[str, Any]) -> str | None:
    line = classify_gl_line(row)
    if line is None:
        return None
    by_statement = {"revenue": "collections", "interest": "interest", "tax": "tax", "da": "capex"}.get(line)
    if by_statement:
        return by_statement
    expense = _norm(row.get("expense_type"))
    name = _norm(row.get("account_name"))
    if "bad debt" in expense or "bad debt" in name:
        return "collections"
    if expense in COMMISSION_TYPES:
        return "commission"
    if expense in PAYROLL_TYPES:
        return "payroll"
    if line == "other" or expense in STOCK_COMP_TYPES:
        return "other_operating"
    if line == "unmapped":
        # An operating expense in a department the P&L cannot place is still a payment to a vendor.
        category = _norm(row.get("statement_category")) or _norm(row.get("category")) or _norm(row.get("statement"))
        if LINE_BY_CATEGORY.get(category) != "opex":
            return UNMAPPED
    return "vendor"


def walk_line(row: dict[str, Any]) -> str | None:
    """Walk line for one GL row. ``None`` for cash itself and for an account mapped to exclude."""
    if "balance" not in _norm(row.get("statement")):
        return _expense_line(row)
    bs_line = classify_bs_line(row)
    if bs_line is None or bs_line == "cash":
        return None
    if bs_line in LINE_BY_BS_LINE:
        return LINE_BY_BS_LINE[bs_line]
    if bs_line == "apic_stock_compensation":
        # The statement counts the tagged credit as non-cash. Any other entry here is equity.
        return "other_operating" if _norm(row.get("department")) == NON_CASH_DEPARTMENT else "financing"
    if bs_line not in ("other_assets", "other_liabilities"):
        return UNMAPPED
    if row.get("names_commission"):
        return "commission"
    name = _norm(row.get("account_name"))
    for line, tokens in OTHER_BALANCE_TOKENS:
        if any(token in name for token in tokens):
            return line
    return "other_operating"


def signed_cash(row: dict[str, Any]) -> Decimal:
    """Cash effect of one row. A debit to the other account is cash out."""
    return -Decimal(str(row.get("amount") or 0))


def _cents(value: Decimal) -> float:
    return float(value.quantize(CENT))


def walk_lines_by_period(rows: Iterable[dict[str, Any]]) -> dict[str, dict[str, float]]:
    """Every walk line for every month with activity, outflows shown positive."""
    totals: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    for row in rows:
        period = str(row.get("period") or "")[:7]
        line = walk_line(row)
        if not period or line is None:
            continue
        totals[period][line] += signed_cash(row)
    out: dict[str, dict[str, float]] = {}
    for period, lines in totals.items():
        month = {name: _cents(-lines[name] if name in OUTFLOW_LINES else lines[name]) for name in WALK_LINES}
        if lines.get(UNMAPPED):
            month[UNMAPPED] = _cents(lines[UNMAPPED])
        out[period] = month
    return out


def walk_net(row: dict[str, Any]) -> float:
    """Change in cash the walk lines add to. An unmapped account is not in it."""
    cash_in = sum(float(row.get(name) or 0.0) for name in INFLOW_LINES)
    cash_out = sum(float(row.get(name) or 0.0) for name in OUTFLOW_LINES)
    return round(cash_in - cash_out, 2)


def walk_gap(row: dict[str, Any]) -> float | None:
    """Ending cash less what the walk reaches. ``None`` when a cash balance is missing."""
    if row.get("beginning_cash") is None or row.get("ending_cash") is None:
        return None
    return round(float(row["ending_cash"]) - float(row["beginning_cash"]) - walk_net(row), 2)


def fetch_walk_rows(
    db: Session,
    organization_id: uuid.UUID,
    scenario: str,
    *,
    period: str | None = None,
) -> list[dict[str, Any]]:
    """GL activity by account for one ledger, opening balances left out.

    An accrued liability holds many payees on one account, so the entry's own description
    says when it is a commission owed.
    """
    from app.api.deps.request_context import resolve_compare_gl_version
    from app.services.reporting.account_maps import load_account_maps, stamp_account_maps
    from app.services.reporting.read_cache import cached_read

    version = resolve_compare_gl_version(GL_VERSION_BY_SCENARIO[scenario.lower()])
    month = str(period)[:7] if period else None

    def load() -> list[dict[str, Any]]:
        if not table_exists(db, "gl_actuals"):
            return []
        month_sql = "and to_char(period, 'YYYY-MM') = :month" if month else ""
        params = {"org": str(organization_id), "version": version, "opening": OPENING_SOURCE}
        if month:
            params["month"] = month
        result = db.execute(
            text(
                f"""
                select to_char(period, 'YYYY-MM') as period, statement, statement_category, category,
                       account_group, expense_type, account_number, account_name, department,
                       (lower(coalesce(notes, '')) like '%commission%') as names_commission,
                       sum(amount) as amount
                from gl_actuals
                where organization_id = :org and lower(version) = lower(:version)
                  and lower(trim(coalesce(source_system, ''))) <> :opening
                  {month_sql}
                  and {ONE_BOOK_SQL}
                group by 1, 2, 3, 4, 5, 6, 7, 8, 9, 10
                """
            ),
            params,
        )
        rows = [dict(row) for row in result.mappings()]
        stamp_account_maps(rows, load_account_maps(db, organization_id))
        return rows

    return cached_read(("cash_walk", str(organization_id), version.lower(), month), load)


def gl_cash_walk(
    db: Session, organization_id: uuid.UUID, scenario: str, *, as_of: str | None = None
) -> dict[str, dict[str, float]]:
    """Monthly cash walk for ``actual`` / ``budget`` / ``forecast``.

    A month is here when the cash flow statement has it, so the walk and the statement
    cover the same months and share the same beginning and ending cash. ``as_of`` is the month being closed.
    """
    _, cash_flow = gl_balance_sheet_and_cash_flow_by_period(
        db, organization_id, scenario.lower(), roll_from_close=True, as_of=as_of
    )
    lines = walk_lines_by_period(fetch_walk_rows(db, organization_id, scenario))
    out: dict[str, dict[str, float]] = {}
    for period, statement in sorted(cash_flow.items()):
        month = lines.get(period)
        if month is None:
            continue
        out[period] = {
            "beginning_cash": round(float(statement["beginning_cash"]), 2),
            **month,
            "ending_cash": round(float(statement["ending_cash"]), 2),
        }
    return out


def walk_accounts(
    db: Session,
    organization_id: uuid.UUID,
    scenario: str,
    period: str,
) -> dict[str, list[dict[str, Any]]]:
    """The accounts behind each walk line in one month, as signed cash. They add to the line."""
    grouped: dict[str, dict[tuple[str, str, str, str], Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    for row in fetch_walk_rows(db, organization_id, scenario, period=period):
        line = walk_line(row)
        if line is None:
            continue
        key = (
            str(row.get("account_number") or ""),
            str(row.get("account_name") or ""),
            str(row.get("account_group") or ""),
            str(row.get("department") or ""),
        )
        grouped[line][key] += signed_cash(row)
    return {
        line: [
            {
                "account_number": number,
                "account_name": name,
                "account_group": group,
                "department": department,
                "amount": amount.quantize(CENT),
            }
            for (number, name, group, department), amount in sorted(accounts.items())
            if amount.quantize(CENT)
        ]
        for line, accounts in grouped.items()
    }
