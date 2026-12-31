"""Saved compensation bridge: roster-priced hires and departures, GL reconciling plug."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.services.reporting.board_workforce import workforce_board_payload
from app.services.workforce.gl_payroll import GlPayrollSet, build_gl_payroll
from app.services.workforce.labor_bridge import build_labor_bridges, person_month_cost
from app.services.workforce.roster import employee_from_loaded_row


def _emp(emp_id: str, dept: str, hire: str, **extra) -> object:
    row = {
        "employee_id": emp_id,
        "department": dept,
        "role": "Role",
        "level": extra.get("level") or "",
        "employment_status": extra.get("status", "Active"),
        "hire_date": hire,
        "termination_date": extra.get("termination"),
        "base_salary": extra.get("base", "120000"),
        "variable_comp": extra.get("variable", "0"),
        "commission_target": extra.get("commission", "0"),
        "benefits_load_pct": extra.get("benefits", "0"),
    }
    return employee_from_loaded_row(row)


def _gl(period: str, dept: str, expense_type: str, amount: str) -> dict:
    return {
        "period": period,
        "statement": "Income Statement",
        "statement_category": "Operating Expenses",
        "account_group": "Labor",
        "expense_type": expense_type,
        "department": dept,
        "amount": amount,
    }


def _bridges(roster, actual_rows, budget_roster=None, budget_rows=None):
    return build_labor_bridges(
        close=date(2026, 6, 1),
        roster=roster,
        budget_roster=budget_roster or [],
        actual_payroll=build_gl_payroll(actual_rows),
        budget_payroll=build_gl_payroll(budget_rows) if budget_rows is not None else None,
    )


def _mom(bridges):
    return next(b for b in bridges if b["id"] == "mom")


def _bar(bridge, key):
    return next(bar["amount"] for bar in bridge["bars"] if bar["key"] == key)


def test_month_bridge_prices_a_hire_and_lands_on_gl():
    stayed = _emp("E1", "Engineering", "2025-01-01", base="120000")
    hired = _emp("E2", "Engineering", "2026-06-16", base="60000")
    may = person_month_cost(stayed)
    june_people = may + person_month_cost(hired)
    gl_june = june_people + Decimal("2500")
    bridge = _mom(
        _bridges(
            [stayed, hired],
            [
                _gl("2026-05", "Engineering", "Salaries and Wages", str(may)),
                _gl("2026-06", "Engineering", "Salaries and Wages", str(gl_june)),
                _gl("2026-06", "Engineering", "Commissions", "9000"),
            ],
        )
    )
    assert bridge["available"] is True
    assert bridge["ties"] is True
    assert _bar(bridge, "hires") == float(person_month_cost(hired).quantize(Decimal("0.01")))
    assert bridge["change"] == float((gl_june - may).quantize(Decimal("0.01")))
    assert _bar(bridge, "reconciling") == 2500
    assert "Commissions" not in bridge["commentary"]
    assert "Hires" in bridge["commentary"]
    cited = sum(bar["amount"] for bar in bridge["bars"])
    assert cited == bridge["change"]


def test_departure_is_a_negative_bar():
    leaver = _emp("E1", "Sales", "2024-01-01", base="120000", termination="2026-06-01")
    stayer = _emp("E2", "Sales", "2024-01-01", base="120000")
    pay = person_month_cost(stayer)
    bridge = _mom(
        _bridges(
            [leaver, stayer],
            [
                _gl("2026-05", "Sales", "Salaries and Wages", str(pay * 2)),
                _gl("2026-06", "Sales", "Salaries and Wages", str(pay)),
            ],
        )
    )
    assert _bar(bridge, "departures") == float((-pay).quantize(Decimal("0.01")))
    assert bridge["ties"] is True
    assert "reconciling" not in {bar["key"] for bar in bridge["bars"]}


def test_missing_prior_month_does_not_invent_a_zero():
    bridge = _mom(_bridges([_emp("E1", "Sales", "2025-01-01")], [_gl("2026-06", "Sales", "Salaries and Wages", "10000")]))
    assert bridge["available"] is False
    assert "2026-05" not in bridge["reason"]
    assert "May" in bridge["reason"]


def test_commissions_do_not_move_compensation():
    person = _emp("E1", "Sales", "2025-01-01", base="120000", commission="24000")
    bridge = _mom(
        _bridges(
            [person],
            [
                _gl("2026-05", "Sales", "Salaries and Wages", "10000"),
                _gl("2026-05", "Sales", "Commissions", "1000"),
                _gl("2026-06", "Sales", "Salaries and Wages", "10000"),
                _gl("2026-06", "Sales", "Commissions", "8000"),
            ],
        )
    )
    assert bridge["change"] == 0
    assert bridge["bars"] == []
    assert bridge["ties"] is True


def test_department_bars_add_to_the_company_before_the_plug():
    eng = _emp("E1", "Engineering", "2026-06-01", base="120000")
    sales = _emp("S1", "Sales", "2026-06-01", base="60000")
    bridge = _mom(
        _bridges(
            [eng, sales],
            [
                _gl("2026-05", "Engineering", "Salaries and Wages", "0"),
                _gl("2026-05", "Sales", "Benefits", "0"),
                _gl("2026-06", "Engineering", "Salaries and Wages", "20000"),
                _gl("2026-06", "Sales", "Bonus", "4000"),
            ],
        )
    )
    assert bridge["ties"] is True
    dept_hires = sum(_bar(row, "hires") for row in bridge["departments"])
    assert dept_hires == _bar(bridge, "hires")
    assert all(row["ties"] for row in bridge["departments"])


def test_budget_unmatched_ids_offset_instead_of_turning_over():
    actual = [
        _emp("A1", "Engineering", "2025-01-01", base="120000"),
        _emp("A2", "Engineering", "2025-01-01", base="120000"),
    ]
    budget = [
        _emp("B1", "Engineering", "2025-01-01", base="120000"),
        _emp("B2", "Engineering", "2025-01-01", base="120000"),
        _emp("B3", "Engineering", "2025-01-01", base="60000"),
    ]
    kept = person_month_cost(actual[0])
    extra = person_month_cost(budget[2])
    bridges = _bridges(
        actual,
        [
            _gl("2026-05", "Engineering", "Salaries and Wages", "1"),
            _gl("2026-06", "Engineering", "Salaries and Wages", str(kept * 2)),
        ],
        budget_roster=budget,
        budget_rows=[_gl("2026-06", "Engineering", "Salaries and Wages", str(kept * 2 + extra))],
    )
    versus = next(b for b in bridges if b["id"] == "budget")
    assert versus["ties"] is True
    assert _bar(versus, "departures") == float((-extra).quantize(Decimal("0.01")))
    assert next(bar["heads"] for bar in versus["bars"] if bar["key"] == "departures") == 1
    assert "hires" not in {bar["key"] for bar in versus["bars"]}
    assert "offset" not in {bar["key"] for bar in versus["bars"]}


def test_budget_different_ids_at_the_same_headcount_are_same_seats():
    actual = _emp("A1", "Sales", "2025-01-01", base="144000")
    budget = _emp("B1", "Sales", "2025-01-01", base="120000")
    gap = person_month_cost(actual) - person_month_cost(budget)
    bridges = _bridges(
        [actual],
        [
            _gl("2026-05", "Sales", "Salaries and Wages", "1"),
            _gl("2026-06", "Sales", "Salaries and Wages", str(person_month_cost(actual))),
        ],
        budget_roster=[budget],
        budget_rows=[_gl("2026-06", "Sales", "Salaries and Wages", str(person_month_cost(budget)))],
    )
    versus = next(b for b in bridges if b["id"] == "budget")
    assert versus["ties"] is True
    assert _bar(versus, "offset") == float(gap.quantize(Decimal("0.01")))
    assert {bar["key"] for bar in versus["bars"]} == {"offset"}
    assert "Same seats" in versus["commentary"]


def test_a_budgeted_raise_counts_from_its_date():
    person = employee_from_loaded_row({
        "employee_id": "E1", "department": "Sales", "employment_status": "Active", "hire_date": "2025-01-01",
        "base_salary": "120000", "benefits_load_pct": "0", "merit_increase_pct": "0.05",
        "merit_effective_date": "2027-04-01",
    })
    assert person_month_cost(person) == Decimal("10000")
    assert person_month_cost(person, date(2027, 3, 1)) == Decimal("10000")
    assert person_month_cost(person, date(2027, 4, 1)) == Decimal("10500")


def test_budget_rate_uses_both_rosters_and_is_omitted_without_budget_gl():
    actual = _emp("E1", "Sales", "2025-01-01", base="144000")
    budget = _emp("E1", "Sales", "2025-01-01", base="120000")
    bridges = _bridges(
        [actual],
        [_gl("2026-05", "Sales", "Salaries and Wages", "10000"), _gl("2026-06", "Sales", "Salaries and Wages", "15000")],
        budget_roster=[budget],
        budget_rows=[_gl("2026-06", "Sales", "Salaries and Wages", "10000")],
    )
    versus = next(b for b in bridges if b["id"] == "budget")
    assert versus["ties"] is True
    assert _bar(versus, "rate") == float((person_month_cost(actual) - person_month_cost(budget)).quantize(Decimal("0.01")))
    assert "above budget" in versus["commentary"]
    without = _bridges(
        [actual],
        [_gl("2026-05", "Sales", "Salaries and Wages", "10000"), _gl("2026-06", "Sales", "Salaries and Wages", "15000")],
    )
    assert [b["id"] for b in without] == ["mom"]


def _half_year_gl(amount: str) -> list[dict]:
    rows = []
    for year in (2025, 2026):
        for month in range(1, 7):
            rows.append(_gl(f"{year}-{month:02d}", "Sales", "Salaries and Wages", amount))
    return rows


def test_year_to_date_bridge_compares_the_same_months():
    stayed = _emp("E1", "Sales", "2025-01-01")
    hired = _emp("E2", "Sales", "2026-02-01")
    left = _emp("E3", "Sales", "2025-01-01", termination="2025-04-01")
    partial = _emp("E4", "Sales", "2025-01-01", termination="2026-04-01")
    bridges = _bridges([stayed, hired, left, partial], _half_year_gl("1000"))
    year = next(bridge for bridge in bridges if bridge["id"] == "ytd")
    assert year["available"] is True
    assert year["ties"] is True
    assert year["from_label"] == "January through June 2025"
    assert year["to_label"] == "January through June 2026"
    assert year["beginning"] == 6000
    assert year["ending"] == 6000
    assert "Dec 2025" not in year["commentary"]
    assert "January through June 2026" in year["commentary"]
    # February through June is five months. January through March 2025 is three.
    assert _bar(year, "hires") == float((person_month_cost(hired) * 5).quantize(Decimal("0.01")))
    assert _bar(year, "departures") == float((-person_month_cost(left) * 3).quantize(Decimal("0.01")))
    # Six months last year, three this year.
    assert _bar(year, "months") == float((person_month_cost(partial) * -3).quantize(Decimal("0.01")))
    missing = _bridges(
        [stayed],
        [row for row in _half_year_gl("1000") if row["period"] != "2025-03"],
    )
    assert [bridge["id"] for bridge in missing] == ["mom"]


def test_payload_carries_the_saved_bridge():
    payroll = build_gl_payroll(
        [
            _gl("2026-05", "Sales", "Salaries and Wages", "10000"),
            _gl("2026-06", "Sales", "Salaries and Wages", "11000"),
        ]
    )
    payload = workforce_board_payload(
        as_of_period="2026-06",
        roster=[_emp("E1", "Sales", "2025-01-01")],
        budget_roster=[],
        plan=[],
        budget_plan=[],
        payroll=GlPayrollSet(),
        actual_payroll=payroll,
        budget_payroll=None,
        reqs=[],
        ramp=[],
        roster_source="forecast_employees",
    )
    bridge = _mom(payload["labor_bridges"])
    assert bridge["available"] is True
    assert bridge["ties"] is True
    assert "rose $1,000.00" in bridge["commentary"]
    assert "GL reconciling $1,000.00" in bridge["commentary"]
