"""A saved forecast version keeps department and account GL on its reporting copy."""

from __future__ import annotations

import inspect
import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.models.demo_finance import GlActual
from app.services.forecast_gl_detail import service as forecast_gl_detail_service
from app.services.forecast_version_gl import (
    detail_foots_income,
    footing_lines,
    version_detail_problems,
    write_version_gl_detail,
)
from app.services.reporting.gl_income_statement import fetch_gl_pl_rows_for_book


def test_detail_foots_when_department_rows_equal_the_saved_statement() -> None:
    income = [{"period": "2026-10", "sales_and_marketing": "100", "research_and_development": "40", "general_and_administrative": "20"}]
    detail = [
        {"period": "2026-10", "line_type": "sm", "department": "Marketing", "gl_account": "Paid Search", "forecast_amount": "60"},
        {"period": "2026-10", "line_type": "sm", "department": "Sales", "gl_account": "Salaries", "forecast_amount": "40"},
        {"period": "2026-10", "line_type": "rd", "department": "R&D", "gl_account": "Salaries", "forecast_amount": "40"},
        {"period": "2026-10", "line_type": "ga", "department": "G&A", "gl_account": "Salaries", "forecast_amount": "20"},
    ]
    assert detail_foots_income(detail, income)
    assert footing_lines(detail, income)["2026-10"] == {"sm", "rd", "ga"}


def test_detail_that_does_not_equal_the_statement_does_not_foot() -> None:
    income = [{"period": "2026-10", "sales_and_marketing": "100"}]
    detail = [{"period": "2026-10", "line_type": "sm", "department": "Marketing", "gl_account": "Paid Search", "forecast_amount": "80"}]
    assert not detail_foots_income(detail, income)
    assert footing_lines(detail, income) == {}


def test_version_problems_name_the_line_and_the_missing_field() -> None:
    row = {
        "period": "2026-10",
        "line_type": "sm",
        "department": "Marketing",
        "account_number": "6300",
        "account_name": "Paid Search",
        "expense_type": "Marketing Programs",
        "forecast_amount": "100",
    }
    income = [{"period": "2026-10", "sales_and_marketing": "100"}]
    assert version_detail_problems({"forecast_income_statement": income, "forecast_gl_detail": [row]}) == []
    short = version_detail_problems(
        {"forecast_income_statement": income, "forecast_gl_detail": [{**row, "forecast_amount": "80"}]}
    )
    assert short == ["2026-10 Sales & Marketing: the accounts do not equal the income statement."]
    blank = version_detail_problems(
        {"forecast_income_statement": income, "forecast_gl_detail": [{**row, "expense_type": ""}]}
    )
    assert blank == ["2026-10 Paid Search: no expense type."]


def test_copy_gl_detail_does_not_sync_onto_the_live_forecast() -> None:
    source = inspect.getsource(forecast_gl_detail_service.sync_forecast_gl_detail_to_gl_actuals)
    assert 'scenario.lower() != "forecast"' in source
    assert 'GlActual.version == "Forecast"' in source


def test_version_copy_keeps_department_rows_that_foot(monkeypatch) -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine, tables=[GlActual.__table__])
    session = sessionmaker(bind=engine)()
    org = uuid.uuid4()
    copy = "Forecast:copy"
    session.add(
        GlActual(
            organization_id=org,
            period=date(2026, 10, 1),
            version=copy,
            account_number="6000",
            account_name="Sales and Marketing",
            statement="Income Statement",
            statement_category="Operating Expense",
            account_group="S&M",
            expense_type="Operating Expense",
            department="",
            cost_center="",
            sub_department="",
            vendor_id="",
            source_file="engine.csv",
            source_record_id="stmt-1",
            amount=Decimal("100"),
            currency="USD",
            subsidiary="US Parent",
            source_system="engine_ledger",
        )
    )
    session.commit()
    written = write_version_gl_detail(
        session,
        org,
        copy,
        {
            "forecast_income_statement": [{"period": "2026-10", "sales_and_marketing": "100"}],
            "forecast_gl_detail": [
                {"period": "2026-10", "line_type": "sm", "department": "Marketing", "gl_account": "Paid Search", "forecast_amount": "60"},
                {"period": "2026-10", "line_type": "sm", "department": "Sales", "gl_account": "Salaries", "forecast_amount": "40"},
            ],
        },
    )
    assert written == 2
    rows = session.scalars(select(GlActual).where(GlActual.organization_id == org, GlActual.version == copy)).all()
    names = sorted(row.account_name for row in rows)
    assert names == ["Paid Search", "Salaries"]
    assert {row.department for row in rows} == {"Marketing", "Sales"}
    assert sum(row.amount for row in rows) == Decimal("100")


def test_revenue_depreciation_interest_and_tax_foot_to_the_saved_statement() -> None:
    income = [{
        "period": "2026-10",
        "revenue": "300",
        "depreciation_and_amortization": "10",
        "interest_expense": "4",
        "tax_expense": "6",
    }]
    detail = [
        {"period": "2026-10", "line_type": "revenue", "department": "Revenue", "account_name": "Subscription Revenue", "forecast_amount": "200"},
        {"period": "2026-10", "line_type": "revenue", "department": "Revenue", "account_name": "Implementation & Onboarding Revenue", "forecast_amount": "20"},
        {"period": "2026-10", "line_type": "revenue", "department": "Revenue", "account_name": "Recurring Services Revenue", "forecast_amount": "80"},
        {"period": "2026-10", "line_type": "da", "department": "G&A", "account_name": "Depreciation and Amortization", "forecast_amount": "10"},
        {"period": "2026-10", "line_type": "interest", "department": "Finance", "account_name": "Interest Expense", "forecast_amount": "4"},
        {"period": "2026-10", "line_type": "tax", "department": "Finance", "account_name": "Tax Expense", "forecast_amount": "6"},
        {"period": "2026-10", "line_type": "bs", "statement": "Balance Sheet", "account_number": "1000", "account_name": "Cash", "forecast_amount": "-50"},
    ]
    assert footing_lines(detail, income)["2026-10"] == {"revenue", "da", "interest", "tax"}


def test_copy_keeps_balance_sheet_and_cash_accounts() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine, tables=[GlActual.__table__])
    session = sessionmaker(bind=engine)()
    org = uuid.uuid4()
    copy = "Forecast:copy"
    session.add(
        GlActual(
            organization_id=org,
            period=date(2026, 10, 1),
            version=copy,
            account_number="1600",
            account_name="Other Assets",
            statement="Balance Sheet",
            statement_category="Other Assets",
            account_group="Other Assets",
            expense_type="Other Assets",
            department="",
            cost_center="",
            sub_department="",
            vendor_id="",
            source_file="engine.csv",
            source_record_id="stmt-bs",
            amount=Decimal("-2132451.85"),
            currency="USD",
            subsidiary="US Parent",
            source_system="engine_ledger",
        )
    )
    session.commit()
    written = write_version_gl_detail(
        session,
        org,
        copy,
        {
            "forecast_income_statement": [{"period": "2026-10", "revenue": "300"}],
            "forecast_gl_detail": [
                {"period": "2026-10", "line_type": "revenue", "department": "Revenue", "account_number": "4000", "account_name": "Subscription Revenue", "forecast_amount": "300"},
                {"period": "2026-10", "line_type": "bs", "statement": "Balance Sheet", "account_number": "1000", "account_name": "Cash", "account_group": "Cash", "forecast_amount": "-120"},
                {"period": "2026-10", "line_type": "bs", "statement": "Balance Sheet", "account_number": "1600", "account_name": "Operating Lease Right-of-Use Assets", "account_group": "Other Assets", "forecast_amount": "0"},
                {"period": "2026-10", "line_type": "bs", "statement": "Balance Sheet", "account_number": "1250", "account_name": "Deferred Commissions - Current", "account_group": "Deferred Commissions", "forecast_amount": "40"},
            ],
        },
    )
    rows = session.scalars(select(GlActual).where(GlActual.organization_id == org, GlActual.version == copy)).all()
    names = sorted(row.account_name for row in rows)
    assert written == 4
    assert names == ["Cash", "Deferred Commissions - Current", "Operating Lease Right-of-Use Assets", "Subscription Revenue"]
    assert {row.account_number for row in rows} == {"1000", "1250", "1600", "4000"}


def test_book_read_does_not_follow_a_selected_copy(monkeypatch) -> None:
    seen: list[str] = []

    def _rows(db, organization_id, version):  # noqa: ANN001
        seen.append(version)
        return []

    monkeypatch.setattr("app.services.reporting.gl_income_statement._fetch_gl_pl_rows", _rows)
    monkeypatch.setattr(
        "app.api.deps.request_context.resolve_compare_gl_version",
        lambda version: "Forecast:selected" if version == "Forecast" else version,
    )
    fetch_gl_pl_rows_for_book(None, uuid.uuid4(), "Forecast")
    assert seen == ["Forecast"]
