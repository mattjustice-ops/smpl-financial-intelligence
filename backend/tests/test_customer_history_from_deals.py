"""The customer rows Table Update builds add to the ARR waterfall."""

from __future__ import annotations

import uuid
from datetime import date

import pytest

from app.services.commentary.customer_events import brief_movements
from app.services.reporting import source_trace
from app.services.warehouse import compile_customer_grain as grain
from app.services.warehouse.compile_schedules import bookings_and_movements
from app.services.warehouse.event_labels import EventLabels

ORG = uuid.uuid4()


def _opp(ident: str, kind: str, amount: str, status: str, customer: str | None = None) -> dict:
    return {
        "opportunity_id": ident, "customer_id": customer or ident, "customer_name": ident,
        "opportunity_type": kind, "amount_arr": amount, "close_status": status, "stage": status,
    }


@pytest.fixture()
def build(monkeypatch):
    def run(opportunities, active=None):
        written: list[dict] = []
        monkeypatch.setattr(grain, "table_exists", lambda db, table: True)
        monkeypatch.setattr(grain, "_customer_loaded", lambda *args: False)
        monkeypatch.setattr(grain, "bucket_policy", lambda db, org: grain_policy())
        monkeypatch.setattr(grain, "_customer_names", lambda db, org: {})
        monkeypatch.setattr(grain, "_active_months_before", lambda db, org, period: active or {})
        monkeypatch.setattr(grain, "_write_history_rows", lambda db, org, period, rows, name: written.extend(rows) or True)
        grain.compile_customer_arr_history(
            None, ORG, "2026-07", opportunities=opportunities, subscriptions=[], labels=EventLabels()
        )
        return written

    return run


def grain_policy():
    from app.services.mrr.engine import BucketPolicy

    return BucketPolicy()


def test_the_customer_rows_add_to_the_waterfall(build):
    deals = [
        _opp("New Co", "New Business", "100", "Closed Won"),
        _opp("Back Co", "Reactivation", "40", "Closed Won"),
        _opp("Grow Co", "Expansion", "30", "Closed Won"),
        _opp("Shrink Co", "Contraction", "20", "Open"),
        _opp("Gone Co", "Churn", "10", "Closed Lost"),
    ]
    rows = build(deals)
    _, lines = bookings_and_movements(deals, EventLabels())
    column = {"new": "new_business_arr", "reactivation": "reactivation_arr", "expansion": "expansion_arr",
              "contraction": "contraction_arr", "churn": "churn_arr"}
    for line, amount in lines.items():
        total = sum(abs(float(row["movement_arr"])) for row in rows if row["waterfall_column"] == column[line])
        assert total == float(amount), line
    assert all(row["opportunity_id"] == row["customer_name"] for row in rows)


def test_a_downgrade_left_open_in_the_crm_is_still_a_contraction(build):
    rows = build([_opp("Shrink Co", "Contraction", "20", "Open")])
    assert [(row["waterfall_line"], row["movement_arr"]) for row in rows] == [("contraction", "-20.00")]


def test_a_returning_customer_with_no_earlier_months_is_not_a_new_logo(build):
    rows = build([_opp("Back Co", "Reactivation", "40", "Closed Won")])
    assert (rows[0]["waterfall_line"], rows[0]["movement_type"]) == ("reactivation", "Reactivation")


def test_the_age_still_picks_the_line_inside_the_movement(build):
    rows = build(
        [_opp("Young Co", "Expansion", "30", "Closed Won"), _opp("Old Co", "Expansion", "5", "Closed Won")],
        active={"Young Co": [date(2026, 5, 1), date(2026, 6, 1)],
                "Old Co": [date(2024, month, 1) for month in range(1, 13)] + [date(2025, month, 1) for month in range(1, 13)]
                + [date(2026, month, 1) for month in range(1, 7)]},
    )
    assert {row["customer_name"]: row["waterfall_line"] for row in rows} == {
        "Young Co": "first_year_expansion", "Old Co": "expansion"}


def test_a_lost_new_deal_is_not_a_movement(build):
    assert build([_opp("Lost Co", "New Business", "100", "Closed Lost")]) == []


def test_commentary_names_customers_from_the_deals(monkeypatch):
    rows = [
        {"period": "2026-07", "opportunity_id": "1", "customer_name": "Shrink Co", "opportunity_type": "Contraction",
         "amount_arr": "87935", "stage": "Commit", "close_status": "Open"},
        {"period": "2026-07", "opportunity_id": "2", "customer_name": "Back Co", "opportunity_type": "Reactivation",
         "amount_arr": "66382", "stage": "Closed Won", "close_status": "Closed Won"},
        {"period": "2026-07", "opportunity_id": "3", "customer_name": "Lost Co", "opportunity_type": "New Business",
         "amount_arr": "50000", "stage": "Closed Lost", "close_status": "Closed Lost"},
    ]
    asked = []
    monkeypatch.setattr(source_trace, "fetch_table_rows", lambda db, table, org: asked.append(table) or rows)
    events = brief_movements(source_trace.customer_movements(None, ORG, "2026-07"), 10000)
    assert [(event["bucket"], event["customer"]) for event in events] == [
        ("Contraction", "Shrink Co"), ("Reactivation", "Back Co")]
    assert asked == ["actual_opportunities"]


def test_a_winback_is_a_reactivation():
    events = brief_movements([{"customer": "Back Co", "type": "Winback", "amount": 20000}], 10000)
    assert events[0]["bucket"] == "Reactivation"