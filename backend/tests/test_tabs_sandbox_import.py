"""Tabs rows keep the customer, contract, and item, and are checked against Tabs' own reports."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest

from app.services.rillet.sandbox_import import DEMO_ORG_ID
from app.services.tabs import sandbox_import as tabs
from app.services.tabs.client import TabsClient, TabsError

CUSTOMERS = {"c1": {"name": "Northwind", "currency": "USD"}}
CONTRACTS = {"k1": {"id": "k1", "customerId": "c1", "name": "Order form"}}


def _term(**over):
    return {
        "billingTermId": "t1",
        "contractId": "k1",
        "name": "Platform",
        "billingStartDate": "2026-01-01T00:00:00.000Z",
        "billingEndDate": "2027-01-01T00:00:00.000Z",
        "interval": "MONTH",
        "intervalFrequency": 1,
        "billingType": "FLAT",
        "pricingType": "SIMPLE",
        "quantity": 1,
        "includeInArr": True,
        "pricing": [{"tier": 0, "amount": 4000, "amountType": "TOTAL_INVOICE", "tierMinimum": 0}],
        "discounts": [],
        **over,
    }


def _items(term, month_end):
    rows, rejected = tabs.contract_item_payloads([term], contracts=CONTRACTS, customers=CUSTOMERS, month_end=month_end)
    assert rejected == 0
    return rows[0]


@pytest.mark.parametrize(
    ("term", "monthly"),
    [
        (_term(), Decimal(4000)),
        (_term(interval="YEAR", pricing=[{"amount": 48000, "amountType": "TOTAL_INVOICE"}]), Decimal(4000)),
        (
            _term(
                intervalFrequency=6,
                pricing=[{"amount": 30000, "amountType": "TOTAL_INVOICE"}],
                discounts=[{"type": "PERCENTAGE", "amount": "0.15"}],
            ),
            Decimal(4250),
        ),
        (_term(billingType="UNIT", currentSeatCount=40, pricing=[{"amount": 85, "amountType": "PER_ITEM"}]), Decimal(3400)),
    ],
)
def test_fixed_items_become_a_monthly_amount(term, monthly) -> None:
    assert tabs.monthly_amount(term) == (monthly, "fixed")


def test_usage_one_time_and_tiered_items_have_no_mrr() -> None:
    assert tabs.monthly_amount(_term(billingType="UNIT", eventTypeId="e1")) == (None, "usage")
    assert tabs.monthly_amount(_term(commitmentBillingTermType="OVERAGE")) == (None, "usage")
    assert tabs.monthly_amount(_term(interval="NONE")) == (None, "one-time")
    assert tabs.monthly_amount(_term(pricingType="TIERED")) == (None, "not calculated")


def test_item_dates_decide_the_month_and_the_end_date_is_the_last_day_it_runs() -> None:
    assert _items(_term(), date(2025, 12, 31))["status"] == "not started"
    december = _items(_term(), date(2026, 12, 31))
    assert december["status"] == "active"
    assert december["end_date"] == date(2026, 12, 31)
    assert december["current_arr"] == Decimal("48000.00")
    january = _items(_term(), date(2027, 1, 31))
    assert january["status"] == "ended"
    assert january["current_mrr"] is None
    assert _items(_term(terminatedAt="2026-06-30T00:00:00.000Z"), date(2026, 7, 31))["status"] == "ended"


def test_prepaid_commitment_counts_in_arr_and_an_excluded_item_does_not() -> None:
    assert _items(_term(includeInArr=False, commitmentBillingTermType="PREPAID"), date(2026, 7, 31))["current_mrr"] == 4000
    excluded = _items(_term(includeInArr=False), date(2026, 7, 31))
    assert excluded["current_mrr"] is None
    assert excluded["monthly_amount"] == 4000


def test_only_issued_invoices_in_the_month_load() -> None:
    def invoice(number, status, day):
        return {"id": number, "customerId": "c1", "status": status, "issueDate": f"{day}T00:00:00.000Z", "total": 100}

    rows, rejected, left_out = tabs.invoice_payloads(
        [
            invoice("a", "SENT", "2026-07-01"),
            invoice("b", "DRAFT", "2026-07-01"),
            invoice("c", "VOID", "2026-07-31"),
            invoice("d", "PAID", "2026-08-01"),
        ],
        customers=CUSTOMERS,
        period="2026-07",
    )
    assert [row["invoice_id"] for row in rows] == ["a"]
    assert (rejected, left_out) == (0, 2)


def test_refunds_and_failed_payments_are_not_cash() -> None:
    def payment(number, status, kind):
        return {"id": number, "invoiceId": "a", "status": status, "type": kind, "receivedAt": "2026-07-09T10:00:00Z", "total": 5}

    rows, rejected, left_out = tabs.payment_payloads(
        [payment("p1", "COMPLETED", "MANUAL"), payment("p2", "FAILED", "STRIPE"), payment("p3", "COMPLETED", "REFUND")],
        invoice_customers={"a": "c1"},
        customers=CUSTOMERS,
        period="2026-07",
    )
    assert [row["customer_payment_id"] for row in rows] == ["p1"]
    assert (rejected, left_out) == (0, 2)


def test_revenue_keeps_the_item_and_only_the_month() -> None:
    rows, rejected = tabs.revenue_item_payloads(
        [
            {
                "id": "o1",
                "contractId": "k1",
                "name": "API calls",
                "recognizedRevenue": [{"timeframe": "2026-07", "total": "40202.87"}, {"timeframe": "2026-08", "total": "9"}],
            }
        ],
        contracts=CONTRACTS,
        customers=CUSTOMERS,
        period="2026-07",
    )
    assert rejected == 0
    assert (rows[0]["item_name"], rows[0]["recognized_revenue"]) == ("API calls", Decimal("40202.87"))


def test_a_difference_from_the_tabs_report_is_named_not_adjusted() -> None:
    rows = [{"customer_id": "c1", "customer_name": "Northwind", "current_arr": Decimal("100")}]
    check = tabs.compare_to_report(rows, "current_arr", [{"customer": {"id": "c1", "name": "Northwind"}, "total": 120}])
    assert check["ties"] is False
    assert check["differences"] == [{"customer": "Northwind", "loaded": "100", "tabs_report": "120"}]
    assert "Different: Northwind." in tabs._check_message("Contract items", check)


def test_a_month_ends_on_its_last_day() -> None:
    assert tabs._month_bounds("2026-12") == (date(2026, 12, 1), date(2026, 12, 31))
    assert tabs._month_bounds("2027-02") == (date(2027, 2, 1), date(2027, 2, 28))


def test_every_write_stays_out_of_the_ledger_and_the_board_company() -> None:
    ran: list[str] = []

    class _DB:
        def execute(self, statement, params=None):
            ran.append(str(statement))

    org = uuid.uuid4()
    for dataset in tabs.DATASETS:
        row = {name: None for name in tabs.LANDING_COLUMNS.get(dataset, ("item_name",))}
        tabs._clear_load(_DB(), org, dataset=dataset, load_name="n")
        tabs._store(_DB(), org, dataset=dataset, load_name="n", rows=[row])
    assert ran and not any("gl_actuals" in sql or "budget" in sql or "forecast" in sql for sql in ran)
    with pytest.raises(ValueError):
        tabs._store(_DB(), DEMO_ORG_ID, dataset="Customers", load_name="n", rows=[])


def test_a_short_list_is_an_error_not_a_partial_load(monkeypatch) -> None:
    pages = iter([{"data": [{"id": 1}], "totalItems": 2}, {"data": [], "totalItems": 2}])
    client = TabsClient("key")
    monkeypatch.setattr(client, "get", lambda *_a, **_k: next(pages))
    with pytest.raises(TabsError):
        client.list_all("/v3/customers", page_size=1)
