"""The forecast's people: the payroll register at the close plus the requisitions still open."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

from app.services.workforce import people
from app.services.workforce.people import forecast_people, planned_people, register_people, with_saved_plan
from app.services.workforce.roster import roster_cost_by_department, teams_without_pay

ORG = uuid.uuid4()
CLOSE = "2026-09"


def _reg(period, eid, role="Engineer", department="Engineering", **extra):
    return {"period": period, "employee_id": eid, "employee_name": eid, "department": department, "role": role,
            "level": "L4", "hire_date": "2025-01-06", **extra}


def _req(req_id, start, **extra):
    return {"req_id": req_id, "period": CLOSE, "planned_start_date": start, "status": "Open", "approved_flag": "Yes",
            "department": "Engineering", "role": "Engineer", "level": "L4", **extra}


PAID = {"annual_salary": "150000", "bonus_target_pct": "0.10", "commission_target": "0", "region": "West"}


def _tables(monkeypatch, **tables):
    monkeypatch.setattr(people, "_rows", lambda session, table, org: tables.get(table, []))
    monkeypatch.setattr(people, "load_payroll_policies", lambda *a, **k: {})


def test_history_is_the_register_each_month() -> None:
    rows = [_reg("2026-07", "E1"), _reg("2026-07", "E2"), _reg("2026-08", "E1"), _reg(CLOSE, "E1", **PAID), _reg(CLOSE, "E3")]
    out = {p.employee_id: p for p in register_people(rows)}
    assert out["E2"].employment_status == "Terminated" and out["E2"].termination_date.isoformat() == "2026-08-01"
    assert out["E1"].employment_status == "Active" and out["E1"].termination_date is None
    assert (out["E1"].salary_annual, out["E1"].bonus_annual, out["E1"].region) == (Decimal(150000), Decimal(15000), "West")


def test_a_blank_salary_stays_blank() -> None:
    person = register_people([_reg(CLOSE, "E1", regular_wages="12500")])[0]
    assert person.salary_annual is None and person.bonus_annual is None and person.annual_cash_cost is None


def test_a_team_with_an_unpaid_person_has_no_roster_cost() -> None:
    paid, unpaid = register_people([_reg(CLOSE, "E1", **PAID), _reg(CLOSE, "S1", "AE", "Sales")])
    month = [date(2026, 9, 1)]
    assert teams_without_pay([paid, unpaid], month) == {"Sales": 1}
    assert list(roster_cost_by_department([paid, unpaid], month)) == [(month[0], "Engineering")]


def test_a_planned_hire_takes_its_titles_quota_and_its_own_pay() -> None:
    current = register_people([
        _reg(CLOSE, "S1", "AE", "Sales", annual_quota_arr="800000", annual_salary="120000", commission_target="80000"),
        _reg(CLOSE, "S2", "AE", "Sales", annual_quota_arr="1000000", annual_salary="120000", commission_target="100000"),
    ])
    hires = planned_people(
        [_req("R1", "2026-11-01", department="Sales", role="AE", employee_id="F9", **{**PAID, "commission_target": ""}),
         _req("R0", "2026-09-10")], current, CLOSE)
    assert [h.employee_id for h in hires] == ["F9"]
    assert (hires[0].quota_capacity_arr, hires[0].commission_annual, hires[0].salary_annual) == (900000, 90000, 150000)
    assert hires[0].source == "Planned hire (R1)"


def test_the_list_is_the_register_plus_open_requisitions(monkeypatch) -> None:
    _tables(monkeypatch, actual_payroll_register=[_reg(CLOSE, "E1", **PAID), _reg("2026-10", "E8", **PAID)],
            actual_open_requisitions=[_req("R1", "2026-10-01", **PAID)],
            forecast_employees=[{"employee_id": "OLD", "employment_status": "Active", "hire_date": "2020-01-01"}])
    assert [p.employee_id for p in forecast_people(None, ORG, CLOSE)] == ["E1", "R1"]


def test_a_saved_forecast_brings_its_own_exits_and_hires(monkeypatch) -> None:
    saved = [
        {"forecast_version_id": "v", "employee_id": "E1", "employment_status": "Active", "hire_date": "2025-01-06",
         "termination_date": "2026-11-30", "base_salary": "1"},
        {"forecast_version_id": "v", "employee_id": "FEMP-26001", "employment_status": "Planned", "hire_date": "2026-12-01",
         "termination_date": "", "base_salary": "140000", "department": "Engineering", "role": "Engineer"},
    ]
    _tables(monkeypatch, actual_payroll_register=[_reg(CLOSE, "E1", **PAID)],
            actual_open_requisitions=[_req("R1", "2026-10-01")], forecast_employees=saved)
    out = {p.employee_id: p for p in forecast_people(None, ORG, CLOSE)}
    assert sorted(out) == ["E1", "FEMP-26001"]
    assert out["E1"].termination_date.isoformat() == "2026-11-30" and out["E1"].salary_annual == 150000


def test_a_hire_who_has_started_is_counted_once() -> None:
    current = register_people([_reg("2026-10", "FEMP-1", **PAID)])
    saved = [{"employee_id": "FEMP-1", "employment_status": "Planned", "hire_date": "2026-10-01"},
             {"employee_id": "FEMP-2", "employment_status": "Planned", "hire_date": "2026-10-15"}]
    assert [p.employee_id for p in with_saved_plan(current, saved, "2026-10")] == ["FEMP-1"]


def test_no_register_is_none(monkeypatch) -> None:
    _tables(monkeypatch, forecast_employees=[{"employee_id": "E1"}])
    assert forecast_people(None, ORG, CLOSE) is None
