"""The cash walk reads named GL cash rows and statement cash."""

from app.services.reporting.cash_walk_gl import (
    build_scenario_cash_walk,
    classify_cash_note,
    walk_lines_from_cash_rows,
)


def test_unnamed_cash_row_is_not_a_walk_line() -> None:
    assert classify_cash_note("cash: other side of this month's entries") is None
    assert (
        classify_cash_note(
            "Cash collected from customers 2026-07; cash retained after correcting "
            "overstated payroll/hosting for 2026-07; period cash activity for 2026-07 close pack | cash plug kept"
        )
        is None
    )
    assert classify_cash_note("Cash movement 2026-08 6; cash retained after correcting overstated payroll/hosting") is None


def test_named_cash_rows_keep_their_line() -> None:
    assert classify_cash_note("Cash paid 2026-07: commissions") == "commission"
    assert classify_cash_note("Cash paid 2026-07: payroll") == "payroll"
    assert classify_cash_note("Cash paid 2026-07: vendors") == "vendor"
    assert classify_cash_note("Cash paid 2026-07: income tax") == "tax"
    assert classify_cash_note("interest journal: cash paid for this month's interest expense") == "interest"
    assert classify_cash_note("capex journal: credit to cash") == "capex"


def test_unnamed_cash_row_leaves_named_lines_blank() -> None:
    lines = walk_lines_from_cash_rows(
        [{"notes": "cash: other side of this month's entries", "amount": -889286.03}]
    )
    assert lines["collections"] is None
    assert lines["payroll"] is None
    assert lines["commission"] is None
    assert "unclassified" not in lines


def test_july_zero_commission_line_stays_zero() -> None:
    lines = walk_lines_from_cash_rows(
        [
            {
                "notes": (
                    "Cash collected from customers 2026-07; cash retained after correcting "
                    "overstated payroll/hosting for 2026-07; period cash activity for 2026-07 close pack | cash plug kept"
                ),
                "amount": 3272810.69,
            },
            {"notes": "Cash paid 2026-07: commissions", "amount": 0},
            {"notes": "Cash paid 2026-07: payroll", "amount": 0},
        ]
    )
    assert lines["commission"] == 0.0
    assert lines["payroll"] == 0.0
    assert lines["collections"] is None
    assert "unclassified" not in lines


def test_walk_ending_cash_is_statement_cash() -> None:
    walk = build_scenario_cash_walk(
        {
            "2026-01": [{"notes": "cash: other side of this month's entries", "amount": -300}],
        },
        {"2025-12": 1000, "2026-01": 700},
        {"2026-01": {"beginning_cash": 1000, "ending_cash": 700}},
        {"2026-01"},
    )
    january = walk["2026-01"]
    assert january["beginning_cash"] == 1000
    assert january["ending_cash"] == 700
    assert january["collections"] is None
    assert "unclassified" not in january
