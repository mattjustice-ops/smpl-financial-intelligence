"""Pull one Rillet dataset into the Rillet company.

Read-only. The sandbox company is separate from the company already on the
board. Budget and Forecast rows are never written. A second pull of the same
name replaces that name only.
"""

from __future__ import annotations

import json
import uuid
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models.organization import Organization
from app.services.close_context.named_load_remove import ensure_load_name_column, load_display_name
from app.services.rillet.client import RilletClient, load_rillet_api_key

SANDBOX_NAME = "Rillet"
SANDBOX_SLUG = "rillet-sandbox"
SYSTEM = "Rillet"

DATASETS = ("General ledger", "Customers", "Invoices", "Subscriptions", "Payments")

DEMO_ORG_ID = uuid.UUID("8571e520-0687-4516-bdee-379f37c58c1f")

LANDING_TABLES = {
    "Customers": "actual_customers",
    "Invoices": "actual_invoices",
    "Payments": "actual_customer_payments",
    "General ledger": "gl_actuals",
}

KIND_FOR_DATASET = {
    "Customers": "customers",
    "Invoices": "invoices",
    "Subscriptions": "subscriptions",
    "Payments": "payments",
    "General ledger": "gl_actuals",
}

# Natural-credit accounts: a credit increases the balance we store.
_CREDIT_POSITIVE = frozenset({"INCOME", "LIABILITY", "EQUITY"})


def rillet_client() -> RilletClient:
    return RilletClient(load_rillet_api_key())


def ensure_sandbox_org(db: Session, *, close_month: str) -> Organization:
    from app.services.integrations.source_company import open_source_company

    return open_source_company(db, name=SANDBOX_NAME, slug=SANDBOX_SLUG, close_month=close_month)


def _text(value: Any, limit: int) -> str:
    return str(value or "").strip()[:limit]


def _decimal(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _money(value: Any) -> tuple[Decimal | None, str]:
    if isinstance(value, dict):
        return _decimal(value.get("amount")), _text(value.get("currency"), 3)
    return _decimal(value), ""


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
    if month == 12:
        next_month = date(year + 1, 1, 1)
    else:
        next_month = date(year, month + 1, 1)
    last = date.fromordinal(next_month.toordinal() - 1)
    return start, last


def customer_payloads(
    rows: list[dict[str, Any]],
    *,
    organization_id: uuid.UUID,
    load_name: str,
) -> tuple[list[dict[str, Any]], int]:
    payloads: list[dict[str, Any]] = []
    rejected = 0
    seen: set[str] = set()
    for row in rows:
        customer_id = _text(row.get("id"), 128)
        name = _text(row.get("name"), 512)
        if not customer_id or not name or customer_id in seen:
            rejected += 1
            continue
        seen.add(customer_id)
        payloads.append(
            {
                "organization_id": organization_id,
                "customer_id": customer_id,
                "customer_name": name,
                "status": _text(row.get("status"), 64) or None,
                "source_crm": SYSTEM,
                "load_name": load_name,
            }
        )
    return payloads, rejected


def invoice_payloads(
    rows: list[dict[str, Any]],
    *,
    organization_id: uuid.UUID,
    load_name: str,
    known_customers: set[str],
) -> tuple[list[dict[str, Any]], int]:
    payloads: list[dict[str, Any]] = []
    rejected = 0
    seen: set[str] = set()
    for row in rows:
        invoice_id = _text(row.get("id"), 128)
        customer_id = _text(row.get("customer_id"), 128)
        if not invoice_id or not customer_id or customer_id not in known_customers or invoice_id in seen:
            rejected += 1
            continue
        seen.add(invoice_id)
        amount, currency = _money(row.get("total"))
        invoiced = _day(row.get("invoice_date"))
        payloads.append(
            {
                "organization_id": organization_id,
                "invoice_id": invoice_id,
                "customer_id": customer_id,
                "invoice_period": invoiced.isoformat()[:7] if invoiced else None,
                "invoice_date": invoiced,
                "due_date": _day(row.get("due_date")),
                "invoice_amount": amount.quantize(Decimal("0.01")) if amount is not None else None,
                "payment_status": _text(row.get("status"), 64) or None,
                "currency": currency or None,
                "load_name": load_name,
            }
        )
    return payloads, rejected


def _item_mrr(item: dict[str, Any]) -> Decimal | None:
    price = item.get("price") if isinstance(item.get("price"), dict) else {}
    if price.get("type") != "FIXED_RECURRING":
        return None
    amount, _currency = _money(price.get("amount"))
    months = _decimal(price.get("interval_months"))
    if amount is None or months is None or months <= 0:
        return None
    quantity = _decimal(item.get("quantity"))
    if quantity is None:
        quantity = Decimal(1)
    return (amount * quantity / months).quantize(Decimal("0.01"))


def subscription_payloads(
    rows: list[dict[str, Any]],
    *,
    organization_id: uuid.UUID,
    load_name: str,
    known_customers: set[str],
) -> tuple[list[dict[str, Any]], int]:
    payloads: list[dict[str, Any]] = []
    rejected = 0
    seen: set[str] = set()
    for row in rows:
        subscription_id = _text(row.get("id"), 128)
        customer_id = _text(row.get("customer_id"), 128)
        if not subscription_id or not customer_id or customer_id not in known_customers or subscription_id in seen:
            rejected += 1
            continue
        seen.add(subscription_id)
        mrr = Decimal("0.00")
        saw_recurring = False
        for item in row.get("items") or []:
            if not isinstance(item, dict):
                continue
            piece = _item_mrr(item)
            if piece is None:
                continue
            saw_recurring = True
            mrr += piece
        invoicing = row.get("invoicing") if isinstance(row.get("invoicing"), dict) else {}
        _amount, currency = _money(row.get("total_value"))
        payloads.append(
            {
                "organization_id": organization_id,
                "subscription_id": subscription_id,
                "customer_id": customer_id,
                "billing_cadence": _text(invoicing.get("interval"), 64) or None,
                "start_date": _day(row.get("start_date")),
                "end_date": _day(row.get("end_date")),
                "current_mrr": mrr if saw_recurring else None,
                "current_arr": (mrr * 12).quantize(Decimal("0.01")) if saw_recurring else None,
                "status": _text(row.get("status"), 64) or None,
                "currency": currency or None,
                "load_name": load_name,
            }
        )
    return payloads, rejected


def payment_payloads(
    rows: list[dict[str, Any]],
    *,
    organization_id: uuid.UUID,
    load_name: str,
    invoice_customers: dict[str, str],
) -> tuple[list[dict[str, Any]], int]:
    payloads: list[dict[str, Any]] = []
    rejected = 0
    seen: set[str] = set()
    for row in rows:
        status = _text(row.get("status"), 64).upper()
        if status and status != "SUCCESSFUL":
            rejected += 1
            continue
        payment_id = _text(row.get("id"), 128)
        invoice_id = _text(row.get("invoice_id"), 128)
        customer_id = invoice_customers.get(invoice_id, "")
        if not payment_id or not invoice_id or not customer_id or payment_id in seen:
            rejected += 1
            continue
        seen.add(payment_id)
        amount, currency = _money(row.get("amount"))
        payloads.append(
            {
                "organization_id": organization_id,
                "payment_id": payment_id,
                "invoice_id": invoice_id,
                "customer_id": customer_id,
                "payment_date": _day(row.get("date")),
                "payment_amount": amount.quantize(Decimal("0.01")) if amount is not None else None,
                "payment_method": None,
                "currency": currency or None,
                "load_name": load_name,
            }
        )
    return payloads, rejected


def _statement_pair(account_type: str, subtype: str) -> tuple[str, str]:
    kind = account_type.upper()
    sub = subtype.lower()
    if kind == "INCOME":
        return "income_statement", "revenue"
    if kind == "EXPENSE":
        if "cost of" in sub or sub in {"cogs", "cost of goods sold"}:
            return "income_statement", "cogs"
        return "income_statement", "opex"
    if kind in {"ASSET", "LIABILITY", "EQUITY"}:
        return "balance_sheet", kind.lower()
    return "income_statement", "uncategorized"


def _signed_amount(amount: Decimal, side: str, account_type: str) -> Decimal:
    magnitude = abs(amount)
    credit_positive = account_type.upper() in _CREDIT_POSITIVE
    if side == "CREDIT":
        signed = magnitude if credit_positive else -magnitude
    elif side == "DEBIT":
        signed = -magnitude if credit_positive else magnitude
    else:
        raise ValueError(side)
    return signed.quantize(Decimal("0.01"))


def gl_line_payloads(
    entries: list[dict[str, Any]],
    *,
    accounts: dict[str, dict[str, str]],
    subsidiaries: dict[str, dict[str, str]],
    organization_id: uuid.UUID,
    load_name: str,
    month: str,
) -> list[dict[str, Any]]:
    """One journal line per row. Elimination subsidiaries are left out."""
    out: list[dict[str, Any]] = []
    for entry in entries:
        posted = _day(entry.get("date"))
        if posted is None or posted.isoformat()[:7] != month:
            continue
        subsidiary_id = _text(entry.get("subsidiary_id"), 64)
        subsidiary = subsidiaries.get(subsidiary_id) or {}
        if _text(subsidiary.get("type"), 32).upper() == "ELIMINATION":
            continue
        subsidiary_name = _text(subsidiary.get("name"), 128)
        currency = _text(entry.get("currency"), 3)
        entry_id = _text(entry.get("id"), 64)
        for item in entry.get("items") or []:
            if not isinstance(item, dict):
                continue
            amount, line_currency = _money(item.get("amount"))
            if amount is None or amount == 0:
                continue
            account_id = _text(item.get("account_id"), 64)
            account = accounts.get(account_id) or {}
            account_type = _text(account.get("type"), 32)
            account_number = _text(account.get("code") or item.get("account_code"), 64)
            if not account_number:
                continue
            side = _text(item.get("side"), 16).upper()
            if side not in {"DEBIT", "CREDIT"}:
                continue
            statement_name, category = _statement_pair(account_type, _text(account.get("subtype"), 128))
            line_id = _text(item.get("id"), 64)
            out.append(
                {
                    "organization_id": organization_id,
                    "version": "Actual",
                    "period": posted,
                    "account_number": account_number,
                    "account_name": _text(account.get("name"), 512) or None,
                    "statement": statement_name,
                    "category": category,
                    "statement_category": category,
                    "department": "",
                    "cost_center": "",
                    "sub_department": "",
                    "vendor_id": _text(entry.get("vendor"), 128),
                    "vendor_name": None,
                    "source_file": load_name[:256],
                    "source_record_id": f"{entry_id}:{line_id}"[:256],
                    "amount": _signed_amount(amount, side, account_type),
                    "currency": (line_currency or currency)[:3] or None,
                    "subsidiary": subsidiary_name,
                    "source_system": SYSTEM,
                    "notes": None,
                    "load_name": load_name,
                }
            )
    return out


def _guard_org(organization_id: uuid.UUID) -> None:
    if organization_id == DEMO_ORG_ID:
        raise ValueError("Rillet cannot write the company already on the board.")


def _known_customer_ids(db: Session, organization_id: uuid.UUID) -> set[str]:
    rows = db.execute(
        text("select customer_id from actual_customers where organization_id = :organization_id"),
        {"organization_id": organization_id},
    ).scalars()
    return {str(row) for row in rows if row}


def _invoice_customers(db: Session, organization_id: uuid.UUID) -> dict[str, str]:
    rows = db.execute(
        text("select invoice_id, customer_id from actual_invoices where organization_id = :organization_id"),
        {"organization_id": organization_id},
    ).all()
    return {str(invoice_id): str(customer_id) for invoice_id, customer_id in rows if invoice_id and customer_id}


def _jsonable(value: Any) -> Any:
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    return value


def _clear_load(db: Session, organization_id: uuid.UUID, *, dataset: str, load_name: str) -> None:
    _guard_org(organization_id)
    db.execute(
        text(
            "delete from warehouse_csv_rows "
            "where organization_id = :organization_id and source_filename = :load_name"
        ),
        {"organization_id": organization_id, "load_name": load_name},
    )
    table = LANDING_TABLES.get(dataset)
    if table == "gl_actuals":
        ensure_load_name_column(db, "gl_actuals")
        db.execute(
            text(
                "delete from gl_actuals "
                "where organization_id = :organization_id and load_name = :load_name "
                "and version = 'Actual' and source_system = :source_system"
            ),
            {"organization_id": organization_id, "load_name": load_name, "source_system": SYSTEM},
        )
        return
    if table:
        db.execute(
            text(
                f'delete from "{table}" '
                "where organization_id = :organization_id and source_filename = :load_name"
            ),
            {"organization_id": organization_id, "load_name": load_name},
        )


def _account_index(rows: list[dict[str, Any]]) -> dict[str, dict[str, str]]:
    index: dict[str, dict[str, str]] = {}
    for row in rows:
        account_id = _text(row.get("id"), 64)
        if not account_id:
            continue
        index[account_id] = {
            "code": _text(row.get("code"), 64),
            "name": _text(row.get("name"), 512),
            "type": _text(row.get("type"), 32),
            "subtype": _text(row.get("subtype"), 128),
        }
    return index


def _subsidiary_index(rows: list[dict[str, Any]]) -> dict[str, dict[str, str]]:
    index: dict[str, dict[str, str]] = {}
    for row in rows:
        subsidiary_id = _text(row.get("id"), 64)
        if not subsidiary_id:
            continue
        index[subsidiary_id] = {
            "name": _text(row.get("trade_name") or row.get("legal_name"), 128),
            "type": _text(row.get("type"), 32),
        }
    return index


def _collect(
    client: RilletClient,
    dataset: str,
    *,
    organization_id: uuid.UUID,
    load_name: str,
    period: str,
    db: Session,
) -> tuple[list[dict[str, Any]], int]:
    if dataset == "Customers":
        return customer_payloads(
            client.list_all("/customers", "customers"),
            organization_id=organization_id,
            load_name=load_name,
        )
    if dataset == "Invoices":
        return invoice_payloads(
            client.list_all("/invoices", "invoices"),
            organization_id=organization_id,
            load_name=load_name,
            known_customers=_known_customer_ids(db, organization_id),
        )
    if dataset == "Subscriptions":
        return subscription_payloads(
            client.list_all("/contracts", "contracts"),
            organization_id=organization_id,
            load_name=load_name,
            known_customers=_known_customer_ids(db, organization_id),
        )
    if dataset == "Payments":
        return payment_payloads(
            client.list_all("/invoice-payments", "payments"),
            organization_id=organization_id,
            load_name=load_name,
            invoice_customers=_invoice_customers(db, organization_id),
        )
    if dataset != "General ledger":
        raise ValueError("Choose a dataset Rillet can load.")
    start, last = _month_bounds(period)
    entries = client.list_all(
        "/journal-entries",
        "journal_entries",
        {"date.gte": start.isoformat(), "date.lte": last.isoformat()},
    )
    return (
        gl_line_payloads(
            entries,
            accounts=_account_index(client.list_all("/accounts", "accounts")),
            subsidiaries=_subsidiary_index(client.list_all("/subsidiaries", "subsidiaries")),
            organization_id=organization_id,
            load_name=load_name,
            month=period,
        ),
        0,
    )


def _store(db: Session, organization_id: uuid.UUID, *, dataset: str, load_name: str, payloads: list[dict[str, Any]]) -> None:
    _guard_org(organization_id)
    kind = KIND_FOR_DATASET[dataset]
    warehouse = []
    for index, row in enumerate(payloads, start=1):
        warehouse.append(
            {
                "organization_id": organization_id,
                "csv_kind": kind,
                "source_filename": load_name,
                "source_row_number": index,
                "payload": json.dumps({key: _jsonable(value) for key, value in row.items() if key != "organization_id"}),
            }
        )
    if warehouse:
        db.execute(
            text(
                "insert into warehouse_csv_rows "
                "(organization_id, csv_kind, source_filename, source_row_number, payload) "
                "values (:organization_id, :csv_kind, :source_filename, :source_row_number, cast(:payload as jsonb))"
            ),
            warehouse,
        )
    table = LANDING_TABLES.get(dataset)
    if table == "gl_actuals":
        ensure_load_name_column(db, "gl_actuals")
        if not payloads:
            return
        db.execute(
            text(
                "insert into gl_actuals ("
                "organization_id, version, period, account_number, account_name, statement, category, "
                "statement_category, department, cost_center, sub_department, vendor_id, source_file, "
                "source_record_id, amount, currency, subsidiary, source_system, load_name"
                ") values ("
                ":organization_id, :version, :period, :account_number, :account_name, :statement, :category, "
                ":statement_category, :department, :cost_center, :sub_department, :vendor_id, :source_file, "
                ":source_record_id, :amount, :currency, :subsidiary, :source_system, :load_name)"
            ),
            payloads,
        )
        return
    if dataset == "Customers" and payloads:
        db.execute(
            text(
                "insert into actual_customers "
                "(organization_id, source_row_number, source_filename, customer_id, customer_name, status, source_crm) "
                "values (:organization_id, :source_row_number, :source_filename, :customer_id, :customer_name, :status, :source_crm)"
            ),
            [
                {
                    "organization_id": organization_id,
                    "source_row_number": index,
                    "source_filename": load_name,
                    "customer_id": row["customer_id"],
                    "customer_name": row["customer_name"],
                    "status": row.get("status"),
                    "source_crm": SYSTEM,
                }
                for index, row in enumerate(payloads, start=1)
            ],
        )
    elif dataset == "Invoices" and payloads:
        db.execute(
            text(
                "insert into actual_invoices "
                "(organization_id, source_row_number, source_filename, version, invoice_id, customer_id, "
                "invoice_period, invoice_date, due_date, invoice_amount, payment_status, currency) "
                "values (:organization_id, :source_row_number, :source_filename, 'Actual', :invoice_id, :customer_id, "
                ":invoice_period, :invoice_date, :due_date, :invoice_amount, :payment_status, :currency)"
            ),
            [
                {
                    "organization_id": organization_id,
                    "source_row_number": index,
                    "source_filename": load_name,
                    "invoice_id": row["invoice_id"],
                    "customer_id": row["customer_id"],
                    "invoice_period": row.get("invoice_period"),
                    "invoice_date": row.get("invoice_date"),
                    "due_date": row.get("due_date"),
                    "invoice_amount": row.get("invoice_amount"),
                    "payment_status": row.get("payment_status"),
                    "currency": row.get("currency"),
                }
                for index, row in enumerate(payloads, start=1)
            ],
        )
    elif dataset == "Payments" and payloads:
        db.execute(
            text(
                "insert into actual_customer_payments "
                "(organization_id, source_row_number, source_filename, version, customer_payment_id, "
                "customer_id, invoice_id, payment_date, amount, payment_method, currency) "
                "values (:organization_id, :source_row_number, :source_filename, 'Actual', :payment_id, "
                ":customer_id, :invoice_id, :payment_date, :payment_amount, :payment_method, :currency)"
            ),
            [
                {
                    "organization_id": organization_id,
                    "source_row_number": index,
                    "source_filename": load_name,
                    **{
                        key: row.get(key)
                        for key in (
                            "payment_id",
                            "customer_id",
                            "invoice_id",
                            "payment_date",
                            "payment_amount",
                            "payment_method",
                            "currency",
                        )
                    },
                }
                for index, row in enumerate(payloads, start=1)
            ],
        )


def import_rillet_dataset(db: Session, *, dataset: str, as_of_period: str) -> dict[str, Any]:
    from app.services.close_context.close_workflow_service import record_load_receipt

    if dataset not in DATASETS:
        raise ValueError("Choose a dataset Rillet can load.")
    _month_bounds(as_of_period)
    client = rillet_client()
    org = ensure_sandbox_org(db, close_month=as_of_period)
    _guard_org(org.id)
    load_name = load_display_name(SYSTEM, dataset, as_of_period)
    payloads, rejected = _collect(
        client,
        dataset,
        organization_id=org.id,
        load_name=load_name,
        period=as_of_period,
        db=db,
    )
    _clear_load(db, org.id, dataset=dataset, load_name=load_name)
    _store(db, org.id, dataset=dataset, load_name=load_name, payloads=payloads)
    status = "partial" if rejected else "complete"
    receipt = record_load_receipt(
        db,
        organization_id=org.id,
        as_of_period=as_of_period,
        source="rillet",
        status=status,
        rows_staged=len(payloads) + rejected,
        rows_applied=len(payloads),
        rows_rejected=rejected,
        entity_type=dataset,
        filename=load_name,
        error_summary=None
        if not rejected
        else {"message": "Some rows were skipped. Load customers before invoices and contracts, and invoices before payments."},
    )
    db.commit()
    message = f"Loaded {len(payloads)} rows into {SANDBOX_NAME} as {load_name}."
    if rejected:
        message += f" {rejected} skipped."
    return {
        "ok": True,
        "organization_id": str(org.id),
        "organization_name": SANDBOX_NAME,
        "load_name": load_name,
        "dataset": dataset,
        "applied": len(payloads),
        "rejected": rejected,
        "receipt_id": str(receipt.id),
        "message": message,
    }


def remove_sandbox_load(db: Session, *, dataset: str | None, as_of_period: str, scope: str) -> dict[str, Any]:
    from app.services.close_context.close_workflow_service import record_load_receipt

    _month_bounds(as_of_period)
    if scope == "name":
        if dataset not in DATASETS:
            raise ValueError("Choose a dataset Rillet can remove.")
        names = [load_display_name(SYSTEM, dataset, as_of_period)]
        datasets = [dataset]
    elif scope == "system":
        datasets = list(DATASETS)
        names = [load_display_name(SYSTEM, item, as_of_period) for item in datasets]
    else:
        raise ValueError("Scope must be name or system.")
    org = ensure_sandbox_org(db, close_month=as_of_period)
    _guard_org(org.id)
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
