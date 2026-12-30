"""The records behind one number.

An actual month opens to the ledger: the accounts on the line, the vendors on an
account when a vendor is stored, and the journal lines when that list is short
enough to read. A long journal is a count that ties to the account, and the
lines are a further step. A forecast month has no journal. Its bookings are the
opportunities. Closed deals explain bookings. They sit beside recognized
revenue and are not added into it. Each waterfall line opens to its
opportunities, in every month. An open month adds the estimate that has no
opportunity yet, so the list adds to the line.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from decimal import Decimal, InvalidOperation

from app.services.dashboard.query_utils import (
    _forecast_version_predicates,
    _table_columns,
    fetch_table_rows,
    table_exists,
)
from app.services.mrr.bucket_columns import CUSTOMER_SUCCESS_LINES, NEW_BUSINESS_LINES
from app.services.reporting.gl_one_book import ONE_BOOK_SQL
from app.services.reporting.gl_balance_sheet import (
    OPENING_SOURCE,
    build_balance_sheet_and_cash_flow,
    classify_bs_line,
)
from app.services.reporting.gl_income_statement import (
    classify_gl_line,
    is_implementation_revenue,
    is_services_revenue,
)
from app.services.reporting.gl_income_statement import _norm
from app.services.reporting.period_utils import to_period
from app.services.reporting.pipeline_deals import DEAL_TYPES, _deal, _deal_period, is_estimate_line

JE_READABLE = 25
JE_PAGE = 100
DEAL_PAGE = 100
REVENUE_LINES = {"sub_rev", "rec_svc_rev", "impl_rev"}
COST_LINES = {"cogs", "sm", "rd", "ga"}
# Depreciation and interest are posted expenses, same as the cost lines.
BELOW_EBITDA = {"da", "interest"}
# Board balance sheet leaves. Totals are computed and are not a grain.
# Accumulated depreciation is part of PP&E. Equity journals are the capital accounts;
# net income is carried from the income statement.
BS_GRAIN_BY_LINE = {
    "cash": "cash",
    "accounts_receivable": "ar",
    "prepaids_and_other_current_assets": "prepaids",
    "deferred_commissions_current": "deferred_commissions_current",
    "property_and_equipment_net": "ppe",
    "accumulated_depreciation": "ppe",
    "deferred_commissions_noncurrent": "deferred_commissions_noncurrent",
    "accounts_payable": "ap",
    "deferred_revenue": "deferred_rev",
    "debt": "debt",
    "paid_in_capital": "equity",
    "apic_stock_compensation": "equity",
    "retained_earnings_account": "equity",
}
BS_GRAINS = set(BS_GRAIN_BY_LINE.values())
# The statement shows these as the opposite of the stored debit-positive amount.
CREDIT_GRAINS = {"ap", "deferred_rev", "debt", "equity"}
LEDGER_LINES = COST_LINES | BELOW_EBITDA | BS_GRAINS
REDUCING = {"Contraction", "Churn"}
# One customer movement belongs to one waterfall row. The row is the column the
# amount is already stored on, not the first-year bucket.
LINE_SIGN = {line: sign for line, _column, sign, _label in NEW_BUSINESS_LINES}
LINE_SIGN.update({line: sign for line, _column, sign in CUSTOMER_SUCCESS_LINES})
LINE_LABEL = {line: label for line, _column, _sign, label in NEW_BUSINESS_LINES}
LINE_LABEL.update({
    "expansion": "Expansion",
    "contraction": "Contraction",
    "churn": "Churn",
    "reactivation": "Reactivation",
})
LINE_ORDER = {line: index for index, line in enumerate(LINE_SIGN)}
MOVEMENT_LINES = {
    "New Business": ("new_logo",),
    "Expansion": ("expansion", "first_year_expansion"),
    "Reactivation": ("reactivation", "winback"),
    "Contraction": ("contraction", "first_year_contraction"),
    "Churn": ("churn", "no_start"),
}
EVENT_KEYS = {
    "New Business": "arr_nb",
    "Expansion": "arr_exp",
    "Reactivation": "arr_react",
    "Contraction": "arr_cont",
    "Churn": "arr_churn",
}
MOVEMENT_LABEL = {
    "New Business": "new business",
    "Expansion": "expansion",
    "Reactivation": "reactivation",
    "Contraction": "contraction",
    "Churn": "churn",
}
GROUP_FIELDS = (
    "account_number",
    "account_name",
    "statement",
    "statement_category",
    "category",
    "account_group",
    "department",
    "expense_type",
)


def build_source_trace(
    db: Session,
    organization_id: uuid.UUID,
    *,
    period: str,
    close: str,
    grain: str,
    account_number: str = "",
    account_name: str = "",
    department: str = "",
    include_entries: bool = False,
    offset: int = 0,
    deal_type: str = "",
    deal_offset: int = 0,
) -> dict[str, Any]:
    """One number, the month it belongs to, and the records that add up to it."""
    period = to_period(period)
    close = to_period(close)
    grain = (grain or "account").strip() or "account"
    number = str(account_number or "").strip()
    name = str(account_name or "").strip()
    dept = str(department or "").strip()
    movement = deal_type.strip()
    if movement not in DEAL_TYPES:
        movement = ""
    forecast = period > close
    if movement or grain == "opportunities" or (forecast and grain in REVENUE_LINES | {"revenue"}):
        return _opportunity_trace(
            db, organization_id, period, grain, forecast=forecast, movement=movement, offset=deal_offset
        )
    if forecast and grain in LEDGER_LINES:
        return _empty(
            period,
            grain,
            forecast=True,
            note="This month has not closed, so there is no ledger for this line. The forecast amount is the engine's build, not a list of journal entries.",
        )
    if forecast and grain == "account":
        return _forecast_account_trace(db, organization_id, period, number, name, dept)
    deals = _load_deals(db, organization_id, period, closed=not forecast)
    # A balance sheet line is the balance through the month, so its journals run through that month.
    through = grain in BS_GRAINS
    groups = _account_groups(db, organization_id, period, through=through)
    matched = [row for row in groups if _keeps(row, grain, number, name) and _same_department(row, dept)]
    accounts = _merge(matched)
    carried = None
    if grain == "equity" and not number and not name:
        carried = _carried_earnings(db, organization_id, period, sum(row["amount"] for row in accounts))
        if carried is not None:
            accounts.append(
                {
                    "number": "",
                    "name": "Net income, from the income statement",
                    "amount": carried,
                    "count": 0,
                    "revenue": False,
                    "credit": False,
                    "ledger": False,
                }
            )
    revenue_account = bool(accounts) and all(row["revenue"] for row in accounts)
    show_bookings = grain in REVENUE_LINES | {"revenue", "opportunities"} or (grain == "account" and revenue_account)
    vendors = None
    entries = None
    entry_count = 0
    if len(accounts) == 1 and accounts[0].get("ledger", True):
        only = dict(accounts[0])
        if dept:
            only["department"] = dept
        entry_count = only["count"]
        signed = bool(only["revenue"] or only.get("credit"))
        vendors = _vendors(db, organization_id, period, only, revenue=signed, through=through)
        if include_entries or entry_count <= JE_READABLE:
            entries = _entries(
                db,
                organization_id,
                period,
                only,
                revenue=signed,
                through=through,
                offset=offset if include_entries else 0,
                limit=JE_PAGE if include_entries else JE_READABLE,
            )
    note = _account_note(accounts, entries, entry_count)
    if grain == "equity" and not number and not name and carried is not None:
        note = (
            "The accounts are the equity journal entries through this month. "
            "Net income is carried from the income statement."
        )
    return {
        "period": period,
        "forecast": False,
        "grain": grain,
        "note": note,
        "accounts": accounts or None,
        "account_total": round(sum(row["amount"] for row in accounts), 2) if accounts else None,
        "vendors": vendors,
        "vendor_note": "These vendors total the account." if vendors else "",
        "entries": entries,
        "entry_count": entry_count if len(accounts) == 1 else sum(row["count"] for row in accounts),
        "entries_available": len(accounts) == 1 and entry_count > JE_READABLE,
        "entry_offset": offset if include_entries else 0,
        "bookings": _bookings(deals, forecast=False, aside=True) if show_bookings else None,
    }


def _opportunity_trace(
    db: Session,
    organization_id: uuid.UUID,
    period: str,
    grain: str,
    *,
    forecast: bool,
    movement: str,
    offset: int,
) -> dict[str, Any]:
    if movement in MOVEMENT_LINES and not forecast:
        customers = _load_movement_pieces(db, organization_id, period, movement, forecast=False)
        if customers is not None:
            return _customer_change_trace(db, organization_id, period, grain, movement, customers, offset)
    deals = _load_deals(db, organization_id, period, closed=not forecast)
    if movement:
        deals = [deal for deal in deals if deal.get("type") == movement]
    aside = grain in REVENUE_LINES or grain == "revenue"
    body = _empty(period, grain, forecast=forecast, note="")
    body["bookings"] = _bookings(deals, forecast=forecast, aside=aside and not forecast, movement=movement, offset=offset)
    if forecast and movement:
        _add_remaining(body["bookings"], movement, _forecast_event_total(db, organization_id, period, movement))
    body["note"] = body["bookings"]["note"]
    if forecast and not movement and grain in REVENUE_LINES | {"revenue"}:
        body["note"] = (
            "This month has not closed, so there is no ledger. "
            "Bookings in the forecast are the opportunities below. They are not recognized revenue."
        )
        body["bookings"]["note"] = body["note"]
    return body


def _customer_change_trace(
    db: Session,
    organization_id: uuid.UUID,
    period: str,
    grain: str,
    movement: str,
    customers: list[dict[str, Any]],
    offset: int,
) -> dict[str, Any]:
    """A closed ARR line opens to the customers whose contracts changed, with the CRM check beside each."""
    label = MOVEMENT_LABEL[movement]
    body = _empty(period, grain, forecast=False, note="")
    body["bookings"] = _bookings(
        [{**row, "stage": row.get("check") or ""} for row in customers],
        forecast=False, aside=False, movement=movement, offset=offset,
    )
    note = f"No customer had a {label} this month."
    if customers:
        note = f"Each customer's contract change in the month. They add to the {label} line."
        if len(customers) > DEAL_PAGE:
            note += f" {len(customers)} customers. The total includes every one."
    extra = _crm_without_change(db, organization_id, period, movement)
    if extra:
        listed = ", ".join(f"{deal['customer']} ${abs(deal['arr']):,.0f}" for deal in extra[:5])
        more = f" and {len(extra) - 5} more" if len(extra) > 5 else ""
        note += f" The CRM also has a {label} with no contract change, not counted here: {listed}{more}."
    body["bookings"].update(note=note, stage_label="CRM check")
    body["note"] = note
    return body


def _crm_without_change(db: Session, organization_id: uuid.UUID, period: str, movement: str) -> list[dict[str, Any]]:
    """CRM deals of this kind for customers whose contracts did not change in the month."""
    changed = {
        str(row[0] or "")
        for row in db.execute(
            text(
                "select customer_id from actual_customer_arr_history where organization_id = :org "
                "and substr(cast(period as text), 1, 7) = :period and coalesce(waterfall_line, '') <> ''"
            ),
            {"org": str(organization_id), "period": period},
        )
    }
    out = []
    for raw in fetch_table_rows(db, "actual_opportunities", organization_id):
        if _deal_period(raw) != period or raw.get("opportunity_type") != movement or is_estimate_line(raw):
            continue
        deal = _deal(raw, closed=True)
        if str(raw.get("customer_id") or "") in changed or (movement not in REDUCING and deal.get("outcome") == "lost"):
            continue
        out.append(deal)
    return sorted(out, key=lambda deal: -abs(deal["arr"]))


def _forecast_event_total(db: Session, organization_id: uuid.UUID, period: str, movement: str) -> float | None:
    """The event's amount on the forecast ARR waterfall. None when that waterfall is not loaded."""
    from app.services.reporting.three_statement_payload import _aggregate_mrr_by_period

    if not table_exists(db, "forecast_mrr_waterfall"):
        return None
    month = _aggregate_mrr_by_period(fetch_table_rows(db, "forecast_mrr_waterfall", organization_id)).get(period) or {}
    value = month.get(EVENT_KEYS[movement])
    return None if value is None else abs(float(value))


def _add_remaining(bookings: dict[str, Any], movement: str, total: float | None) -> None:
    """The part of the forecast with no opportunity yet, listed under the opportunities so they add to the line."""
    named = abs(float(bookings["total"] or 0.0))
    if total is None or abs(total - named) < 1:
        return
    sign = -1 if movement in REDUCING else 1
    remaining = round(total - named, 2)
    if bookings["deal_offset"] + len(bookings["deals"]) >= bookings["deal_count"]:
        bookings["deals"] = [
            *bookings["deals"],
            {
                "id": "",
                "customer": "Estimated, no opportunity yet",
                "type": movement,
                "stage": "Estimate",
                "owner": "",
                "amount": sign * remaining,
                "arr": abs(remaining),
                "probability": None,
            },
        ]
    bookings["loaded"] = True
    bookings["total"] = round(sign * total, 2)
    bookings["note"] = (
        f"This month has not closed. The {MOVEMENT_LABEL[movement]} opportunities are ${named:,.0f} weighted. "
        f"The estimate with no opportunity yet is ${remaining:,.0f}."
    )


def _load_movement_pieces(
    db: Session,
    organization_id: uuid.UUID,
    period: str,
    movement: str,
    *,
    forecast: bool,
) -> list[dict[str, Any]] | None:
    """The movements counted on this waterfall line. None when the lines are not loaded."""
    table = "forecast_customer_arr_history" if forecast else "actual_customer_arr_history"
    if not table_exists(db, table):
        return None
    columns = _table_columns(db, table)
    if "waterfall_line" not in columns or "movement_arr" not in columns or "period" not in columns:
        return None
    if not _buckets_classified(db, table, organization_id, columns):
        return None
    # Org may be classified from earlier months while this close month still lacks
    # customer history. Treat that as missing so opportunities can fill the drill-down.
    period_params: dict[str, Any] = {"org": str(organization_id), "period": period}
    period_where = [
        "organization_id = :org",
        "substr(cast(period as text), 1, 7) = :period",
    ]
    period_where.extend(
        _history_version_clauses(db, table, organization_id, columns, forecast=forecast, params=period_params)
    )
    period_has_rows = db.execute(
        text(f"select 1 from {table} where {' and '.join(period_where)} limit 1"),
        period_params,
    ).first()
    if period_has_rows is None:
        return None

    wanted = MOVEMENT_LINES[movement]
    placeholders = ", ".join(f":line{index}" for index in range(len(wanted)))
    params: dict[str, Any] = {
        "org": str(organization_id),
        "period": period,
        **{f"line{index}": line for index, line in enumerate(wanted)},
    }
    where = [
        "organization_id = :org",
        "substr(cast(period as text), 1, 7) = :period",
        f"waterfall_line in ({placeholders})",
    ]
    where.extend(_history_version_clauses(db, table, organization_id, columns, forecast=forecast, params=params))
    present = [
        name
        for name in (
            "customer_id",
            "customer_name",
            "movement_type",
            "waterfall_line",
            "movement_arr",
            "opportunity_id",
            "note",
        )
        if name in columns
    ]
    rows = db.execute(
        text(f"select {', '.join(present)} from {table} where {' and '.join(where)}"),
        params,
    ).mappings()
    pieces = []
    for raw in rows:
        line = str(raw.get("waterfall_line") or "")
        sign = LINE_SIGN.get(line)
        if sign is None:
            continue
        amount = round(float(_absolute(raw.get("movement_arr")) * sign), 2)
        pieces.append({
            "id": str(raw.get("opportunity_id") or raw.get("customer_id") or ""),
            "customer": str(raw.get("customer_name") or raw.get("customer_id") or ""),
            "type": LINE_LABEL[line],
            "stage": str(raw.get("movement_type") or ""),
            "check": str(raw.get("note") or ""),
            "owner": "",
            "amount": amount,
            "arr": abs(amount),
            "probability": None,
            "_line": line,
        })
    pieces.sort(key=lambda piece: (LINE_ORDER[piece["_line"]], -abs(piece["amount"]), piece["customer"], piece["id"]))
    for piece in pieces:
        del piece["_line"]
    return pieces


def _buckets_classified(db: Session, table: str, organization_id: uuid.UUID, columns: set[str]) -> bool:
    wanted = tuple(LINE_SIGN)
    placeholders = ", ".join(f":line{index}" for index in range(len(wanted)))
    params: dict[str, Any] = {"org": str(organization_id), **{f"line{index}": line for index, line in enumerate(wanted)}}
    where = ["organization_id = :org", f"waterfall_line in ({placeholders})"]
    where.extend(_history_version_clauses(db, table, organization_id, columns, forecast=table.startswith("forecast_"), params=params))
    found = db.execute(
        text(f"select 1 from {table} where {' and '.join(where)} limit 1"),
        params,
    ).first()
    return found is not None


def _history_version_clauses(
    db: Session,
    table: str,
    organization_id: uuid.UUID,
    columns: set[str],
    *,
    forecast: bool,
    params: dict[str, Any],
) -> list[str]:
    if not forecast:
        if "version" not in columns:
            return []
        return ["(version is null or trim(cast(version as text)) = '' or lower(trim(cast(version as text))) = 'actual')"]
    clauses, version_params = _forecast_version_predicates(db, table, organization_id, columns)
    params.update(version_params)
    if "version" in columns:
        from app.services.dashboard.query_utils import _forecast_row_version_clause

        clauses.append(_forecast_row_version_clause(params))
    return clauses


def _absolute(value: Any) -> Decimal:
    try:
        return abs(Decimal(str(value if value not in (None, "") else "0")))
    except InvalidOperation:
        return Decimal("0")


def _empty(period: str, grain: str, *, forecast: bool, note: str) -> dict[str, Any]:
    return {
        "period": period,
        "forecast": forecast,
        "grain": grain,
        "note": note,
        "accounts": None,
        "account_total": None,
        "vendors": None,
        "vendor_note": "",
        "entries": None,
        "entry_count": 0,
        "entries_available": False,
        "entry_offset": 0,
        "bookings": None,
    }


def _account_note(accounts: list[dict[str, Any]], entries: list[dict[str, Any]] | None, entry_count: int) -> str:
    if not accounts:
        return "No journal lines are loaded for this line in this month."
    if len(accounts) > 1:
        return "These accounts total the line. Open an account for its journal entries."
    if entries is not None:
        return "These journal entries total the account."
    if entry_count > JE_READABLE:
        return f"{entry_count} journal entries. They total the account."
    return "This account is the line."


def _same_department(row: dict[str, Any], department: str) -> bool:
    if not department:
        return True
    return str(row.get("department") or "").strip() == department


def _forecast_account_trace(
    db: Session,
    organization_id: uuid.UUID,
    period: str,
    number: str,
    name: str,
    department: str,
) -> dict[str, Any]:
    """Forecast ledger rows for one account. An open month has no journal."""
    groups = _account_groups(db, organization_id, period, version="forecast")
    matched = [
        row for row in groups
        if _keeps(row, "account", number, name) and _same_department(row, department)
    ]
    accounts = []
    for row in matched:
        dept = str(row.get("department") or "").strip()
        label = str(row.get("account_name") or "").strip() or "Account"
        accounts.append(
            {
                "number": str(row.get("account_number") or "").strip(),
                "name": f"{label} · {dept}" if dept else label,
                "amount": round(float(row.get("amount") or 0.0), 2),
                "count": int(row.get("count") or 0),
                "revenue": False,
                "credit": False,
                "ledger": False,
            }
        )
    accounts.sort(key=lambda row: (row["name"], row["number"]))
    note = (
        "This month has not closed, so there are no journal entries. "
        "These rows are the forecast ledger for this account."
        if accounts
        else "This month has not closed, and the forecast ledger has no row for this account."
    )
    return {
        "period": period,
        "forecast": True,
        "grain": "account",
        "note": note,
        "accounts": accounts or None,
        "account_total": round(sum(row["amount"] for row in accounts), 2) if accounts else None,
        "vendors": None,
        "vendor_note": "",
        "entries": None,
        "entry_count": 0,
        "entries_available": False,
        "entry_offset": 0,
        "bookings": None,
    }


def _keeps(row: dict[str, Any], grain: str, number: str, name: str) -> bool:
    if grain == "account":
        if number:
            return str(row.get("account_number") or "").strip() == number
        if name:
            return str(row.get("account_name") or "").strip() == name
        return False
    if grain == "revenue":
        return row.get("line_key") in REVENUE_LINES
    if grain in REVENUE_LINES or grain in COST_LINES or grain in BELOW_EBITDA:
        return row.get("line_key") == grain
    if grain in BS_GRAINS:
        if row.get("line_key") != grain:
            return False
        if number:
            return str(row.get("account_number") or "").strip() == number
        if name:
            return str(row.get("account_name") or "").strip() == name
        return True
    return False


def _line_key(row: dict[str, Any]) -> str | None:
    line = classify_gl_line(row)
    if line == "revenue":
        label = f"{_norm(row.get('account_name'))} {_norm(row.get('account_group'))}"
        if is_implementation_revenue(label):
            return "impl_rev"
        if is_services_revenue(label):
            return "rec_svc_rev"
        return "sub_rev"
    if line in COST_LINES or line in BELOW_EBITDA:
        return line
    classified = classify_bs_line(row)
    if classified == "retained_earnings_account" and _norm(row.get("source_system")) != OPENING_SOURCE:
        return None
    return BS_GRAIN_BY_LINE.get(classified or "")


def _merge(groups: list[dict[str, Any]]) -> list[dict[str, Any]]:
    merged: dict[tuple[str, str], dict[str, Any]] = {}
    for row in groups:
        key = row.get("line_key")
        if not key:
            continue
        number = str(row.get("account_number") or "").strip()
        name = str(row.get("account_name") or "").strip()
        slot = merged.setdefault(
            (key, number or name),
            {
                "number": number,
                "name": name,
                "amount": 0.0,
                "count": 0,
                "revenue": key in REVENUE_LINES,
                "credit": key in CREDIT_GRAINS,
            },
        )
        amount = float(row.get("amount") or 0.0)
        if slot["revenue"] or slot["credit"]:
            amount = -amount
        slot["amount"] += amount
        slot["count"] += int(row.get("count") or 0)
    out = []
    for slot in merged.values():
        slot["amount"] = round(slot["amount"], 2)
        out.append(slot)
    out.sort(key=lambda row: (row["number"], row["name"]))
    return out


def _bookings(
    deals: list[dict[str, Any]],
    *,
    forecast: bool,
    aside: bool,
    movement: str = "",
    offset: int = 0,
) -> dict[str, Any]:
    reducing = movement in REDUCING
    if reducing:
        chosen = list(deals)
        lost = []
    else:
        chosen = [deal for deal in deals if deal.get("outcome") != "lost"]
        lost = [] if movement else [deal for deal in deals if deal.get("outcome") == "lost"]
    won_items = [_deal_item(deal, forecast=forecast, signed=reducing) for deal in chosen]
    lost_items = [_deal_item(deal, forecast=False, signed=False) for deal in lost]
    total = round(sum(item["amount"] for item in won_items), 2) if won_items else None
    lost_total = round(sum(item["amount"] for item in lost_items), 2) if lost_items else 0.0
    count = len(won_items)
    start = max(0, offset)
    page = won_items[start:start + DEAL_PAGE]
    label = MOVEMENT_LABEL.get(movement, "")
    if not chosen and not lost:
        if movement and forecast:
            note = f"This month has not closed. No {label} opportunities are loaded. There are no journal entries."
        elif movement:
            note = f"No {label} deals are loaded for this month."
        elif forecast:
            note = "No opportunities are loaded for this month."
        else:
            note = "No closed opportunities are loaded for this month."
    elif movement and forecast:
        note = (
            f"This month has not closed. These are the {label} opportunities in the pipeline. "
            "There are no journal entries. The total is weighted ARR."
        )
    elif movement:
        note = f"These {label} deals are the {label} line for this month."
        if reducing:
            note += " The amounts are the reduction in ARR."
    elif forecast:
        note = "This month has not closed. These opportunities are the pipeline. There are no journal entries. The total is weighted ARR."
    elif aside:
        note = "Closed in this month. These are bookings. They are not added into this revenue account, and they are not tied to a journal line."
    else:
        note = "Deals that closed in this month. This is bookings. Recognized revenue is the ledger, and these deals are not added into it."
    if lost_items:
        note += " Lost deals are kept apart and are not in the total."
    if count > start + len(page):
        note += f" Showing {start + 1}–{start + len(page)} of {count}. The total includes every deal."
    return {
        "loaded": bool(chosen or lost),
        "forecast": forecast,
        "aside": aside,
        "heading": movement or ("Pipeline" if forecast else "Closed bookings"),
        "note": note,
        "total": total,
        "total_label": movement or ("Weighted pipeline" if forecast else "Closed won"),
        "count": count,
        "deal_offset": start,
        "deal_count": count,
        "deals": page,
        "lost": lost_items,
        "lost_total": lost_total,
    }


def _deal_item(deal: dict[str, Any], *, forecast: bool, signed: bool) -> dict[str, Any]:
    amount = deal["weighted"] if forecast else deal["arr"]
    if signed:
        amount = -abs(amount)
    return {
        "id": deal.get("id") or "",
        "customer": deal.get("customer") or "",
        "type": deal.get("type") or "",
        "stage": deal.get("stage") or "",
        "owner": deal.get("owner") or "",
        "amount": amount,
        "arr": deal["arr"],
        "probability": deal.get("prob"),
    }


def customer_movements(db: Session, organization_id: uuid.UUID, period: str) -> list[dict[str, Any]]:
    """Every classified customer movement in the month. Empty when the history is not loaded."""
    period = to_period(period)
    collected: list[dict[str, Any]] = []
    for movement in MOVEMENT_LINES:
        found = _load_movement_pieces(db, organization_id, period, movement, forecast=False)
        if found is None:
            return []
        collected.extend(found)
    return collected


def closed_lost_deals(db: Session, organization_id: uuid.UUID, period: str) -> list[dict[str, Any]]:
    """Closed-lost opportunities in the month. Empty when the deal table is not loaded."""
    period = to_period(period)
    try:
        deals = _load_deals(db, organization_id, period, closed=True)
    except Exception:
        return []
    return [deal for deal in deals if deal.get("outcome") == "lost"]


def forecast_month_deals(
    db: Session,
    organization_id: uuid.UUID,
    period: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Deals expected in the month, then the deals that closed."""
    period = to_period(period)
    return (
        _load_deals(db, organization_id, period, closed=False),
        _load_deals(db, organization_id, period, closed=True),
    )


def _load_deals(db: Session, organization_id: uuid.UUID, period: str, *, closed: bool) -> list[dict[str, Any]]:
    table = "actual_opportunities" if closed else "forecast_opportunities"
    out = []
    for raw in fetch_table_rows(db, table, organization_id):
        if _deal_period(raw) != period or raw.get("opportunity_type") not in DEAL_TYPES or is_estimate_line(raw):
            continue
        deal = _deal(raw, closed=closed)
        deal["type"] = raw.get("opportunity_type") or ""
        out.append(deal)
    out.sort(key=lambda deal: (-abs(deal["weighted"]), str(deal.get("id") or "")))
    return out


def _carried_earnings(
    db: Session, organization_id: uuid.UUID, period: str, journal_total: float
) -> float | None:
    """Net income in the equity line, using the same balance sheet build as the statement."""
    balance = _official_balance(db, organization_id)
    month = balance.get(period) if balance else None
    if not month:
        return None
    carried = round(float(month.get("equity") or 0.0) - journal_total, 2)
    if abs(carried) < 0.01:
        return None
    return carried


def _official_balance(db: Session, organization_id: uuid.UUID) -> dict[str, dict[str, float]]:
    if not table_exists(db, "gl_actuals"):
        return {}
    columns = _table_columns(db, "gl_actuals")
    if "amount" not in columns or "period" not in columns or "statement" not in columns:
        return {}
    names = (
        "statement",
        "statement_category",
        "category",
        "account_group",
        "expense_type",
        "account_name",
        "department",
        "source_system",
    )
    selected = ["substr(cast(period as text), 1, 7) as period"]
    for name in names:
        if name in columns:
            selected.append(f"coalesce(cast({name} as text), '') as {name}")
        else:
            selected.append(f"'' as {name}")
    selected.append("sum(amount) as amount")
    group = ", ".join(str(index) for index in range(1, len(names) + 2))
    where = ["organization_id = :org"]
    if "version" in columns:
        where.append("lower(coalesce(version, '')) = 'actual'")
    if "load_name" in columns:
        where.append(ONE_BOOK_SQL)
    rows = db.execute(
        text(f"select {', '.join(selected)} from gl_actuals where {' and '.join(where)} group by {group}"),
        {"org": str(organization_id)},
    ).mappings()
    bs_rows: list[dict[str, Any]] = []
    pl_rows: list[dict[str, Any]] = []
    for raw in rows:
        row = {name: raw.get(name) or "" for name in ("period", *names)}
        row["amount"] = float(raw["amount"] or 0.0)
        if "balance" in _norm(row["statement"]):
            bs_rows.append(row)
        else:
            pl_rows.append(row)
    if not bs_rows and not pl_rows:
        return {}
    balance, _cash_flow = build_balance_sheet_and_cash_flow(bs_rows, pl_rows)
    return balance


def _period_predicate(through: bool) -> str:
    compare = "<=" if through else "="
    return f"substr(cast(period as text), 1, 7) {compare} :period"


def _account_groups(
    db: Session, organization_id: uuid.UUID, period: str, *, through: bool = False, version: str = "actual"
) -> list[dict[str, Any]]:
    if not table_exists(db, "gl_actuals"):
        return []
    columns = _table_columns(db, "gl_actuals")
    if "amount" not in columns or "period" not in columns:
        return []
    fields = list(GROUP_FIELDS)
    if "source_system" in columns:
        fields.append("source_system")
    present = [name for name in fields if name in columns]
    select = ", ".join(present + ["count(*) as entry_count", "sum(amount) as amount"])
    group = ", ".join(str(index + 1) for index in range(len(present)))
    where = ["organization_id = :org", _period_predicate(through)]
    if "version" in columns:
        where.append("lower(coalesce(version, '')) = :version")
    if "load_name" in columns:
        where.append(ONE_BOOK_SQL)
    rows = db.execute(
        text(f"select {select} from gl_actuals where {' and '.join(where)} group by {group}"),
        {"org": str(organization_id), "period": period, "version": version},
    ).mappings()
    out = []
    for raw in rows:
        row = {name: raw.get(name) if name in present else "" for name in fields}
        row["count"] = int(raw["entry_count"] or 0)
        row["amount"] = float(raw["amount"] or 0.0)
        row["line_key"] = _line_key(row)
        out.append(row)
    return out


def _account_clause(account: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    if account.get("number"):
        clause, params = "account_number = :account", {"account": account["number"]}
    else:
        clause, params = "account_name = :account", {"account": account.get("name") or ""}
    department = str(account.get("department") or "").strip()
    if department:
        clause += " and department = :department"
        params["department"] = department
    return clause, params


def _vendors(
    db: Session,
    organization_id: uuid.UUID,
    period: str,
    account: dict[str, Any],
    *,
    revenue: bool,
    through: bool = False,
) -> list[dict[str, Any]] | None:
    columns = _table_columns(db, "gl_actuals")
    if "vendor_name" not in columns:
        return None
    clause, params = _account_clause(account)
    where = ["organization_id = :org", _period_predicate(through), clause]
    if "version" in columns:
        where.append("lower(coalesce(version, '')) = 'actual'")
    if "load_name" in columns:
        where.append(ONE_BOOK_SQL)
    params.update({"org": str(organization_id), "period": period})
    rows = db.execute(
        text(
            "select coalesce(nullif(trim(cast(vendor_name as text)), ''), '') as vendor, "
            f"count(*) as entry_count, sum(amount) as amount from gl_actuals where {' and '.join(where)} "
            "group by 1"
        ),
        params,
    ).mappings()
    found = []
    for raw in rows:
        amount = float(raw["amount"] or 0.0)
        if revenue:
            amount = -amount
        found.append({"vendor": str(raw["vendor"] or ""), "amount": round(amount, 2), "count": int(raw["entry_count"] or 0)})
    named = [row for row in found if row["vendor"]]
    if not named:
        return None
    shown = named + [row for row in found if not row["vendor"] and abs(row["amount"]) >= 0.005]
    shown.sort(key=lambda row: -abs(row["amount"]))
    gap = round(account["amount"] - sum(row["amount"] for row in shown), 2)
    if abs(gap) >= 0.01:
        shown.append({"vendor": "Remainder", "amount": gap, "count": 0})
    return shown


def _entries(
    db: Session,
    organization_id: uuid.UUID,
    period: str,
    account: dict[str, Any],
    *,
    revenue: bool,
    through: bool = False,
    offset: int,
    limit: int,
) -> list[dict[str, Any]]:
    columns = _table_columns(db, "gl_actuals")
    fields = {
        "source_record_id": "id",
        "vendor_name": "vendor",
        "department": "department",
        "notes": "memo",
    }
    select = []
    for column, alias in fields.items():
        if column in columns:
            select.append(f"cast({column} as text) as {alias}")
        else:
            select.append(f"'' as {alias}")
    select.append("amount")
    clause, params = _account_clause(account)
    where = ["organization_id = :org", _period_predicate(through), clause]
    if "version" in columns:
        where.append("lower(coalesce(version, '')) = 'actual'")
    if "load_name" in columns:
        where.append(ONE_BOOK_SQL)
    params.update({"org": str(organization_id), "period": period, "limit": limit, "offset": max(0, offset)})
    rows = db.execute(
        text(
            f"select {', '.join(select)} from gl_actuals where {' and '.join(where)} "
            "order by abs(amount) desc limit :limit offset :offset"
        ),
        params,
    ).mappings()
    out = []
    for raw in rows:
        amount = float(raw["amount"] or 0.0)
        if revenue:
            amount = -amount
        out.append(
            {
                "id": str(raw["id"] or ""),
                "vendor": str(raw["vendor"] or ""),
                "department": str(raw["department"] or ""),
                "memo": str(raw["memo"] or ""),
                "amount": round(amount, 2),
            }
        )
    return out
