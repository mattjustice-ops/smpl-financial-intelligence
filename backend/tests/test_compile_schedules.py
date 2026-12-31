"""The close schedules compile from customer files, not from a summary the customer will not have."""

from decimal import Decimal

from app.services.warehouse.compile_schedules import (
    bookings_and_movements,
    recognized_revenue,
    movements_from_history,
    rollup_arr,
    rollup_deferred,
    rollup_pipeline,
)
from app.services.warehouse.event_labels import EventLabels, labels_from_json


def _opp(kind: str, amount: str, waterfall: str, status: str) -> dict:
    return {
        "opportunity_type": kind,
        "waterfall_type": waterfall,
        "pipeline_movement_type": waterfall,
        "close_status": status,
        "amount_arr": amount,
    }


def test_july_opportunities_become_bookings_and_a_waterfall() -> None:
    rows = [
        _opp("New Business", "1680043.49", "Closed Won", "Open"),
        _opp("Expansion", "895677.31", "Closed Won", "Open"),
        _opp("Reactivation", "276730.20", "Closed Won", "Open"),
        _opp("Churn", "507862.59", "Churn", "Churn"),
        _opp("Contraction", "334008.91", "Contraction", "Contraction"),
    ]
    bookings, lines = bookings_and_movements(rows, EventLabels())
    assert bookings == Decimal("2852451.00")
    beginning = Decimal("81716634.22")
    rolled = rollup_arr(beginning, lines)
    assert rolled["new"] == Decimal("1680043.49")
    assert rolled["expansion"] == Decimal("895677.31")
    assert rolled["churn"] == Decimal("507862.59")
    assert rolled["contraction"] == Decimal("334008.91")
    assert rolled["ending"] == (
        beginning
        + rolled["new"]
        + rolled["expansion"]
        + rolled["reactivation"]
        - rolled["contraction"]
        - rolled["churn"]
    )
    assert rolled["ending"] != beginning


def test_a_companys_own_word_replaces_the_default_booking() -> None:
    labels = labels_from_json({"movements": {"logo": "new"}, "closed_won": ["booked"]})
    bookings, lines = bookings_and_movements(
        [
            {
                "opportunity_type": "logo",
                "waterfall_type": "Booked",
                "pipeline_movement_type": "",
                "close_status": "Open",
                "amount_arr": "100",
            },
            _opp("New Business", "50", "Closed Won", "Open"),
        ],
        labels,
    )
    assert bookings == Decimal("100")
    assert lines["new"] == Decimal("150")


def test_customer_history_uses_the_labeled_movement() -> None:
    beginning, lines = movements_from_history(
        [
            {"waterfall_line": "new_logo", "movement_type": "New Business", "beginning_arr": "80", "movement_arr": "10"},
            {"waterfall_line": "contraction", "movement_type": "Contraction", "beginning_arr": "20", "movement_arr": "-3"},
        ],
        EventLabels(),
    )
    assert beginning == Decimal("100")
    assert lines["new"] == Decimal("10")
    assert lines["contraction"] == Decimal("3")


def test_deferred_revenue_is_prior_plus_billings_minus_recognized() -> None:
    rolled = rollup_deferred(Decimal("4700868.96"), Decimal("7269950.42"), Decimal("7319058.52"))
    assert rolled["ending"] == Decimal("4651760.86")
    assert rolled["beginning"] + rolled["billings"] - rolled["recognized"] == rolled["ending"]


def test_deferred_revenue_opens_from_the_balance_sheet() -> None:
    from app.services.warehouse.compile_schedules import deferred_balance

    def row(period: str, amount: str, group: str = "Deferred Revenue") -> dict:
        return {"period": period, "statement": "Balance Sheet", "account_group": group, "amount": amount}

    rows = [row("2026-06", "-1000"), row("2026-07", "200"), row("2026-08", "-50"), row("2026-07", "900", "Cash")]
    assert deferred_balance(rows, "2026-06") == Decimal("1000")
    opening, books = deferred_balance(rows, "2026-07"), deferred_balance(rows, "2026-08")
    assert rollup_deferred(opening, Decimal("350"), Decimal("300"))["ending"] - books == 0
    counted_twice = rollup_deferred(opening, Decimal("700"), Decimal("300"))["ending"]
    assert counted_twice - books == Decimal("350"), "a billing counted twice shows as a difference to the books"


def test_pipeline_waterfall_identity_ties() -> None:
    rolled = rollup_pipeline(
        Decimal("1000"),
        Decimal("400"),
        Decimal("250"),
        Decimal("100"),
        Decimal("50"),
    )
    assert rolled["ending"] == Decimal("1000")
    assert (
        rolled["beginning"]
        + rolled["created"]
        - rolled["won"]
        - rolled["lost"]
        - rolled["slipped"]
        == rolled["ending"]
    )


def test_pipeline_waterfall_clamps_when_won_exceeds_open() -> None:
    rolled = rollup_pipeline(
        Decimal("100"),
        Decimal("20"),
        Decimal("200"),
        Decimal("40"),
        Decimal("10"),
    )
    assert rolled["ending"] == Decimal("0")
    assert rolled["lost"] == Decimal("0")
    assert rolled["slipped"] == Decimal("0")
    assert rolled["won"] == Decimal("200")


def test_pipeline_waterfall_scales_lost_and_slipped_to_residual() -> None:
    rolled = rollup_pipeline(
        Decimal("100"),
        Decimal("0"),
        Decimal("20"),
        Decimal("60"),
        Decimal("40"),
    )
    # residual after won = 80; lost+slipped = 100 → scale to 80
    assert rolled["ending"] == Decimal("0")
    assert rolled["lost"] + rolled["slipped"] == Decimal("80")
    assert (
        rolled["beginning"]
        + rolled["created"]
        - rolled["won"]
        - rolled["lost"]
        - rolled["slipped"]
        == rolled["ending"]
    )


def test_recognized_revenue_reads_revenue_accounts_only() -> None:
    rows = [
        ("Revenue", "Subscription Revenue", "-7319058.52"),
        ("Labor", "Base Salaries", "100"),
        ("Other", "Usage fees", "-40"),
        ("Revenue", "Pass-through", "-5"),
    ]
    assert recognized_revenue(rows[:2]) == Decimal("7319058.52")
    mapped = recognized_revenue(rows, account_maps={"4900": "revenue", "4950": "exclude"}, account_numbers=["4000", "6000", "4900", "4950"])
    assert mapped == Decimal("7319098.52")


def test_table_update_writes_no_cash() -> None:
    import inspect

    from app.services.demo_csv.loader import RETIRED_CASH_TABLES
    from app.services.warehouse import compile_schedules as cs

    source = inspect.getsource(cs)
    assert not [name for name in RETIRED_CASH_TABLES if name in source]


def test_bookings_status_by_period_reads_insight_meta(monkeypatch) -> None:
    import uuid

    from app.services.warehouse import compile_schedules as cs

    org_id = uuid.uuid4()
    monkeypatch.setattr(
        "app.services.warehouse.close_insight_packs.stored_packs_by_period",
        lambda *_a, **_k: {"2026-07": {"meta": {"bookings": 1851644.98}}},
    )
    assert cs.bookings_status_by_period(object(), org_id, ["2026-07"]) == {
        "2026-07": 1851644.98
    }


def test_deferred_status_by_period_reads_waterfall(monkeypatch) -> None:
    import uuid

    from app.services.warehouse import compile_schedules as cs

    org_id = uuid.uuid4()
    monkeypatch.setattr(cs, "table_exists", lambda *_a, **_k: True)
    monkeypatch.setattr(
        cs,
        "_read_deferred",
        lambda *_a, **_k: {
            "beginning": 1.0,
            "billings": 2.0,
            "recognized": 3.0,
            "ending": 0.0,
        },
    )
    assert cs.deferred_status_by_period(object(), org_id, ["2026-07"]) == {
        "2026-07": {
            "beginning": 1.0,
            "billings": 2.0,
            "recognized": 3.0,
            "ending": 0.0,
        }
    }
