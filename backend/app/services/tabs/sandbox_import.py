"""Pull one Tabs dataset into the Tabs company.

Read-only. Tabs is billing and contracts, not a general ledger: nothing here
writes gl_actuals, Budget, or Forecast, and the company on the board is never
written. A load is one month, and a second pull of the same name replaces it.

Contract items and revenue by item keep the customer, the contract, and the item
on every row. They are stored as loaded rows and checked against Tabs' own ARR
and revenue reports. A difference is reported, never adjusted.
"""

from __future__ import annotations

import json
import uuid
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models.organization import Organization
from app.services.close_context.named_load_remove import load_display_name
from app.services.tabs.client import TabsClient, load_tabs_api_key

# The company already on the board. No connection writes it.
DEMO_ORG_ID = uuid.UUID("8571e520-0687-4516-bdee-379f37c58c1f")


def _text(value: Any, limit: int) -> str:
    return str(value or "").strip()[:limit]


def _decimal(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _day(value: Any) -> date | None:
    raw = str(value or "").strip()
    if len(raw) < 10:
        return None
    try:
        return datetime.strptime(raw[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def _month_bounds(period: str) -> tuple[date, date]:
    if len(period) != 7 or period[4] != "-":
        raise ValueError("Period must be YYYY-MM.")
    year = int(period[:4])
    month = int(period[5:7])
    if month < 1 or month > 12:
        raise ValueError("Period must be YYYY-MM.")
    start = date(year, month, 1)
    end = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)
    return start, end - timedelta(days=1)


def _jsonable(value: Any) -> Any:
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    return value

SANDBOX_NAME = "Tabs"
SANDBOX_SLUG = "tabs-sandbox"
SYSTEM = "Tabs"

DATASETS = ("Customers", "Contract items", "Invoices", "Payments", "Revenue by item")

KIND_FOR_DATASET = {
    "Customers": "customers",
    "Contract items": "subscriptions",
    "Invoices": "invoices",
    "Payments": "payments",
    "Revenue by item": "revenue_recognition",
}

LANDING_TABLES = {
    "Customers": "actual_customers",
    "Invoices": "actual_invoices",
    "Payments": "actual_customer_payments",
}

LANDING_COLUMNS = {
    "Customers": ("customer_id", "customer_name", "currency", "source_crm"),
    "Invoices": (
        "version",
        "invoice_id",
        "customer_id",
        "customer_name",
        "invoice_period",
        "service_period_start",
        "service_period_end",
        "invoice_date",
        "due_date",
        "invoice_amount",
        "payment_status",
        "currency",
    ),
    "Payments": (
        "version",
        "customer_payment_id",
        "period",
        "customer_id",
        "customer_name",
        "invoice_id",
        "payment_date",
        "amount",
        "payment_method",
        "currency",
    ),
}

# A draft is not an invoice yet, and a void one is cancelled.
ISSUED = frozenset({"SENT", "PARTIALLY_PAID", "PAID"})
# A refund or a credit memo is not cash received.
CASH_RECEIVED = frozenset({"MANUAL", "STRIPE", "TABS_PAY", "RECONCILIATION"})
_MONTHS_PER_INTERVAL = {"MONTH": Decimal(1), "YEAR": Decimal(12), "SEMI_MONTH": Decimal("0.5")}
_CENT = Decimal("0.01")


def tabs_client() -> TabsClient:
    return TabsClient(load_tabs_api_key())


def ensure_sandbox_org(db: Session, *, close_month: str) -> Organization:
    from app.services.integrations.source_company import open_source_company

    return open_source_company(db, name=SANDBOX_NAME, slug=SANDBOX_SLUG, close_month=close_month)


def _guard_org(organization_id: uuid.UUID) -> None:
    if organization_id == DEMO_ORG_ID:
        raise ValueError("Tabs cannot write the company already on the board.")


def customer_index(rows: list[dict[str, Any]]) -> dict[str, dict[str, str]]:
    index: dict[str, dict[str, str]] = {}
    for row in rows:
        customer_id, name = _text(row.get("id"), 128), _text(row.get("name") or row.get("companyName"), 512)
        if customer_id and name:
            index[customer_id] = {"name": name, "currency": _text(row.get("defaultCurrency"), 3)}
    return index


def customer_payloads(customers: dict[str, dict[str, str]]) -> list[dict[str, Any]]:
    return [
        {
            "customer_id": customer_id,
            "customer_name": row["name"],
            "currency": row["currency"] or None,
            "source_crm": SYSTEM,
        }
        for customer_id, row in customers.items()
    ]


def monthly_amount(term: dict[str, Any]) -> tuple[Decimal | None, str]:
    """The fixed amount one contract item bills per month, and why it is blank when it is."""
    if _text(term.get("commitmentBillingTermType"), 32).upper() == "OVERAGE":
        return None, "usage"
    interval = _text(term.get("interval"), 16).upper()
    if interval in {"", "NONE"}:
        return None, "one-time"
    unit = _text(term.get("billingType"), 16).upper() == "UNIT"
    if unit and term.get("eventTypeId"):
        return None, "usage"
    months = _MONTHS_PER_INTERVAL.get(interval)
    every = _decimal(term.get("intervalFrequency"))
    prices = [row for row in (term.get("pricing") or []) if isinstance(row, dict)]
    if (
        months is None
        or every is None
        or every <= 0
        or len(prices) != 1
        or term.get("isPercent")
        or _text(term.get("pricingType"), 16).upper() != "SIMPLE"
    ):
        return None, "not calculated"
    amount = _decimal(prices[0].get("amount"))
    if amount is None:
        return None, "not calculated"
    if _text(prices[0].get("amountType"), 32).upper() == "PER_ITEM":
        seats = term.get("currentSeatCount")
        quantity = _decimal(seats if seats is not None else term.get("quantity"))
        if quantity is None:
            return None, "not calculated"
        amount *= quantity
    billed = amount
    for discount in term.get("discounts") or []:
        size = _decimal(discount.get("amount")) if isinstance(discount, dict) else None
        kind = _text(discount.get("type"), 16).upper() if isinstance(discount, dict) else ""
        if size is None or kind not in {"PERCENTAGE", "FIXED"}:
            return None, "not calculated"
        billed -= amount * size if kind == "PERCENTAGE" else size
    return billed / (months * every), "fixed"


def _last_day(term: dict[str, Any]) -> date | None:
    """Tabs' end date is the first day after the item stops. Store the last day it runs."""
    start, end = _day(term.get("billingStartDate")), _day(term.get("billingEndDate"))
    if end is not None and start is not None and end > start:
        end -= timedelta(days=1)
    stopped = _day(term.get("terminatedAt"))
    if stopped is not None and (end is None or stopped < end):
        end = stopped
    return end


def contract_item_payloads(
    terms: list[dict[str, Any]],
    *,
    contracts: dict[str, dict[str, Any]],
    customers: dict[str, dict[str, str]],
    month_end: date,
) -> tuple[list[dict[str, Any]], int]:
    """One row per item on a contract, measured at the last day of the month being closed."""
    payloads: list[dict[str, Any]] = []
    rejected = 0
    for term in terms:
        term_id = _text(term.get("billingTermId") or term.get("id"), 128)
        contract_id = _text(term.get("contractId"), 128)
        contract = contracts.get(contract_id) or {}
        customer_id = _text(contract.get("customerId"), 128)
        start = _day(term.get("billingStartDate"))
        if not term_id or customer_id not in customers or start is None:
            rejected += 1
            continue
        end = _last_day(term)
        if start > month_end:
            status = "not started"
        elif end is not None and end < month_end:
            status = "ended"
        else:
            status = "active"
        monthly, basis = monthly_amount(term)
        # A prepaid usage commitment is committed revenue, so Tabs counts it in ARR.
        in_arr = bool(term.get("includeInArr")) or _text(term.get("commitmentBillingTermType"), 32).upper() == "PREPAID"
        counted = monthly if in_arr and status == "active" else None
        payloads.append(
            {
                "subscription_id": term_id,
                "contract_id": contract_id,
                "contract_name": _text(contract.get("name"), 512) or None,
                "customer_id": customer_id,
                "customer_name": customers[customer_id]["name"],
                "item_id": _text(term.get("itemId") or term.get("productId"), 128) or None,
                "item_name": _text(term.get("name"), 512) or None,
                "start_date": start,
                "end_date": end,
                "status": status,
                "billing_cadence": f"{_text(term.get('interval'), 16)} x {term.get('intervalFrequency')}",
                "quantity": _decimal(
                    term.get("currentSeatCount") if term.get("currentSeatCount") is not None else term.get("quantity")
                ),
                "price_basis": basis,
                "monthly_amount": monthly.quantize(_CENT) if monthly is not None else None,
                "counts_in_arr": in_arr,
                "current_mrr": counted.quantize(_CENT) if counted is not None else None,
                "current_arr": (counted * 12).quantize(_CENT) if counted is not None else None,
                "currency": customers[customer_id]["currency"] or None,
            }
        )
    return payloads, rejected


def invoice_payloads(
    rows: list[dict[str, Any]],
    *,
    customers: dict[str, dict[str, str]],
    period: str,
) -> tuple[list[dict[str, Any]], int, int]:
    """Invoices issued in the month. Returns the rows, the rejected count, and the drafts left out."""
    payloads: list[dict[str, Any]] = []
    rejected = not_issued = 0
    for row in rows:
        issued = _day(row.get("issueDate"))
        if issued is None or issued.isoformat()[:7] != period:
            continue
        status = _text(row.get("status"), 64).upper()
        if status not in ISSUED:
            not_issued += 1
            continue
        invoice_id, customer_id, amount = _text(row.get("id"), 128), _text(row.get("customerId"), 128), _decimal(row.get("total"))
        if not invoice_id or customer_id not in customers or amount is None:
            rejected += 1
            continue
        lines = [line for line in (row.get("lineItems") or []) if isinstance(line, dict)]
        starts = [day for day in (_day(line.get("serviceStartDate")) for line in lines) if day]
        ends = [day for day in (_day(line.get("serviceEndDate")) for line in lines) if day]
        payloads.append(
            {
                "version": "Actual",
                "invoice_id": invoice_id,
                "invoice_number": _text(row.get("invoiceNumber"), 64) or None,
                "customer_id": customer_id,
                "customer_name": customers[customer_id]["name"],
                "invoice_period": period,
                "service_period_start": min(starts) if starts else None,
                "service_period_end": max(ends) if ends else None,
                "invoice_date": issued,
                "due_date": _day(row.get("dueDate")),
                "invoice_amount": amount.quantize(_CENT),
                "payment_status": status,
                "currency": customers[customer_id]["currency"] or None,
            }
        )
    return payloads, rejected, not_issued


def payment_payloads(
    rows: list[dict[str, Any]],
    *,
    invoice_customers: dict[str, str],
    customers: dict[str, dict[str, str]],
    period: str,
) -> tuple[list[dict[str, Any]], int, int]:
    """Cash received in the month. Returns the rows, the rejected count, and the rows that are not cash."""
    payloads: list[dict[str, Any]] = []
    rejected = not_cash = 0
    for row in rows:
        received = _day(row.get("receivedAt"))
        if received is None or received.isoformat()[:7] != period:
            continue
        if _text(row.get("status"), 64).upper() != "COMPLETED" or _text(row.get("type"), 64).upper() not in CASH_RECEIVED:
            not_cash += 1
            continue
        payment_id, invoice_id, amount = _text(row.get("id"), 128), _text(row.get("invoiceId"), 128), _decimal(row.get("total"))
        customer_id = invoice_customers.get(invoice_id, "")
        if not payment_id or customer_id not in customers or amount is None:
            rejected += 1
            continue
        payloads.append(
            {
                "version": "Actual",
                "customer_payment_id": payment_id,
                "period": period,
                "customer_id": customer_id,
                "customer_name": customers[customer_id]["name"],
                "invoice_id": invoice_id,
                "payment_date": received,
                "amount": amount.quantize(_CENT),
                "payment_method": _text(row.get("method"), 64) or None,
                "currency": customers[customer_id]["currency"] or None,
            }
        )
    return payloads, rejected, not_cash


def revenue_item_payloads(
    obligations: list[dict[str, Any]],
    *,
    contracts: dict[str, dict[str, Any]],
    customers: dict[str, dict[str, str]],
    period: str,
) -> tuple[list[dict[str, Any]], int]:
    """Tabs' recognized revenue for the month, one row per customer, contract, and item."""
    payloads: list[dict[str, Any]] = []
    rejected = 0
    for row in obligations:
        amount = sum(
            (_decimal(month.get("total")) or Decimal(0))
            for month in (row.get("recognizedRevenue") or [])
            if isinstance(month, dict) and month.get("timeframe") == period
        )
        if not amount:
            continue
        contract_id = _text(row.get("contractId"), 128)
        contract = contracts.get(contract_id) or {}
        customer_id = _text(contract.get("customerId"), 128)
        if customer_id not in customers:
            rejected += 1
            continue
        payloads.append(
            {
                "version": "Actual",
                "period": period,
                "customer_id": customer_id,
                "customer_name": customers[customer_id]["name"],
                "contract_id": contract_id,
                "contract_name": _text(contract.get("name"), 512) or None,
                "obligation_id": _text(row.get("id"), 128),
                "item_id": _text(row.get("itemId") or row.get("productId"), 128) or None,
                "item_name": _text(row.get("itemName") or row.get("productName") or row.get("name"), 512) or None,
                "revenue_type": _text(row.get("category"), 128) or None,
                "recognition_pattern": _text(row.get("recognitionPattern"), 64) or None,
                "recognized_revenue": amount.quantize(_CENT),
                "currency": customers[customer_id]["currency"] or None,
            }
        )
    return payloads, rejected


def compare_to_report(
    payloads: list[dict[str, Any]],
    field: str,
    report: list[dict[str, Any]],
) -> dict[str, Any]:
    """Our rows against Tabs' own report, by customer. Names every customer that differs."""
    ours: dict[str, Decimal] = defaultdict(Decimal)
    theirs: dict[str, Decimal] = defaultdict(Decimal)
    names: dict[str, str] = {}
    for row in payloads:
        names[row["customer_id"]] = row["customer_name"]
        ours[row["customer_id"]] += row.get(field) or Decimal(0)
    for row in report:
        customer = row.get("customer") or {}
        customer_id = _text(customer.get("id"), 128)
        names.setdefault(customer_id, _text(customer.get("name"), 512))
        theirs[customer_id] += _decimal(row.get("total")) or Decimal(0)
    differences = [
        {"customer": names.get(key) or key, "loaded": str(ours[key]), "tabs_report": str(theirs[key])}
        for key in sorted(set(ours) | set(theirs), key=lambda key: names.get(key) or key)
        if abs(ours[key] - theirs[key]) > _CENT
    ]
    return {
        "loaded_total": str(sum(ours.values(), Decimal(0))),
        "tabs_report_total": str(sum(theirs.values(), Decimal(0))),
        "ties": not differences,
        "differences": differences,
    }


def collect(client: TabsClient, dataset: str, *, period: str) -> dict[str, Any]:
    """Read Tabs and return the rows for one dataset and month. Writes nothing."""
    if dataset not in DATASETS:
        raise ValueError("Choose a dataset Tabs can load.")
    start, last = _month_bounds(period)
    customers = customer_index(client.list_all("/v3/customers"))
    if dataset == "Customers":
        return {"rows": customer_payloads(customers), "rejected": 0, "note": "", "check": None}
    if dataset == "Invoices":
        in_month = f"issueDate:gte:{start.isoformat()},issueDate:lte:{last.isoformat()}"
        rows, rejected, drafts = invoice_payloads(
            client.list_all("/v3/invoices", {"filter": in_month}), customers=customers, period=period
        )
        note = f"{drafts} draft, pending, or void invoices were left out." if drafts else ""
        return {"rows": rows, "rejected": rejected, "note": note, "check": None}
    if dataset == "Payments":
        in_month = f"receivedAt:gte:{start.isoformat()},receivedAt:lte:{last.isoformat()}"
        received = client.list_all("/v3.1/payments", {"filter": in_month})
        invoices = client.list_all("/v3/invoices") if received else []
        rows, rejected, other = payment_payloads(
            received,
            invoice_customers={_text(row.get("id"), 128): _text(row.get("customerId"), 128) for row in invoices},
            customers=customers,
            period=period,
        )
        note = f"{other} refunds, credits, or incomplete payments were left out." if other else ""
        return {"rows": rows, "rejected": rejected, "note": note, "check": None}
    contracts = {_text(row.get("id"), 128): row for row in client.list_all("/v3/contracts")}
    # Without a month these two reports return the current year only.
    month_filter = {"filter": f"startMonth:eq:{period},endMonth:eq:{period}"}
    if dataset == "Contract items":
        rows, rejected = contract_item_payloads(
            client.list_all("/v3/billing-terms"), contracts=contracts, customers=customers, month_end=last
        )
        unpriced = sum(row["price_basis"] == "not calculated" for row in rows)
        note = f"{unpriced} items have tiered or unusual pricing, so their MRR is blank." if unpriced else ""
        check = compare_to_report(rows, "current_arr", client.list_all("/v3/reports/arr", month_filter))
        return {"rows": rows, "rejected": rejected, "note": note, "check": check}
    rows, rejected = revenue_item_payloads(
        client.list_all("/v3/performance-obligations"), contracts=contracts, customers=customers, period=period
    )
    check = compare_to_report(rows, "recognized_revenue", client.list_cursor("/v3.2/revenue", month_filter))
    return {"rows": rows, "rejected": rejected, "note": "", "check": check}


def _clear_load(db: Session, organization_id: uuid.UUID, *, dataset: str, load_name: str) -> None:
    _guard_org(organization_id)
    params = {"organization_id": organization_id, "load_name": load_name}
    db.execute(
        text("delete from warehouse_csv_rows where organization_id = :organization_id and source_filename = :load_name"),
        params,
    )
    table = LANDING_TABLES.get(dataset)
    if table:
        db.execute(
            text(f'delete from "{table}" where organization_id = :organization_id and source_filename = :load_name'),
            params,
        )


def _store(db: Session, organization_id: uuid.UUID, *, dataset: str, load_name: str, rows: list[dict[str, Any]]) -> None:
    _guard_org(organization_id)
    table = LANDING_TABLES.get(dataset)
    if dataset == "Customers":
        # The customer list is the whole list each time. Two months must not list a customer twice.
        db.execute(
            text("delete from actual_customers where organization_id = :organization_id and source_filename like :any_month"),
            {"organization_id": organization_id, "any_month": f"{SYSTEM} · Customers · %"},
        )
    if not rows:
        return
    base = {"organization_id": organization_id, "source_filename": load_name}
    db.execute(
        text(
            "insert into warehouse_csv_rows "
            "(organization_id, csv_kind, source_filename, source_row_number, payload) "
            "values (:organization_id, :csv_kind, :source_filename, :source_row_number, cast(:payload as jsonb))"
        ),
        [
            {
                **base,
                "csv_kind": KIND_FOR_DATASET[dataset],
                "source_row_number": index,
                "payload": json.dumps({key: _jsonable(value) for key, value in row.items()}),
            }
            for index, row in enumerate(rows, start=1)
        ],
    )
    if table:
        columns = LANDING_COLUMNS[dataset]
        db.execute(
            text(
                f'insert into "{table}" (organization_id, source_row_number, source_filename, {", ".join(columns)}) '
                f"values (:organization_id, :source_row_number, :source_filename, {', '.join(':' + name for name in columns)})"
            ),
            [
                {**base, "source_row_number": index, **{name: _jsonable(row.get(name)) for name in columns}}
                for index, row in enumerate(rows, start=1)
            ],
        )


def _check_message(dataset: str, check: dict[str, Any] | None) -> str:
    if check is None:
        return ""
    label = "ARR" if dataset == "Contract items" else "Revenue"
    if check["ties"]:
        return f"{label} of {check['loaded_total']} matches the Tabs report."
    names = ", ".join(row["customer"] for row in check["differences"])
    return f"{label} is {check['loaded_total']} and the Tabs report is {check['tabs_report_total']}. Different: {names}."


def import_tabs_dataset(db: Session, *, dataset: str, as_of_period: str) -> dict[str, Any]:
    from app.services.close_context.close_workflow_service import record_load_receipt

    found = collect(tabs_client(), dataset, period=as_of_period)
    org = ensure_sandbox_org(db, close_month=as_of_period)
    _guard_org(org.id)
    load_name = load_display_name(SYSTEM, dataset, as_of_period)
    rows, rejected, check = found["rows"], found["rejected"], found["check"]
    _clear_load(db, org.id, dataset=dataset, load_name=load_name)
    _store(db, org.id, dataset=dataset, load_name=load_name, rows=rows)
    notes = [
        part
        for part in (
            f"{rejected} rows were skipped because their customer or contract is missing in Tabs." if rejected else "",
            found["note"],
            _check_message(dataset, check),
        )
        if part
    ]
    differs = check is not None and not check["ties"]
    receipt = record_load_receipt(
        db,
        organization_id=org.id,
        as_of_period=as_of_period,
        source="tabs",
        status="partial" if rejected or differs else "complete",
        rows_staged=len(rows) + rejected,
        rows_applied=len(rows),
        rows_rejected=rejected,
        entity_type=dataset,
        filename=load_name,
        error_summary={"message": " ".join(notes)} if rejected or differs else None,
    )
    db.commit()
    return {
        "ok": True,
        "organization_id": str(org.id),
        "organization_name": SANDBOX_NAME,
        "load_name": load_name,
        "dataset": dataset,
        "applied": len(rows),
        "rejected": rejected,
        "check": check,
        "receipt_id": str(receipt.id),
        "message": " ".join([f"Loaded {len(rows)} rows into {SANDBOX_NAME} as {load_name}.", *notes]),
    }


def remove_sandbox_load(db: Session, *, dataset: str | None, as_of_period: str, scope: str) -> dict[str, Any]:
    from app.services.close_context.close_workflow_service import record_load_receipt

    _month_bounds(as_of_period)
    if scope == "name":
        if dataset not in DATASETS:
            raise ValueError("Choose a dataset Tabs can remove.")
        datasets = [dataset]
    elif scope == "system":
        datasets = list(DATASETS)
    else:
        raise ValueError("Scope must be name or system.")
    org = ensure_sandbox_org(db, close_month=as_of_period)
    _guard_org(org.id)
    names = [load_display_name(SYSTEM, item, as_of_period) for item in datasets]
    for item, load_name in zip(datasets, names):
        _clear_load(db, org.id, dataset=item, load_name=load_name)
    label = names[0] if scope == "name" else f"{SYSTEM} · {as_of_period}"
    receipt = record_load_receipt(
        db,
        organization_id=org.id,
        as_of_period=as_of_period,
        source="unload",
        status="complete",
        rows_staged=0,
        rows_applied=0,
        rows_rejected=0,
        entity_type=dataset or SYSTEM,
        filename=label,
        error_summary=None,
    )
    db.commit()
    return {
        "ok": True,
        "organization_id": str(org.id),
        "removed": names,
        "receipt_id": str(receipt.id),
        "message": f"Removed {label} from {SANDBOX_NAME}.",
    }
