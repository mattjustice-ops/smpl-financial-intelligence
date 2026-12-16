"""Payroll register is the actual headcount. Cost of revenue follows the account."""

from decimal import Decimal

from types import SimpleNamespace

from app.services.workforce.register_headcount import (
    actual_department_rows,
    is_person_row,
    person_counts_by_month,
    report_department_rows,
    section_counts_from_rows,
)


def _person(employee_id: str, department: str, account: str) -> dict:
    return {
        "period": "2026-07",
        "employee_id": employee_id,
        "employee_name": employee_id,
        "department": department,
        "gl_account": account,
    }


def test_register_window_counts_every_month_in_the_span() -> None:
    from app.services.workforce.register_headcount import register_window

    def row(period: str, employee_id: str) -> dict:
        return {
            "period": period,
            "employee_id": employee_id,
            "employee_name": employee_id,
            "department": "Sales",
            "gl_account": "6100",
        }

    rows = [
        row("2025-01", "EMP-1"),
        row("2025-02", "EMP-1"),
        row("2025-02", "EMP-2"),
        row("2026-01", "EMP-1"),
        row("2026-01", "EMP-2"),
        row("2026-01", "EMP-3"),
        row("2026-02", "EMP-1"),
        row("2026-02", "EMP-2"),
        row("2026-02", "EMP-3"),
        row("2026-02", "EMP-4"),
    ]
    counted = register_window(rows, ["2026-01", "2026-02"])
    assert counted == {"from": "2026-01", "to": "2026-02", "counts": [3, 4], "total": 7}
    assert register_window(rows, ["2025-01", "2025-02"])["total"] == 3
    assert register_window(rows, ["2025-01", "2025-03"]) is None
    assert register_window(rows + [row("2026-02", "EMP-1")], ["2026-01", "2026-02"]) is None
    from app.services.reporting.board_workforce import _ytd_headcount

    span = _ytd_headcount(rows, "2026-02")
    assert span == {
        "current_from": "2026-01",
        "current_to": "2026-02",
        "prior_from": "2025-01",
        "prior_to": "2025-02",
        "current_sum": 7,
        "prior_sum": 3,
        "months": 2,
    }
    assert _ytd_headcount(rows, "2026-07") is None


def test_register_movement_explains_the_change_between_two_months() -> None:
    from app.services.workforce.register_headcount import register_movement

    def row(period: str, employee_id: str) -> dict:
        return {
            "period": period,
            "employee_id": employee_id,
            "employee_name": employee_id,
            "department": "Sales",
            "gl_account": "6100",
        }

    rows = [
        row("2025-12", "EMP-1"),
        row("2025-12", "EMP-2"),
        row("2026-07", "EMP-1"),
        row("2026-07", "EMP-3"),
        row("2026-07", "EMP-4"),
        row("2025-12", "HC-2025-12-Sales"),
    ]
    moved = register_movement(rows, "2025-12", "2026-07")
    assert moved == {
        "from": "2025-12",
        "to": "2026-07",
        "opening": 2,
        "ending": 3,
        "hires": 2,
        "departures": 1,
    }
    duplicated = rows + [row("2026-07", "EMP-1")]
    assert register_movement(duplicated, "2025-12", "2026-07") is None
    assert register_movement(rows, "2025-11", "2026-07") is None


def test_a_department_stub_is_not_a_person() -> None:
    stub = {
        "period": "2026-06",
        "employee_id": "HC-2026-06-Sales",
        "employee_name": "Headcount plan · Sales",
        "department": "Sales",
        "gl_account": "6100",
    }
    assert is_person_row(stub) is False
    assert person_counts_by_month([stub, _person("EMP-1", "Sales", "6100")]) == {"2026-07": {"Sales": 1}}


def test_cost_of_revenue_counts_the_account_not_the_whole_department() -> None:
    rows = (
        [_person(f"CS-C{i}", "Customer Success", "5020") for i in range(12)]
        + [_person(f"CS-O{i}", "Customer Success", "61xx") for i in range(20)]
        + [_person(f"SU-C{i}", "Support", "5010") for i in range(17)]
        + [_person(f"SU-O{i}", "Support", "61xx") for i in range(6)]
    )
    attributes = {
        "5020": {"statement": "Income Statement", "statement_category": "Cost of Revenue", "account_group": "COGS"},
        "5010": {"statement": "Income Statement", "statement_category": "Cost of Revenue", "account_group": "COGS"},
    }
    assert section_counts_from_rows(rows, "2026-07", "cogs", attributes) == {
        "Customer Success": 12,
        "Support": 17,
    }
    assert person_counts_by_month(rows)["2026-07"] == {"Customer Success": 32, "Support": 23}
    assert section_counts_from_rows(rows, "2026-07", "sm", attributes) == {}


def test_register_department_rows_keep_wages_and_skip_empty_months() -> None:
    june = _person("EMP-1", "Sales", "6100")
    june["period"] = "2026-06"
    july_stay = _person("EMP-1", "Sales", "6100")
    july_new = _person("EMP-2", "Sales", "6100")
    july_new["regular_wages"] = "100.00"
    july_new["bonus"] = "10.00"
    july_new["employer_payroll_tax"] = "8.00"
    july_new["health_benefits"] = "5.00"
    july_new["retirement_match"] = "2.00"
    july_stay["regular_wages"] = "50.00"
    july_stay["severance"] = "0.00"
    july_stay["bonus"] = "0.00"
    july_stay["employer_payroll_tax"] = "4.00"
    july_stay["health_benefits"] = "5.00"
    july_stay["retirement_match"] = "1.00"
    rows = actual_department_rows([june, july_stay, july_new])
    by_period = {row["period"]: row for row in rows}
    assert by_period["2026-06"]["headcount"] == 1
    assert "salaries" not in by_period["2026-06"]
    july = by_period["2026-07"]
    assert july["headcount"] == 2
    assert july["heads_open"] == 1
    assert july["hires"] == 1
    assert july["departures"] == 0
    assert july["salaries"] == Decimal("150.00")
    assert july["variable_pay"] == Decimal("10.00")
    assert july["taxes_benefits"] == Decimal("25.00")


def test_report_rows_take_pay_from_the_gl_and_ignore_register_wages() -> None:
    person = _person("EMP-1", "Sales", "6100")
    person["regular_wages"] = "999.00"
    person["bonus"] = "50.00"
    payroll = {
        ("2026-07", "Sales"): SimpleNamespace(
            wages=Decimal("10"),
            labor=Decimal("1"),
            benefits=Decimal("2"),
            bonus=Decimal("3"),
        )
    }
    rows = report_department_rows([person], payroll)
    assert rows[0]["headcount"] == 1
    assert rows[0]["salaries"] == Decimal("11")
    assert rows[0]["taxes_benefits"] == Decimal("2")
    assert rows[0]["variable_pay"] == Decimal("3")
    empty = report_department_rows([person], {})
    assert empty[0]["headcount"] == 1
    assert "salaries" not in empty[0]
