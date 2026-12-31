"""What the engines need to save each planned line on its department, account and vendor."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.models.demo_finance import GlActual
from app.services.demo_csv.loader import BUDGET_TABLES_ON_THE_LEDGER, PROMOTABLE_BUDGET_TABLES
from app.services.forecast_version_gl import write_version_gl_detail
from app.services.reporting.board_workforce import _budget_totals
from app.services.reporting.engine_accounts import account_rows, vendor_shares
from app.services.workforce.legacy_headcount import LegacyHeadcountSnapshot, _load_physical_headcount_rows


def _gl(line: str, department: str, number: str, name: str, amount: float, **more: str) -> dict:
    category = {"cogs": "COGS"}.get(line, "Operating Expense")
    group = {"cogs": "Labor"}.get(line, "Labor")
    return {
        "statement": "Income Statement", "statement_category": category, "account_group": group,
        "expense_type": more.pop("expense_type", "Salaries and Wages"), "department": department,
        "account_number": number, "account_name": name, "amount": amount, **more,
    }


def test_vendor_shares_add_to_one_and_skip_accounts_without_a_vendor() -> None:
    rows = [
        _gl("cogs", "Engineering", "5000", "Cloud Hosting COGS", 300, vendor_id="V1", vendor_name="AWS"),
        _gl("cogs", "Engineering", "5000", "Cloud Hosting COGS", 100, vendor_id="V2", vendor_name="Datadog"),
        _gl("cogs", "Support", "5010", "Customer Support Labor COGS", 50, vendor_id="", vendor_name=""),
        _gl("sm", "Sales", "6220", "Sales Tools", 70, vendor_id="V9", vendor_name="CRM Co"),
    ]
    shares = vendor_shares(rows)
    assert [(s["vendor_name"], s["share"]) for s in shares] == [("AWS", 0.75), ("Datadog", 0.25)]


def test_run_rate_is_actual_through_the_close_and_forecast_after() -> None:
    def row(period: str, amount: float) -> dict:
        return {**_gl("sm", "Sales", "6100", "Base Salaries", amount), "period": period}

    severance = {**_gl("sm", "Sales", "6125", "Severance", 900, expense_type="Severance"), "period": "2026-03"}
    rows = account_rows(
        [row("2026-09", 30), row("2026-10", 999), severance],
        [row("2026-09", 999), row("2026-10", 60), row("2026-11", 90)],
        months=["2026-09", "2026-10", "2026-11"],
        as_of="2026-09",
    )
    assert {r["account_number"]: r["amount"] for r in rows} == {"6100": 60.0, "6125": 0.0}


def test_budget_accounts_and_vendors_reach_its_own_ledger_copy() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine, tables=[GlActual.__table__])
    session = sessionmaker(bind=engine)()
    org = uuid.uuid4()
    row = {"period": "2027-01", "statement": "Income Statement", "department": "Engineering", "account_number": "5000",
           "account_name": "Cloud Hosting COGS", "expense_type": "Cloud Hosting", "line_type": "cogs"}
    written = write_version_gl_detail(
        session, org, "Budget:a",
        {
            "budget_income_statement": [{"period": "2027-01", "revenue": "500", "cost_of_revenue": "100"}],
            "budget_gl_detail": [
                {**row, "vendor_id": "V1", "vendor_name": "AWS", "amount": "80"},
                {**row, "vendor_id": "V2", "vendor_name": "Datadog", "amount": "20"},
                {**row, "line_type": "revenue", "department": "Revenue", "account_number": "4000",
                 "account_name": "Subscription Revenue", "expense_type": "Revenue", "amount": "-500"},
            ],
        },
        scenario="budget",
    )
    rows = session.scalars(select(GlActual)).all()
    assert written == 3
    assert {(r.vendor_name, r.amount) for r in rows if r.account_number == "5000"} == {
        ("AWS", Decimal("80")), ("Datadog", Decimal("20"))
    }
    assert [r.amount for r in rows if r.account_number == "4000"] == [Decimal("-500")]
    assert {r.version for r in rows} == {"Budget:a"}
    assert {r.source_system for r in rows} == {"budget_version_gl"}


def test_budget_accounts_are_saved_with_the_version_and_loaded_to_the_ledger_only() -> None:
    assert "budget_gl_detail" in PROMOTABLE_BUDGET_TABLES
    assert "budget_gl_detail" in BUDGET_TABLES_ON_THE_LEDGER


def _snap(month: int, ending: int, source: str) -> LegacyHeadcountSnapshot:
    return LegacyHeadcountSnapshot(
        period=date(2027, month, 1), department="Sales", headcount_beginning=Decimal(ending), new_hires=Decimal(0),
        attrition=Decimal(0), headcount_ending=Decimal(ending), plan_source=source,
    )


def test_an_engine_budget_supplies_its_own_heads() -> None:
    months = [date(2027, 1, 1), date(2027, 2, 1)]
    plan = [_snap(1, 40, "engine"), _snap(2, 99, "upload")]
    assert _budget_totals({"Sales": [10, 11]}, plan, months) == [40, 11]
    assert _budget_totals({"Sales": [10, 11]}, [], months) == [10, 11]
    assert _budget_totals({}, [], months) is None


def test_budget_headcount_reads_one_budget_not_every_loaded_one() -> None:
    from app.api.deps.request_context import reset_compare_versions, set_compare_versions

    engine = create_engine("sqlite:///:memory:")
    session = sessionmaker(bind=engine)()
    org = str(uuid.uuid4())
    session.execute(text(
        "create table budget_headcount_plan (organization_id text, budget_version_id text, period text, "
        "department text, headcount_ending text, plan_source text)"
    ))
    first, second = str(uuid.uuid4()), str(uuid.uuid4())
    for vid, heads in ((None, "30"), (first, "40"), (second, "50")):
        session.execute(
            text("insert into budget_headcount_plan values (:o, :v, '2027-01', 'Sales', :h, 'engine')"),
            {"o": org, "v": vid, "h": heads},
        )
    session.commit()

    def heads(selected: str | None) -> list[int]:
        tokens = set_compare_versions(None, selected)
        try:
            rows = _load_physical_headcount_rows(
                session, uuid.UUID(org), version="Budget", start_period=date(2027, 1, 1), end_period=date(2027, 12, 1)
            )
        finally:
            reset_compare_versions(tokens)
        return [int(r.headcount_ending) for r in rows]

    assert heads(None) == [30]
    assert heads(second) == [50]
