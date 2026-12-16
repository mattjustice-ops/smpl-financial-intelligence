"""Rillet sandbox rows keep Rillet's own amounts and skip rows that do not belong."""

from __future__ import annotations

import uuid
from decimal import Decimal

from app.services.rillet.client import api_base_for_key
from app.services.rillet.sandbox_import import (
    customer_payloads,
    gl_line_payloads,
    invoice_payloads,
    payment_payloads,
    subscription_payloads,
)


def test_sandbox_key_uses_the_sandbox_host() -> None:
    assert api_base_for_key("sandbox_example").endswith("sandbox.api.rillet.com")
    assert "sandbox" not in api_base_for_key("live_example")


def test_customer_rows_carry_the_load_name() -> None:
    rows, rejected = customer_payloads(
        [{"id": "c1", "name": "Northwind"}, {"id": "", "name": "Missing"}],
        organization_id=uuid.uuid4(),
        load_name="Rillet · Customers · 2026-06",
    )
    assert rejected == 1
    assert rows[0]["customer_id"] == "c1"
    assert rows[0]["customer_name"] == "Northwind"
    assert rows[0]["status"] is None
    assert rows[0]["source_crm"] == "Rillet"


def test_invoice_without_a_loaded_customer_is_skipped() -> None:
    rows, rejected = invoice_payloads(
        [
            {
                "id": "inv-1",
                "customer_id": "c-missing",
                "invoice_date": "2026-06-15",
                "total": {"amount": "10.00", "currency": "USD"},
            }
        ],
        organization_id=uuid.uuid4(),
        load_name="Rillet · Invoices · 2026-06",
        known_customers=set(),
    )
    assert rows == []
    assert rejected == 1


def test_recurring_contract_becomes_monthly_arr() -> None:
    rows, rejected = subscription_payloads(
        [
            {
                "id": "con-1",
                "customer_id": "c1",
                "start_date": "2026-01-01",
                "end_date": "2026-12-31",
                "status": "ACTIVE",
                "invoicing": {"interval": "MONTHLY"},
                "total_value": {"amount": "999999.00", "currency": "USD"},
                "items": [
                    {
                        "quantity": "2",
                        "price": {
                            "type": "FIXED_RECURRING",
                            "interval_months": 1,
                            "amount": {"amount": "100.00", "currency": "USD"},
                        },
                    }
                ],
            }
        ],
        organization_id=uuid.uuid4(),
        load_name="Rillet · Subscriptions · 2026-06",
        known_customers={"c1"},
    )
    assert rejected == 0
    assert rows[0]["current_mrr"] == Decimal("200.00")
    assert rows[0]["current_arr"] == Decimal("2400.00")
    assert rows[0]["billing_cadence"] == "MONTHLY"


def test_unsuccessful_payment_is_skipped() -> None:
    rows, rejected = payment_payloads(
        [{"id": "pay-1", "invoice_id": "inv-1", "status": "FAILED", "amount": {"amount": "5.00", "currency": "USD"}}],
        organization_id=uuid.uuid4(),
        load_name="Rillet · Payments · 2026-06",
        invoice_customers={"inv-1": "c1"},
    )
    assert rows == []
    assert rejected == 1


def test_gl_credit_to_income_is_positive_and_elimination_is_left_out() -> None:
    org = uuid.uuid4()
    rows = gl_line_payloads(
        [
            {
                "id": "je-1",
                "date": "2026-06-30",
                "currency": "USD",
                "subsidiary_id": "sub-uk",
                "items": [
                    {
                        "id": "line-1",
                        "account_id": "acct-rev",
                        "account_code": "40110",
                        "side": "CREDIT",
                        "amount": {"amount": "100.00", "currency": "USD"},
                    },
                    {
                        "id": "line-2",
                        "account_id": "acct-exp",
                        "account_code": "6000",
                        "side": "DEBIT",
                        "amount": {"amount": "40.00", "currency": "USD"},
                    },
                ],
            },
            {
                "id": "je-elim",
                "date": "2026-06-30",
                "currency": "USD",
                "subsidiary_id": "sub-elim",
                "items": [
                    {
                        "id": "line-e",
                        "account_id": "acct-rev",
                        "side": "CREDIT",
                        "amount": {"amount": "999.00", "currency": "USD"},
                    }
                ],
            },
        ],
        accounts={
            "acct-rev": {"code": "40110", "name": "Revenue", "type": "INCOME", "subtype": "Revenue"},
            "acct-exp": {"code": "6000", "name": "Salaries", "type": "EXPENSE", "subtype": "Operating Expense"},
        },
        subsidiaries={
            "sub-uk": {"name": "smplai Sandbox UK", "type": "LEGAL_ENTITY"},
            "sub-elim": {"name": "Elimination", "type": "ELIMINATION"},
        },
        organization_id=org,
        load_name="Rillet · General ledger · 2026-06",
        month="2026-06",
    )
    assert len(rows) == 2
    revenue = next(row for row in rows if row["account_number"] == "40110")
    expense = next(row for row in rows if row["account_number"] == "6000")
    assert revenue["amount"] == Decimal("100.00")
    assert revenue["category"] == "revenue"
    assert revenue["subsidiary"] == "smplai Sandbox UK"
    assert revenue["source_system"] == "Rillet"
    assert expense["amount"] == Decimal("40.00")
    assert expense["category"] == "opex"
