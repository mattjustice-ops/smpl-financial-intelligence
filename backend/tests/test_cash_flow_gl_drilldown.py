"""Cash flow drill-down: the GL accounts behind a cash walk line add to that line."""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.services.dashboard import cash_flow_gl_drilldown_service as svc
from app.services.reporting import cash_walk_gl

ORG = "11111111-1111-1111-1111-111111111111"


def _account(number: str, name: str, amount: str) -> dict:
    return {"account_number": number, "account_name": name, "account_group": "", "department": "",
            "amount": Decimal(amount)}


def _walk(monkeypatch: pytest.MonkeyPatch, accounts: dict[str, list[dict]]) -> list[tuple[str, str]]:
    calls: list[tuple[str, str]] = []

    def read(_db, _org, scenario, period):
        calls.append((scenario, period))
        return accounts

    monkeypatch.setattr(cash_walk_gl, "walk_accounts", read)
    return calls


def _drill(session: Session, waterfall_type: str, expected: str | None = None, period: str = "2026-06"):
    return svc.cash_flow_drilldown(
        session, uuid.UUID(ORG), scenario="Actual", period=period, waterfall_type=waterfall_type,
        expected_amount=None if expected is None else Decimal(expected),
    )


def test_every_walk_line_can_be_opened_and_balances_cannot() -> None:
    from app.services.dashboard.waterfall_attribution_service import CASH_WALK_TYPES

    names = {waterfall_type for waterfall_type, _line, _sign in CASH_WALK_TYPES}
    assert names - svc.CASH_BALANCE_TYPES == svc.CASH_DRILLDOWN_TYPES


def test_commission_cash_opens_to_its_gl_accounts(monkeypatch: pytest.MonkeyPatch) -> None:
    _walk(monkeypatch, {"commission": [
        _account("6200", "Sales Commissions", "-190559.25"),
        _account("6210", "Sales Commissions - Expensed", "-129346.41"),
        _account("1250", "Deferred Commissions - Current", "-17569.81"),
        _account("1550", "Deferred Commissions - Noncurrent", "-13422.22"),
    ]})
    res = _drill(Session(create_engine("sqlite://")), "commission_cash_out", "-350897.69")
    assert res.signed_total == Decimal("-350897.69")
    assert [v.status for v in res.validation] == ["pass"]
    assert {line.source_table for line in res.lines} == {"gl_actuals"}
    assert res.message == svc.CASH_LINE_NOTE


def test_a_line_with_no_entries_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    _walk(monkeypatch, {})
    res = _drill(Session(create_engine("sqlite://")), "financing")
    assert res.lines == []
    assert not res.drilldown_available
    assert "no entries" in (res.message or "")


def _vendor_db() -> Session:
    session = Session(create_engine("sqlite://"))
    session.execute(text("create table actual_vendor_payments (organization_id text, vendor_payment_id text, "
                         "period text, vendor_id text, vendor_name text, expense_category text, payment_date text, "
                         "amount text, bill_id text, due_date text, payment_method text, days_past_due text)"))
    payments = [
        ("VP-1", "2026-06", "Amazon Web Services", "2026-06-04", "1200.00", "B-1", "2026-06-04", "0"),
        ("VP-2", "2026-06", "Summit Events Group", "2026-06-18", "500.00", "B-2", "2026-06-01", "17"),
        ("VP-3", "2026-06", "Brennan Cole LLP", "2026-06-25", "300.00", "B-3", "2026-06-20", "5"),
        ("VP-5", "2026-05", "Datadog", "2026-05-28", "999.00", "B-5", "2026-05-28", "0"),
    ]
    for row in payments:
        session.execute(text("insert into actual_vendor_payments values (:o, :id, :p, 'V', :n, 'Software', :pd, :a, :b, "
                             ":due, 'ACH', :late)"),
                        dict(zip(("id", "p", "n", "pd", "a", "b", "due", "late"), row), o=ORG))
    return session


def test_vendor_cash_is_the_gl_and_the_payment_file_only_names_late_bills(monkeypatch: pytest.MonkeyPatch) -> None:
    _walk(monkeypatch, {"vendor": [
        _account("6410", "Cloud Infrastructure", "-2500.00"), _account("2000", "Accounts Payable", "400.00"),
    ]})
    res = _drill(_vendor_db(), "vendor_cash_out", "-2100.00")
    assert [line.account_number for line in res.lines] == ["6410", "2000"]
    assert res.signed_total == Decimal("-2100.00")
    assert [v.status for v in res.validation] == ["pass"]
    assert res.message == (
        f"{svc.CASH_LINE_NOTE} 2 of 3 vendor payments in 2026-06 were past due ($800, up to 17 days late): "
        "Summit Events Group, Brennan Cole LLP."
    )
    assert _drill(_vendor_db(), "vendor_cash_out", period="2026-05").message == svc.CASH_LINE_NOTE


def test_cash_counts_read_each_month_once_and_name_it(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _walk(monkeypatch, {"payroll": [_account("6000", "Salaries", "-10")]})
    notes: list[str] = []
    token = svc.bind_cash_count_note(notes.append)
    try:
        counts = svc.cash_flow_gl_detail_counts(
            Session(create_engine("sqlite://")), uuid.UUID(ORG),
            scenario="Actual", start_period="2026-08", end_period="2026-09",
        )
    finally:
        svc.reset_cash_count_note(token)
    assert calls == [("Actual", "2026-08"), ("Actual", "2026-09")]
    assert counts == {("Actual", "2026-08", "payroll_cash_out"): 1, ("Actual", "2026-09", "payroll_cash_out"): 1}
    assert notes == ["Counting Actual cash for August 2026.", "Counting Actual cash for September 2026."]
