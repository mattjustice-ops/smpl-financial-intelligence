"""Customer ARR by month from the contracts: what each customer had last month-end, has now, and the change.

The contracts write every row. The change is classified by the customer's own definitions (onboarding 4.10
restart window and 4.12 New Business period, in ``app.services.mrr``): a customer with no earlier ARR is a
new logo, one that came back is a winback or a reactivation by how long it was gone. CRM opportunities check the result. They never add, drop, or change a row.

``actual_customer_arr_history`` opens with every customer's balance and then holds one row per change. A customer
whose ARR did not move is flat: it has no row that month, and its last ending balance still stands. Every month is
written that way. An uploaded month is left alone.
"""

from __future__ import annotations

import calendar
import logging
import uuid
from collections import defaultdict
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.services.dashboard.query_utils import table_exists
from app.services.mrr.engine import BucketPolicy, MovementType, compute_waterfall
from app.services.mrr.service import bucket_policy
from app.services.warehouse.event_labels import EventLabels

logger = logging.getLogger(__name__)

HISTORY_TABLE = "actual_customer_arr_history"
COMPILED_PREFIX = "compiled:"
CENT = Decimal("0.01")

# Columns we want on history for later product/UOM grain. Written when present.
FORWARD_COLUMNS = (
    "parent_id",
    "subsidiary_id",
    "product_code",
    "product_name",
    "is_core_product",
    "uom",
    "qty_this_month",
    "qty_last_month",
    "billing_cadence",
    "classification_subtype",
    "first_month_revenue",
    "latest_new_business_date",
    "last_new_business_revenue",
    "contract_id",
    "succeeds_contract_id",
)

FLAT = "Flat"
# The movement each line belongs to, for the check against the CRM's opportunity type.
LINE_MOVEMENT = {
    "new_logo": "new",
    "winback": "reactivation",
    "first_year_expansion": "expansion",
    "first_year_contraction": "contraction",
    "no_start": "churn",
    "expansion": "expansion",
    "contraction": "contraction",
    "churn": "churn",
    "reactivation": "reactivation",
}

MOVEMENT_LABEL = {
    "new_logo": "New Business",
    "winback": "Reactivation",
    "first_year_expansion": "Expansion",
    "first_year_contraction": "Contraction",
    "no_start": "Churn",
    "expansion": "Expansion",
    "contraction": "Contraction",
    "churn": "Churn",
    "reactivation": "Reactivation",
}

WATERFALL_COLUMN = {
    "new_logo": "new_business_arr",
    "winback": "reactivation_arr",
    "first_year_expansion": "expansion_arr",
    "first_year_contraction": "contraction_arr",
    "no_start": "churn_arr",
    "expansion": "expansion_arr",
    "contraction": "contraction_arr",
    "churn": "churn_arr",
    "reactivation": "reactivation_arr",
}


def money(value: Decimal) -> str:
    return f"{value.quantize(CENT, rounding=ROUND_HALF_UP):.2f}"


def _dec(value: Any) -> Decimal:
    if value in (None, ""):
        return Decimal("0")
    return Decimal(str(value))


def _as_date(value: Any) -> date | None:
    if value in (None, ""):
        return None
    if isinstance(value, date):
        return value
    text_value = str(value).strip()
    if len(text_value) >= 10 and text_value[4] == "-":
        return date.fromisoformat(text_value[:10])
    if len(text_value) >= 7 and text_value[4] == "-":
        year, month = int(text_value[:4]), int(text_value[5:7])
        return date(year, month, 1)
    return None


def _period_date(period: str) -> date:
    return date(int(period[:4]), int(period[5:7]), 1)


def _month_end(month: date) -> date:
    return date(month.year, month.month, calendar.monthrange(month.year, month.month)[1])


def _next_month(month: date) -> date:
    return date(month.year + month.month // 12, month.month % 12 + 1, 1)


def _prior_month(month: date) -> date:
    return date(month.year - (month.month == 1), (month.month - 2) % 12 + 1, 1)


def month_end_arr(contracts: list[dict[str, Any]], period: str) -> dict[str, dict[date, Decimal]]:
    """Each customer's contract ARR on every month-end through ``period``."""
    last = _period_date(period)
    out: dict[str, dict[date, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    for row in contracts:
        customer = str(row.get("customer_id") or "").strip()
        opened = _as_date(row.get("start_date") or row.get("contract_start_date"))
        closed = _as_date(row.get("end_date") or row.get("contract_end_date"))
        amount = _dec(row.get("current_arr"))
        if row.get("current_arr") in (None, "") and row.get("current_mrr") not in (None, ""):
            amount = _dec(row.get("current_mrr")) * 12
        if not customer or opened is None or amount == 0:
            continue
        month = opened.replace(day=1)
        while month <= last and (closed is None or closed >= _month_end(month)):
            out[customer][month] += amount
            month = _next_month(month)
    return out


def contract_movements(
    contracts: list[dict[str, Any]], period: str, policy: BucketPolicy
) -> list[dict[str, Any]] | None:
    """One row per customer with ARR at either month-end: beginning, change, ending, and the kind of change.

    None in the first month of the contract file. There is no month before it to compare with.
    """
    month = _period_date(period)
    prior = _prior_month(month)
    book = month_end_arr(contracts, period)
    begin = {customer: months[prior] for customer, months in book.items() if months.get(prior)}
    end = {customer: months[month] for customer, months in book.items() if months.get(month)}
    if not begin:
        return None
    active = {
        customer: [when for when, arr in months.items() if arr > 0 and when < month] for customer, months in book.items()
    }
    rows = []
    for found in compute_waterfall(
        period=month,
        prior_mrr_by_customer=begin,
        current_mrr_by_customer=end,
        historical_active_customers={customer for customer, months in active.items() if months},
        mrr_history=active,
        bucket_policy=policy,
    ):
        line = found.waterfall_line or ""
        flat = found.movement_type == MovementType.UNCHANGED
        first = found.first_mrr_period
        lifetime = min(active.get(found.customer_id) or [month])
        rows.append(
            {
                "customer_id": found.customer_id,
                "movement_type": FLAT if flat else MOVEMENT_LABEL[line],
                "beginning_arr": money(found.beginning_mrr),
                "movement_arr": money(found.ending_mrr - found.beginning_mrr),
                "ending_arr": money(found.ending_mrr),
                "waterfall_column": WATERFALL_COLUMN.get(line, ""),
                "waterfall_line": line,
                "customer_bucket": found.customer_bucket or "",
                "churn_type": "no_start" if line == "no_start" else "",
                "first_mrr_period": lifetime.isoformat()[:7],
                "customer_age_months": "" if found.customer_age_months is None else str(found.customer_age_months),
                "first_month_revenue": lifetime.isoformat()[:7],
                "latest_new_business_date": first.isoformat()[:7] if first else "",
                "last_new_business_revenue": money(found.ending_mrr) if line in {"new_logo", "winback"} else "",
            }
        )
    return rows


def crm_changes(opportunities: list[dict[str, Any]], labels: EventLabels) -> dict[str, dict[str, Any]]:
    """The CRM's own view of the month by customer: the net change, its types, and the largest opportunity.

    Renewals do not change ARR. A lost new, expansion, or reactivation deal did not happen.
    """
    out: dict[str, dict[str, Any]] = {}
    for opp in opportunities:
        line = labels.movement(opp.get("opportunity_type"), opp.get("waterfall_line"), opp.get("movement_type"))
        customer = str(opp.get("customer_id") or "").strip()
        amount = abs(_dec(opp.get("amount_arr")))
        if not line or not customer or amount == 0:
            continue
        reducing = line in {"contraction", "churn"}
        if not reducing and any("lost" in str(opp.get(k) or "").casefold() for k in ("close_status", "stage")):
            continue
        found = out.setdefault(customer, {"net": Decimal("0"), "types": {}, "id": "", "largest": Decimal("0")})
        found["net"] += -amount if reducing else amount
        found["types"][line] = str(opp.get("opportunity_type") or line)
        if amount > found["largest"]:
            found.update(largest=amount, id=str(opp.get("opportunity_id") or ""), name=opp.get("customer_name"),
                         segment=opp.get("segment"), billing_cadence=opp.get("billing_cadence"))
    return out


def crm_note(line: str, change: Any, found: dict[str, Any] | None) -> str:
    """How the CRM compares with one customer's contract change. It is a check, never a source."""
    moved = _dec(change)
    if found is None:
        return "No opportunity in the CRM" if moved else ""
    if abs(found["net"] - moved) >= 1:
        return f"The CRM has {found['net']:,.2f}"
    if len(found["types"]) == 1 and LINE_MOVEMENT.get(line) not in found["types"]:
        return f"The CRM says {next(iter(found['types'].values()))}"
    return "Matches the CRM"


def _table_columns(db: Session, table: str) -> set[str]:
    rows = db.execute(
        text(
            """
            select column_name
            from information_schema.columns
            where table_schema = 'public' and table_name = :table
            """
        ),
        {"table": table},
    ).all()
    return {str(name) for (name,) in rows}


def _customer_loaded(db: Session, table: str, org: str, period: str) -> bool:
    if not table_exists(db, table):
        return False
    found = db.execute(
        text(
            f"""
            select 1
            from "{table}"
            where organization_id = :org
              and left(cast(period as text), 7) = :period
              and coalesce(source_filename, '') not like 'compiled:%'
              and coalesce(source_filename, '') not like 'Compiled · %'
            limit 1
            """
        ),
        {"org": org, "period": period},
    ).first()
    return found is not None


def history_status_by_period(
    db: Session, organization_id: uuid.UUID, periods: list[str]
) -> dict[str, dict[str, Any]]:
    """Row counts and source for ``actual_customer_arr_history`` by period.

    ``source`` is ``customer`` when any non-compiled upload exists for the month,
    ``compiled`` when only Table Update rows exist, else absent.
    """
    org = str(organization_id)
    out: dict[str, dict[str, Any]] = {}
    if not periods or not table_exists(db, HISTORY_TABLE):
        return out
    rows = db.execute(
        text(
            f"""
            select left(cast(period as text), 7) as period,
                   count(*)::int as row_count,
                   bool_or(
                     coalesce(source_filename, '') not like 'compiled:%'
                     and coalesce(source_filename, '') not like 'Compiled · %'
                   ) as has_customer,
                   bool_or(
                     coalesce(source_filename, '') like 'compiled:%'
                     or coalesce(source_filename, '') like 'Compiled · %'
                   ) as has_compiled
            from "{HISTORY_TABLE}"
            where organization_id = :org
              and left(cast(period as text), 7) = any(:periods)
            group by 1
            """
        ),
        {"org": org, "periods": list(periods)},
    ).all()
    for period, row_count, has_customer, has_compiled in rows:
        source = "customer" if has_customer else ("compiled" if has_compiled else "none")
        out[str(period)] = {
            "rows": int(row_count or 0),
            "source": source,
        }
    return out


def compile_customer_arr_history(
    db: Session,
    organization_id: uuid.UUID,
    period: str,
    *,
    movements: list[dict[str, Any]] | None,
    opportunities: list[dict[str, Any]],
    labels: EventLabels,
) -> bool:
    """Write the month's customer rows from the contract movements when none were uploaded."""
    org = str(organization_id)
    if not movements or not table_exists(db, HISTORY_TABLE) or _customer_loaded(db, HISTORY_TABLE, org, period):
        return False
    listed = _customer_list(db, org)
    crm = crm_changes(opportunities, labels)
    rows = []
    for moved in movements:
        if moved["movement_type"] == FLAT:
            continue
        customer = moved["customer_id"]
        deal = crm.get(customer)
        known = {**(listed.get(customer) or {}), **{key: value for key, value in (deal or {}).items() if value}}
        note = crm_note(moved["waterfall_line"], moved["movement_arr"], deal) if opportunities else ""
        rows.append(
            {
                "version": "Actual",
                "customer_name": str(known.get("customer_name") or known.get("name") or customer),
                "segment": str(known.get("segment") or ""),
                "billing_cadence": str(known.get("billing_cadence") or ""),
                "opportunity_id": known.get("id") or "",
                "movement_id": known.get("id") or "",
                "note": note,
                **moved,
            }
        )
    return _write_history_rows(db, org, period, rows, f"{COMPILED_PREFIX}customer_grain:{period}")


def _customer_list(db: Session, org: str) -> dict[str, dict[str, Any]]:
    """Name, segment, and billing cadence by customer from the loaded customer list."""
    if not table_exists(db, "actual_customers"):
        return {}
    present = [
        name for name in ("customer_name", "segment", "billing_cadence") if name in _table_columns(db, "actual_customers")
    ]
    if "customer_name" not in present:
        return {}
    rows = db.execute(
        text(f"select customer_id, {', '.join(present)} from actual_customers where organization_id = :org"),
        {"org": org},
    ).mappings()
    return {str(row["customer_id"]): dict(row) for row in rows if row["customer_id"]}


def _write_history_rows(
    db: Session,
    org: str,
    period: str,
    rows: list[dict[str, Any]],
    filename: str,
) -> bool:
    columns = _table_columns(db, HISTORY_TABLE)
    if "period" not in columns or "customer_id" not in columns:
        return False
    db.execute(
        text(
            f"""
            delete from "{HISTORY_TABLE}"
            where organization_id = :org
              and left(cast(period as text), 7) = :period
              and (
                coalesce(source_filename, '') like 'compiled:%'
                or coalesce(source_filename, '') like 'Compiled · %'
              )
            """
        ),
        {"org": org, "period": period},
    )
    nxt = db.execute(
        text(
            f'select coalesce(max(source_row_number), 0) + 1 from "{HISTORY_TABLE}" '
            "where organization_id = :org"
        ),
        {"org": org},
    ).scalar()
    start = int(nxt or 1)
    payloads = [
        {
            "organization_id": org,
            "source_row_number": start + index,
            "source_filename": filename,
            "period": f"{period}-01",
            **values,
        }
        for index, values in enumerate(rows)
    ]
    managed = {"organization_id", "source_row_number", "source_filename"}
    used = [key for key in (payloads[0] if payloads else ()) if key in columns or key in managed]
    names = ", ".join(f'"{key}"' for key in used)
    if payloads:
        marks = ", ".join(f":{key}" for key in used)
        db.execute(text(f'insert into "{HISTORY_TABLE}" ({names}) values ({marks})'), payloads)
    return True
