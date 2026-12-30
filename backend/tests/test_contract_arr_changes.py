"""Customer ARR by month comes from the contracts. The company's definitions name the change. The CRM checks it."""

from __future__ import annotations

import uuid
from decimal import Decimal

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import Session

from app.services.mrr.engine import BucketPolicy
from app.services.warehouse.compile_customer_grain import (
    compile_customer_arr_history,
    contract_movements,
    crm_changes,
    crm_note,
)
from app.services.warehouse.compile_schedules import movements_from_history, rollup_arr
from app.services.warehouse.event_labels import EventLabels

POLICY = BucketPolicy(restart_window_months=6, new_business_months=12)


def _contract(customer: str, start: str, end: str, arr: str) -> dict:
    return {"customer_id": customer, "start_date": start, "end_date": end, "current_arr": arr}


BASE = _contract("Base", "2023-01-01", "2027-12-31", "1000")


def _row(contracts: list[dict], customer: str, policy: BucketPolicy = POLICY) -> dict:
    rows = contract_movements([BASE, *contracts], "2026-07", policy) or []
    return next(row for row in rows if row["customer_id"] == customer)


def test_the_change_is_this_month_end_less_the_last_one() -> None:
    contracts = [
        BASE,
        _contract("Up", "2024-01-01", "2026-07-14", "100"),
        _contract("Up", "2026-07-15", "2027-07-14", "130"),
        _contract("Down", "2024-01-01", "2026-06-30", "100"),
        _contract("Down", "2026-07-01", "2027-06-30", "80"),
        _contract("Gone", "2024-01-01", "2026-07-15", "50"),
        _contract("New", "2026-07-01", "2027-06-30", "40"),
        _contract("Renewed", "2024-07-01", "2026-06-30", "70"),
        _contract("Renewed", "2026-07-01", "2027-06-30", "70"),
    ]
    rows = contract_movements(contracts, "2026-07", POLICY) or []
    assert {row["customer_id"]: (row["movement_type"], row["movement_arr"]) for row in rows} == {
        "Base": ("Flat", "0.00"),
        "Up": ("Expansion", "30.00"),
        "Down": ("Contraction", "-20.00"),
        "Gone": ("Churn", "-50.00"),
        "New": ("New Business", "40.00"),
        "Renewed": ("Flat", "0.00"),
    }
    beginning, lines = movements_from_history(rows, EventLabels())
    assert beginning == Decimal("1320")
    ending = sum(Decimal(row["ending_arr"]) for row in rows)
    assert rollup_arr(beginning, lines)["ending"] == ending == Decimal("1320")


def test_a_flat_customer_has_no_waterfall_line() -> None:
    flat = _row([], "Base")
    assert (flat["beginning_arr"], flat["ending_arr"], flat["waterfall_line"]) == ("1000.00", "1000.00", "")


def test_a_customer_with_no_earlier_revenue_is_new_whatever_the_crm_says() -> None:
    row = _row([_contract("X", "2026-07-10", "2027-07-09", "60")], "X")
    assert row["waterfall_line"] == "new_logo"
    deal = {"customer_id": "X", "opportunity_type": "Reactivation", "amount_arr": "60", "close_status": "Closed Won"}
    assert crm_note("new_logo", "60.00", crm_changes([deal], EventLabels())["X"]) == "The CRM says Reactivation"


def test_how_long_a_customer_was_gone_uses_the_saved_definition() -> None:
    back = _contract("X", "2026-07-01", "2027-06-30", "60")
    short = [_contract("X", "2024-01-01", "2026-05-31", "50"), back]
    long = [_contract("X", "2024-01-01", "2025-06-30", "50"), back]
    assert _row(short, "X")["waterfall_line"] == "reactivation"
    assert _row(long, "X")["waterfall_line"] == "winback"
    # The same customer, under a company that allows 18 months.
    allows_longer = BucketPolicy(restart_window_months=18, new_business_months=12)
    assert _row(long, "X", allows_longer)["waterfall_line"] == "reactivation"


def test_the_first_month_of_the_contract_file_has_nothing_to_compare() -> None:
    assert contract_movements([_contract("X", "2026-07-01", "2027-06-30", "60")], "2026-07", POLICY) is None


def test_the_crm_check() -> None:
    def deal(customer: str, kind: str, amount: str, status: str) -> dict:
        return {"customer_id": customer, "opportunity_type": kind, "amount_arr": amount, "close_status": status}

    crm = crm_changes(
        [
            deal("A", "Contraction", "20", "Open"),
            deal("B", "Expansion", "25", "Closed Won"),
            deal("C", "Expansion", "30", "Closed Lost"),
            deal("D", "Renewal", "90", "Renewed"),
        ],
        EventLabels(),
    )
    assert crm_note("contraction", "-20.00", crm.get("A")) == "Matches the CRM"
    assert crm_note("expansion", "30.00", crm.get("B")) == "The CRM has 25.00"
    assert crm_note("expansion", "30.00", crm.get("C")) == "No opportunity in the CRM"
    assert crm_note("", "0.00", crm.get("D")) == ""


def test_the_table_is_written_once_and_an_uploaded_month_is_left_alone(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.services.warehouse.compile_customer_grain._table_columns",
        lambda db, table: {column["name"] for column in inspect(db.connection()).get_columns(table)},
    )
    engine = create_engine("sqlite://")
    event.listen(engine, "connect", lambda raw, _: raw.create_function("left", 2, lambda value, n: str(value or "")[:n]))
    org = uuid.uuid4()
    contracts = [_contract(f"C{n}", "2024-01-01", "2027-12-31", "10") for n in range(450) if n != 1]
    contracts += [_contract("C1", "2024-01-01", "2026-06-30", "10"), _contract("C1", "2026-07-01", "2027-06-30", "12")]
    contracts.append(_contract("New", "2026-07-01", "2027-06-30", "40"))
    movements = contract_movements(contracts, "2026-07", POLICY)
    with Session(engine) as db:
        db.execute(text(
            "create table actual_customer_arr_history (organization_id text, source_row_number int, source_filename text, "
            "period text, version text, customer_id text, customer_name text, segment text, movement_type text, "
            "beginning_arr text, movement_arr text, ending_arr text, waterfall_line text, note text)"
        ))
        db.execute(text("create table actual_customers (organization_id text, customer_id text, customer_name text, segment text)"))
        db.execute(text("insert into actual_customers values (:org, 'C1', 'First Co', 'SMB')"), {"org": str(org)})

        def write() -> bool:
            return compile_customer_arr_history(
                db, org, "2026-07", movements=movements, opportunities=[], labels=EventLabels()
            )

        assert write() and write()
        found = db.execute(text(
            "select count(*), sum(movement_type = 'Flat'), sum(cast(ending_arr as real)), count(distinct source_row_number) "
            "from actual_customer_arr_history"
        )).one()
        # 449 customers did not change, so they have no row. Their last ending balance stands.
        assert tuple(found) == (2, 0, 52.0, 2)
        named = db.execute(text("select customer_name, segment from actual_customer_arr_history where customer_id = 'C1'")).one()
        assert tuple(named) == ("First Co", "SMB")

        db.execute(text("update actual_customer_arr_history set source_filename = 'customer_arr_history.csv'"))
        assert write() is False
