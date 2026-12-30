"""Cash waterfall GL drilldown (click a bridge cell to see composition)."""

from __future__ import annotations

import re
import uuid
from collections.abc import Callable
from contextvars import ContextVar, Token
from datetime import date
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.services.dashboard.query_utils import _table_columns, table_exists, value_any
from app.services.dashboard.schemas import CashFlowDrilldownLine, CashFlowDrilldownResponse
from app.services.reporting.period_utils import combined_scenario_for_period, to_period
from app.services.reporting.validation_service import ValidationCheck, compare_values
from app.services.driver_forecast.common import month_range

CASH_DRILLDOWN_TYPES = frozenset(
    {
        "cash_collections",
        "payroll_cash_out",
        "commission_cash_out",
        "vendor_cash_out",
        "tax_cash_out",
        "interest_cash_out",
        "other_operating_cash_out",
        "capex",
        "financing",
    }
)

CASH_BALANCE_TYPES = frozenset({"beginning_cash", "ending_cash"})

_cash_count_note: ContextVar[Callable[[str], None] | None] = ContextVar(
    "cash_count_note", default=None
)


def bind_cash_count_note(fn: Callable[[str], None]) -> Token[Callable[[str], None] | None]:
    return _cash_count_note.set(fn)


def reset_cash_count_note(token: Token[Callable[[str], None] | None]) -> None:
    _cash_count_note.reset(token)


def note_freeze_step(message: str) -> None:
    """Tell the close screen which month is being counted. No-op outside a freeze."""
    fn = _cash_count_note.get()
    if fn is not None:
        fn(message)


def _month_title(period: str) -> str:
    key = to_period(period)
    year, month = int(key[:4]), int(key[5:7])
    return date(year, month, 1).strftime("%B %Y")


def _label(waterfall_type: str) -> str:
    return waterfall_type.replace("_", " ").title().replace("Arr", "ARR")


_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _month_predicate(columns: set[str], fields: tuple[str, ...]) -> str | None:
    """SQL for the first non-empty date among fields, compared as YYYY-MM."""
    present = [field for field in fields if field in columns and _IDENT.match(field)]
    if not present:
        return None
    expr = "''"
    for field in reversed(present):
        cast = f"cast({field} as text)"
        expr = (
            f"case when {field} is not null and trim({cast}) <> '' "
            f"then substr({cast}, 1, 7) else {expr} end"
        )
    return f"({expr}) = :period"


def _rows_for_month(
    session: Session,
    table: str,
    organization_id: uuid.UUID,
    period: str,
    fields: tuple[str, ...],
) -> list[dict]:
    """Rows for one month. A later cell reads the table again, so a new load is visible."""
    if not _IDENT.match(table) or not table_exists(session, table):
        return []
    predicate = _month_predicate(_table_columns(session, table), fields)
    if predicate is None:
        return []
    rows = session.execute(
        text(f'select * from "{table}" where organization_id = :oid and {predicate}'),
        {"oid": str(organization_id), "period": to_period(period)},
    ).mappings()
    return [dict(row) for row in rows]


def _walk_lines(
    session: Session,
    organization_id: uuid.UUID,
    *,
    period: str,
    source_scenario: str,
) -> dict[str, list[CashFlowDrilldownLine]]:
    """The GL accounts behind each cash walk line in one month. They add to the line."""
    from app.services.dashboard.waterfall_attribution_service import CASH_WALK_TYPES
    from app.services.reporting.cash_walk_gl import walk_accounts

    accounts = walk_accounts(session, organization_id, source_scenario, to_period(period))
    return {
        waterfall_type: [
            CashFlowDrilldownLine(
                account_number=account["account_number"] or None,
                account_name=account["account_name"],
                account_group=account["account_group"] or None,
                department=account["department"] or None,
                amount=account["amount"],
                source_table="gl_actuals",
                detail_type="gl",
            )
            for account in accounts[line]
        ]
        for waterfall_type, line, _sign in CASH_WALK_TYPES
        if waterfall_type in CASH_DRILLDOWN_TYPES and accounts.get(line)
    }


VENDOR_PAYMENTS_SUFFIX = "_vendor_payments"
CASH_LINE_NOTE = (
    "These are the GL accounts behind this line, shown as cash. An expense less the change in what is "
    "owed or prepaid is the cash that moved."
)


def _vendor_payment_lines(
    session: Session,
    organization_id: uuid.UUID,
    *,
    period: str,
    source_scenario: str,
) -> list[CashFlowDrilldownLine]:
    """Vendor cash is the payments made in the month (by payment date), one line per bill paid."""
    table = f"{source_scenario.lower()}{VENDOR_PAYMENTS_SUFFIX}"
    if not table_exists(session, table):
        return []
    lines: list[CashFlowDrilldownLine] = []
    for raw in _rows_for_month(
        session, table, organization_id, period, ("payment_date", "period")
    ):
        amount = value_any(raw, "amount")
        if amount == 0:
            continue
        late = int(value_any(raw, "days_past_due")) if raw.get("days_past_due") not in (None, "") else None
        bill = str(raw.get("bill_id") or raw.get("vendor_payment_id") or "").strip()
        details = [
            f"paid {str(raw.get('payment_date'))[:10]}" if raw.get("payment_date") else "",
            f"due {str(raw.get('due_date'))[:10]}" if raw.get("due_date") else "",
            f"{late} days late" if late else "",
            str(raw.get("payment_method") or ""),
        ]
        lines.append(
            CashFlowDrilldownLine(
                account_name=f"Bill {bill}" if raw.get("bill_id") else bill or "Vendor payment",
                account_group=str(raw.get("expense_category") or "") or None,
                vendor_name=str(raw.get("vendor_name") or raw.get("vendor_id") or "") or None,
                amount=-abs(amount),
                source_table=table,
                detail_type="payment",
                notes="; ".join(d for d in details if d) or None,
                days_past_due=late,
            )
        )
    return lines


def _late_payment_message(lines: list[CashFlowDrilldownLine], period: str) -> str | None:
    late = [line for line in lines if (line.days_past_due or 0) > 0]
    if not late:
        return None
    total = sum((abs(line.amount) for line in late), Decimal("0"))
    by_vendor: dict[str, Decimal] = {}
    for line in late:
        name = line.vendor_name or "Unknown vendor"
        by_vendor[name] = by_vendor.get(name, Decimal("0")) + abs(line.amount)
    vendors = ", ".join(name for name, _ in sorted(by_vendor.items(), key=lambda kv: -kv[1])[:3])
    worst = max(line.days_past_due or 0 for line in late)
    return (
        f"{len(late)} of {len(lines)} vendor payments in {period} were past due "
        f"(${total:,.0f}, up to {worst} days late): {vendors}."
    )


def cash_lines_for_month(
    session: Session,
    organization_id: uuid.UUID,
    *,
    period: str,
    source_scenario: str,
) -> dict[str, list[CashFlowDrilldownLine]]:
    """One ledger read for this month, then every cash line. Nothing is kept for a later month."""
    return _walk_lines(session, organization_id, period=period, source_scenario=source_scenario)


def cash_flow_drilldown_lines(
    session: Session,
    organization_id: uuid.UUID,
    *,
    period: str,
    source_scenario: str,
    waterfall_type: str,
) -> list[CashFlowDrilldownLine]:
    return _walk_lines(
        session, organization_id, period=period, source_scenario=source_scenario
    ).get(waterfall_type, [])


def cash_flow_gl_detail_counts(
    session: Session,
    organization_id: uuid.UUID,
    **params,
) -> dict[tuple[str, str, str], int]:
    start = to_period(params["start_period"])
    end = to_period(params["end_period"])
    scenario = params["scenario"]
    sy, sm = int(start[:4]), int(start[5:7])
    ey, em = int(end[:4]), int(end[5:7])
    counts: dict[tuple[str, str, str], int] = {}
    for period_date in month_range(date(sy, sm, 1), date(ey, em, 1)):
        period = period_date.strftime("%Y-%m")
        # Same close month the waterfall rows used. Without it, an unbound
        # request context classifies a forecast month as Actual and the
        # section looks empty.
        source_scenario = (
            combined_scenario_for_period(period, as_of_period=params.get("as_of_period"))
            if scenario == "Combined"
            else scenario
        )
        note_freeze_step(f"Counting {scenario} cash for {_month_title(period)}.")
        for waterfall_type, lines in cash_lines_for_month(
            session,
            organization_id,
            period=period,
            source_scenario=source_scenario,
        ).items():
            if lines:
                counts[(source_scenario, period, waterfall_type)] = len(lines)
    return counts


def cash_flow_drilldown(
    session: Session,
    organization_id: uuid.UUID,
    *,
    scenario: str,
    period: str,
    waterfall_type: str,
    expected_amount: Decimal | None = None,
) -> CashFlowDrilldownResponse:
    period_key = to_period(period)
    source_scenario = combined_scenario_for_period(period_key) if scenario == "Combined" else scenario

    if waterfall_type in CASH_BALANCE_TYPES:
        return CashFlowDrilldownResponse(
            organization_id=str(organization_id),
            scenario=scenario,
            source_scenario=source_scenario,
            period=period_key,
            waterfall_type=waterfall_type,
            line_item=_label(waterfall_type),
            lines=[],
            line_count=0,
            signed_total=Decimal("0"),
            expected_amount=expected_amount,
            drilldown_available=False,
            message="Beginning and ending cash are balance positions — select a movement line (collections, payroll, vendor, etc.) for GL detail.",
        )

    if waterfall_type not in CASH_DRILLDOWN_TYPES:
        return CashFlowDrilldownResponse(
            organization_id=str(organization_id),
            scenario=scenario,
            source_scenario=source_scenario,
            period=period_key,
            waterfall_type=waterfall_type,
            line_item=_label(waterfall_type),
            lines=[],
            line_count=0,
            signed_total=Decimal("0"),
            expected_amount=expected_amount,
            drilldown_available=False,
            message="No GL drilldown is defined for this cash bridge line.",
        )

    lines = cash_flow_drilldown_lines(
        session,
        organization_id,
        period=period_key,
        source_scenario=source_scenario,
        waterfall_type=waterfall_type,
    )
    source_tables = sorted({line.source_table for line in lines if line.source_table})
    signed_total = sum((line.amount for line in lines), Decimal("0"))

    validation: list[ValidationCheck] = []
    if expected_amount is not None and lines:
        validation.append(
            compare_values(
                scenario=source_scenario,
                period=period_key,
                validation_name="cash_cell_gl_lines_tie",
                expected_value=expected_amount,
                actual_value=signed_total,
                source_tables_used=source_tables or ["gl_actuals"],
            )
        )

    message: str | None = CASH_LINE_NOTE
    if not lines:
        message = "The GL has no entries behind this line for this month."
    elif waterfall_type == "vendor_cash_out":
        # The payment file only says which bills were late. It does not set the amount.
        late = _late_payment_message(
            _vendor_payment_lines(
                session, organization_id, period=period_key, source_scenario=source_scenario
            ),
            period_key,
        )
        if late:
            message = f"{CASH_LINE_NOTE} {late}"

    return CashFlowDrilldownResponse(
        organization_id=str(organization_id),
        scenario=scenario,
        source_scenario=source_scenario,
        period=period_key,
        waterfall_type=waterfall_type,
        line_item=_label(waterfall_type),
        lines=lines,
        line_count=len(lines),
        signed_total=signed_total,
        expected_amount=expected_amount,
        drilldown_available=bool(lines),
        message=message,
        validation=validation,
        source_tables=source_tables,
    )
