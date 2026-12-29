"""Closed-month commission book reads the ledger."""

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

import uuid

from app.services.reporting.commission_book import build_commission_book

ORG = uuid.UUID("8571e520-0687-4516-bdee-379f37c58c1f")


def _db() -> Session:
    engine = create_engine("sqlite://")
    session = Session(engine)
    session.execute(
        text(
            """
            create table gl_actuals (
                organization_id text, version text, period text, account_number text,
                account_name text, amount numeric, notes text, load_name text
            )
            """
        )
    )
    session.execute(
        text(
            """
            create table actual_commission_schedule (
                organization_id text, period text, commission_payout text
            )
            """
        )
    )
    session.execute(
        text(
            """
            create table actual_deferred_commissions_rollforward (
                organization_id text, period text, ending_deferred_commissions text
            )
            """
        )
    )
    rows = [
        ("2025-12-01", "1250", "Deferred Commissions - Current", "100.00", ""),
        ("2025-12-01", "1550", "Deferred Commissions - Noncurrent", "400.00", ""),
        ("2026-01-01", "1250", "Deferred Commissions - Current", "20.00", ""),
        ("2026-01-01", "1550", "Deferred Commissions - Noncurrent", "30.00", ""),
        ("2026-01-01", "6200", "Sales Commissions", "40.00", ""),
        ("2026-01-01", "6210", "Sales Commissions - Expensed", "10.00", ""),
        ("2026-01-01", "1000", "Cash", "-25.00", "Cash paid 2026-01: commissions"),
    ]
    for period, account, name, amount, notes in rows:
        session.execute(
            text(
                """
                insert into gl_actuals
                (organization_id, version, period, account_number, account_name, amount, notes, load_name)
                values (:o, 'Actual', :p, :a, :n, :amt, :notes, null)
                """
            ),
            {"o": str(ORG), "p": period, "a": account, "n": name, "amt": amount, "notes": notes},
        )
    session.execute(
        text("insert into actual_commission_schedule values (:o, '2026-01', '9999')"),
        {"o": str(ORG)},
    )
    session.execute(
        text("insert into actual_deferred_commissions_rollforward values (:o, '2026-01', '1')"),
        {"o": str(ORG)},
    )
    session.commit()
    return session


def test_commission_book_reads_the_ledger_and_ignores_schedule_and_rollforward() -> None:
    book = build_commission_book(_db(), ORG)
    january = book["Actual"]["months"]["2026-01"]
    assert book["Actual"]["source"] == "gl_actuals"
    assert january["beginning"] == 500.0
    assert january["ending"] == 550.0
    assert january["current"] == 120.0
    assert january["noncurrent"] == 430.0
    assert january["expense"] == 50.0
    assert january["paid"] == 25.0
    assert "schedule" not in book["Actual"]
    assert "rollforward" not in book["Actual"]
