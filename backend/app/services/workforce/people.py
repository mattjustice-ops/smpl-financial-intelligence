"""
The forecast's people: who is on the payroll register at the close, then the hires still to come.

The register names every person each month. Its salary, bonus target, commission target and territory
columns are what a plan needs to carry that person forward. Ramp and sub-department come from the
month's quota file. Hires after the close are the saved forecast's own planned people when that forecast
is in use, otherwise the month's open requisitions file. No separate forecast employee file is read.

A person with no salary on the register keeps a blank salary. Nothing is filled from what was paid.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import replace
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.services.dashboard.query_utils import fetch_table_rows, table_exists
from app.services.workforce.payroll_policies import REGISTER_TABLES, load_payroll_policies
from app.services.workforce.register_headcount import (
    is_person_row,
    next_month,
    req_in_snapshot,
    req_is_open,
    req_start_month,
)
from app.services.workforce.roster import RosterEmployee, _dec, _day, _int, _text, employee_from_loaded_row

PEOPLE_SOURCE = REGISTER_TABLES["Actual"]
OPEN_REQ_TABLE = "actual_open_requisitions"
QUOTA_TABLE = "actual_sales_quotas"
SAVED_PEOPLE_TABLE = "forecast_employees"
ZERO = Decimal("0")


def _month(value: Any) -> str:
    text = str(value or "")[:7]
    return text if len(text) == 7 else ""


def _rows(session: Session, table: str, organization_id: uuid.UUID) -> list[dict[str, Any]]:
    try:
        return fetch_table_rows(session, table, organization_id) if table_exists(session, table) else []
    except SQLAlchemyError:
        session.rollback()
        return []


def register_rows(session: Session, organization_id: uuid.UUID, as_of: str | None = None) -> list[dict[str, Any]]:
    """Person rows on the payroll register through ``as_of``."""
    return [
        r
        for r in _rows(session, PEOPLE_SOURCE, organization_id)
        if is_person_row(r) and _month(r.get("period")) and (as_of is None or _month(r.get("period")) <= as_of)
    ]


def benefits_load(pay: Decimal, policies: dict[str, Any], close: str) -> Decimal:
    """Payroll tax, 401(k) match and health premium over pay, the rates both engines plan with."""
    if pay <= 0:
        return ZERO

    def rate(name: str) -> Decimal:
        found = [p for p in policies.get("policies") or [] if p["policy"] == name and isinstance(p["value"], (int, float))
                 and (p.get("effective_from") or "") <= close and (not p.get("effective_to") or p["effective_to"] >= close)]
        return Decimal(str(max(found, key=lambda p: p.get("effective_from") or "")["value"])) if found else ZERO

    match = (policies.get("retirement_match_realized") or {}).get("rate") or 0
    return rate("employer_payroll_tax_rate") + Decimal(str(match)) + rate("health_benefits_monthly") * 12 / pay


def _priced(person: RosterEmployee, policies: dict[str, Any], close: str) -> RosterEmployee:
    """Fully loaded cost from the person's own pay. Blank pay stays unpriced."""
    if person.salary_annual is None:
        return person
    pay = person.salary_annual + (person.bonus_annual or ZERO)
    load = benefits_load(pay, policies, close)
    return replace(person, benefits_load_pct=load, annual_cash_cost=(pay + (person.commission_annual or ZERO)) * (1 + load))


def _pay(row: dict[str, Any]) -> tuple[Decimal | None, Decimal | None, Decimal | None]:
    salary = _dec(row.get("annual_salary"))
    pct = _dec(row.get("bonus_target_pct"))
    bonus = salary * pct if salary is not None and pct is not None else None
    return salary, bonus, _dec(row.get("commission_target"))


def register_people(
    rows: list[dict[str, Any]],
    *,
    quota_rows: list[dict[str, Any]] | None = None,
    req_rows: list[dict[str, Any]] | None = None,
    policies: dict[str, Any] | None = None,
) -> list[RosterEmployee]:
    """One entry per person ever on the register, from their latest month.

    Someone not on the last month left the month after they were last paid, so the count on staff in any
    month is that month's register.
    """
    latest: dict[str, dict[str, Any]] = {}
    for row in rows:
        key = _text(row.get("employee_id"))
        if key not in latest or _month(row.get("period")) > _month(latest[key].get("period")):
            latest[key] = row
    if not latest:
        return []
    close = max(_month(r.get("period")) for r in latest.values())
    by_person: dict[str, dict[str, Any]] = {}
    by_role: dict[tuple[str, str], set[int]] = defaultdict(set)
    for q in sorted(quota_rows or [], key=lambda q: _month(q.get("period"))):
        if _month(q.get("period")) > close:
            continue
        by_person[_text(q.get("employee_id"))] = q
        ramp = _int(q.get("productivity_ramp_months"))
        if ramp is not None:
            by_role[(_text(q.get("department")), _text(q.get("role")))].add(ramp)
    filled = {_text(r.get("employee_id")): _text(r.get("req_id")) for r in req_rows or [] if _text(r.get("employee_id"))}
    out = []
    for key, row in sorted(latest.items()):
        seen = _month(row.get("period"))
        left = seen < close
        department, role = _text(row.get("department")), _text(row.get("role"))
        own = by_person.get(key) or {}
        ramps = by_role.get((department, role)) or set()
        ramp = _int(own.get("productivity_ramp_months"))
        salary, bonus, commission = _pay(row)
        out.append(
            _priced(
                RosterEmployee(
                    employee_id=key,
                    department=department,
                    role=role,
                    level=_text(row.get("level")) or None,
                    region=_text(row.get("region")) or None,
                    employment_status="Terminated" if left else "Active",
                    hire_date=_day(row.get("hire_date")),
                    termination_date=date.fromisoformat(next_month(seen) + "-01") if left else None,
                    salary_annual=salary,
                    bonus_annual=bonus,
                    commission_annual=commission,
                    equity_sbc_annual=None,
                    benefits_load_pct=None,
                    quota_capacity_arr=_dec(row.get("annual_quota_arr")),
                    productivity_ramp_pct=None,
                    months_to_full_productivity=ramp if ramp is not None else (next(iter(ramps)) if len(ramps) == 1 else None),
                    annual_cash_cost=None,
                    name=_text(row.get("employee_name")),
                    sub_department=_text(own.get("sub_department")),
                    source=f"Hired on {filled[key]}" if filled.get(key) else "",
                ),
                policies or {},
                close,
            )
        )
    return out


def snapshot_reqs(rows: list[dict[str, Any]], close: str) -> list[dict[str, Any]]:
    """The open requisitions file as of the close."""
    return [r for r in rows if req_in_snapshot(r, close)]


def planned_people(
    reqs: list[dict[str, Any]], current: list[RosterEmployee], close: str, policies: dict[str, Any] | None = None
) -> list[RosterEmployee]:
    """One person per open requisition that starts after the close.

    A hire into a title that carries quota takes that title's average quota and commission target, and its ramp.
    """
    title: dict[tuple[str, str], list[RosterEmployee]] = defaultdict(list)
    for person in current:
        if person.employment_status == "Active":
            title[(person.department, person.role)].append(person)

    def average(values: list[Decimal]) -> Decimal | None:
        return sum(values, ZERO) / len(values) if values else None

    out = []
    for row in sorted(reqs, key=lambda r: (req_start_month(r), _text(r.get("req_id")))):
        start = req_start_month(row)
        if not req_is_open(row) or len(start) != 7 or start <= close:
            continue
        peers = title.get((_text(row.get("department")), _text(row.get("role")))) or []
        carriers = [p for p in peers if (p.quota_capacity_arr or ZERO) > 0]
        ramps = {p.months_to_full_productivity for p in peers if p.months_to_full_productivity is not None}
        salary, bonus, commission = _pay(row)
        req_id = _text(row.get("req_id"))
        out.append(
            _priced(
                RosterEmployee(
                    employee_id=_text(row.get("employee_id")) or req_id,
                    department=_text(row.get("department")),
                    role=_text(row.get("role")),
                    level=_text(row.get("level")) or None,
                    region=_text(row.get("region")) or None,
                    employment_status="Planned",
                    hire_date=_day(row.get("planned_start_date") or row.get("target_hire_date")),
                    termination_date=None,
                    salary_annual=salary,
                    bonus_annual=bonus,
                    commission_annual=commission
                    if commission is not None
                    else average([p.commission_annual for p in carriers if p.commission_annual is not None]),
                    equity_sbc_annual=None,
                    benefits_load_pct=None,
                    quota_capacity_arr=average([p.quota_capacity_arr for p in carriers if p.quota_capacity_arr]) or ZERO,
                    productivity_ramp_pct=None,
                    months_to_full_productivity=next(iter(ramps)) if len(ramps) == 1 else None,
                    annual_cash_cost=None,
                    sub_department=_text(row.get("sub_department")),
                    source=f"Planned hire ({req_id})" if req_id else "Planned hire",
                ),
                policies or {},
                close,
            )
        )
    return out


def with_saved_plan(current: list[RosterEmployee], saved: list[dict[str, Any]], close: str) -> list[RosterEmployee]:
    """The register's people with a saved forecast's exits and planned hires after the close."""
    plan = [employee_from_loaded_row(r) for r in saved]
    leaving = {
        p.employee_id: p.termination_date for p in plan if p.termination_date and _month(p.termination_date.isoformat()) > close
    }
    out = [
        replace(p, termination_date=leaving[p.employee_id]) if p.employment_status == "Active" and p.employee_id in leaving else p
        for p in current
    ]
    have = {p.employee_id for p in current}
    out += [
        p for p in plan
        if p.planned and p.employee_id not in have and p.hire_date and _month(p.hire_date.isoformat()) > close
    ]
    return out


def saved_rows(session: Session, organization_id: uuid.UUID, table: str = SAVED_PEOPLE_TABLE) -> list[dict[str, Any]]:
    """Rows a saved forecast wrote, for the forecast in use or selected. The original upload is not one of them."""
    return [r for r in _rows(session, table, organization_id) if _text(r.get("forecast_version_id"))]


def forecast_people(
    session: Session, organization_id: uuid.UUID, as_of: str | None = None
) -> list[RosterEmployee] | None:
    """The one people list. ``None`` when the company has no payroll register that names people."""
    rows = register_rows(session, organization_id, as_of)
    if not rows:
        return None
    close = max(_month(r.get("period")) for r in rows)
    policies = load_payroll_policies(session, organization_id, as_of_period=close)
    reqs = _rows(session, OPEN_REQ_TABLE, organization_id)
    current = register_people(
        rows, quota_rows=_rows(session, QUOTA_TABLE, organization_id), req_rows=reqs, policies=policies
    )
    saved = saved_rows(session, organization_id)
    if saved:
        return with_saved_plan(current, saved, close)
    return current + planned_people(snapshot_reqs(reqs, close), current, close, policies)


def employee_row(person: RosterEmployee) -> dict[str, Any]:
    """A person in the employee file's own columns."""
    bonus, commission = person.bonus_annual, person.commission_annual
    return {
        "employee_id": person.employee_id,
        "employee_name": person.name,
        "department": person.department,
        "sub_department": person.sub_department,
        "role": person.role,
        "level": person.level,
        "region": person.region,
        "employment_status": person.employment_status,
        "hire_date": person.hire_date.isoformat() if person.hire_date else None,
        "termination_date": person.termination_date.isoformat() if person.termination_date else None,
        "base_salary": person.salary_annual,
        "variable_comp": None if bonus is None and commission is None else (bonus or ZERO) + (commission or ZERO),
        "commission_target": commission,
        "quota_carrying": "Yes" if (person.quota_capacity_arr or ZERO) > 0 else "No",
        "annual_quota_arr": person.quota_capacity_arr,
        "productivity_ramp_months": person.months_to_full_productivity,
    }


def forecast_people_rows(session: Session, organization_id: uuid.UUID, as_of: str | None = None) -> list[dict[str, Any]] | None:
    people = forecast_people(session, organization_id, as_of)
    return None if people is None else [employee_row(p) for p in people]
