"""
Board Workforce tab payload.

Closed months with a person-level payroll register count that register. A stub
row is not a person. Months after the close are the same people plus the hires
still to come: the forecast in use, or the month's open requisitions file. Payroll
dollars come from the GL only, quota capacity from the headcount plan and ramp
curves from the hiring ramp assumptions. Two checks sit beside GL
payroll: the payroll register must tie to the GL payroll it posted (commissions and the payroll
tax on them post from the commission build); roster cost is current pay for every month on
staff, a run-rate reasonableness check.

``workforce_board_payload`` is pure so the signed-out demo can be built from the same files.
"""

from __future__ import annotations

import re
import uuid
from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Any, Iterable

from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models.workforce import WorkforceHiringRampAssumption, WorkforceOpenRequisition
from app.services.dashboard.query_utils import fetch_table_rows, table_exists
from app.services.reporting.period_utils import (
    next_period,
    period_range,
    period_to_date,
    prior_period,
    to_period,
)
from app.services.workforce.constants import APPROVED_REQ_STATUSES
from app.services.workforce.gl_payroll import GL_PAYROLL_SOURCE, GlPayroll, GlPayrollSet, gl_payroll
from app.services.workforce.labor_bridge import build_labor_bridges
from app.services.workforce.legacy_headcount import LegacyHeadcountSnapshot, load_legacy_headcount_rows
from app.services.workforce.payroll_policies import REGISTER_TABLES, load_payroll_policies
from app.services.workforce.people import OPEN_REQ_TABLE, register_rows, saved_rows, snapshot_reqs
from app.services.workforce.roster import RosterEmployee, load_roster, on_roster, teams_without_pay

BOARD_WF_DEPARTMENTS: tuple[str, ...] = (
    "Sales",
    "Marketing",
    "R&D",
    "Product",
    "Customer Success",
    "Support",
    "G&A",
)
REQ_TABLES: dict[str, str] = {"Forecast": "forecast_open_requisitions", "Actual": "actual_open_requisitions"}
HEADCOUNT_PLAN_SOURCE = "headcount_plan"


def _ordered(names: Iterable[str]) -> list[str]:
    names = set(names)
    return [d for d in BOARD_WF_DEPARTMENTS if d in names] + sorted(names - set(BOARD_WF_DEPARTMENTS))


def _money(value: Decimal | float | int | None) -> float | None:
    return None if value is None else round(float(value), 2)


def _heads(
    roster: list[RosterEmployee], plan: list[LegacyHeadcountSnapshot], months: list[date]
) -> tuple[dict[str, list[int]], str | None]:
    """Heads by team and month: roster when loaded, otherwise headcount plan ending heads."""
    if any(e.counted for e in roster):
        out: dict[str, list[int]] = defaultdict(lambda: [0] * len(months))
        for employee in roster:
            for idx, month in enumerate(months):
                if on_roster(employee, month):
                    out[employee.department][idx] += 1
        return dict(out), "roster"
    if plan:
        index = {m: i for i, m in enumerate(months)}
        out = defaultdict(lambda: [0] * len(months))
        for row in plan:
            idx = index.get(row.period.replace(day=1))
            if idx is not None:
                out[row.department][idx] = int(row.headcount_ending)
        return dict(out), HEADCOUNT_PLAN_SOURCE
    return {}, None


def apply_engine_plan_after_close(
    total: list[int],
    plan: list[LegacyHeadcountSnapshot],
    months: list[date],
    close: date,
) -> tuple[list[int], list[int | None], list[int | None]]:
    """After the close, engine headcount rows replace the company total.

    May and June stay the roster. A row counts only when ``plan_source`` is ``engine``.
    Hires and exits stay None on months the engine did not write.
    """
    index = {m: i for i, m in enumerate(months)}
    by_month: dict[int, list[LegacyHeadcountSnapshot]] = defaultdict(list)
    for row in plan:
        if row.plan_source != "engine":
            continue
        period = row.period.replace(day=1)
        idx = index.get(period)
        if idx is None or period <= close:
            continue
        by_month[idx].append(row)
    hires: list[int | None] = [None] * len(months)
    exits: list[int | None] = [None] * len(months)
    out = list(total)
    for idx, rows in by_month.items():
        out[idx] = int(sum(row.headcount_ending for row in rows))
        hires[idx] = int(sum(row.new_hires for row in rows))
        exits[idx] = int(sum(row.attrition for row in rows))
    return out, hires, exits


def _budget_totals(
    budget_heads: dict[str, list[int]], budget_plan: list[LegacyHeadcountSnapshot], months: list[date]
) -> list[int] | None:
    """Budget heads by month. A budget saved from the engine carries its own headcount, which is the plan."""
    engine: dict[date, Decimal] = defaultdict(Decimal)
    for row in budget_plan:
        if row.plan_source == "engine":
            engine[row.period.replace(day=1)] += Decimal(str(row.headcount_ending))
    if not budget_heads and not engine:
        return None
    base = _totals(budget_heads, len(months)) if budget_heads else [0] * len(months)
    return [int(engine[month]) if month in engine else base[i] for i, month in enumerate(months)]


def _ytd_headcount(register: list[dict[str, Any]] | None, as_of_period: str) -> dict[str, Any] | None:
    """Average headcount for January through the close, against the same months last year.

    Every month in both windows has to be on the register. A missing month is left off
    rather than filled from December.
    """
    if not register or len(as_of_period) < 7:
        return None
    from app.services.workforce.register_headcount import register_window

    year = int(as_of_period[:4])
    month = int(as_of_period[5:7])
    if month < 1 or month > 12:
        return None
    current_keys = [f"{year:04d}-{index:02d}" for index in range(1, month + 1)]
    prior_keys = [f"{year - 1:04d}-{index:02d}" for index in range(1, month + 1)]
    current = register_window(register, current_keys)
    prior = register_window(register, prior_keys)
    if current is None or prior is None:
        return None
    return {
        "current_from": current["from"],
        "current_to": current["to"],
        "prior_from": prior["from"],
        "prior_to": prior["to"],
        "current_sum": current["total"],
        "prior_sum": prior["total"],
        "months": len(current_keys),
    }


def _totals(heads: dict[str, list[int]], size: int) -> list[int]:
    return [sum(series[i] for series in heads.values()) for i in range(size)]


def _req_start(row: dict[str, Any]) -> str | None:
    raw = row.get("planned_start_date") or row.get("target_hire_date")
    text = str(raw or "")[:7]
    return text if len(text) == 7 else None


def _req_start_on(row: dict[str, Any]) -> str | None:
    raw = row.get("planned_start_date") or row.get("target_hire_date")
    text = str(raw or "")[:10]
    if len(text) == 10 and text[4] == "-" and text[7] == "-":
        return text
    start = _req_start(row)
    return f"{start}-01" if start else None


def _req_salary(row: dict[str, Any]) -> float | None:
    """The salary a saved forecast wrote, or the one on the open requisitions file."""
    for name in ("salary_annual_override", "annual_salary"):
        raw = row.get(name)
        if raw is not None and str(raw).strip() != "":
            return round(float(str(raw).replace(",", "").replace("$", "")), 2)
    return None


def _req_bonus_pct(row: dict[str, Any]) -> float | None:
    raw = str(row.get("bonus_target_pct") or "").strip()
    return round(float(raw) * 100, 4) if raw else None


def _req_region(row: dict[str, Any], roster: list[RosterEmployee] | None, start: str | None) -> str:
    """Territory the hire is for. The requisition file rarely names one; the planned employee does."""
    named = str(row.get("region") or "").strip()
    if named:
        return named
    people = roster or []
    source = str(row.get("source") or "").strip()
    emp_id = source.split(" ", 1)[0] if source else ""
    if emp_id:
        match = next((e for e in people if e.employee_id == emp_id and e.region), None)
        if match and match.region:
            return match.region
    dept = str(row.get("department") or "")
    role = str(row.get("role") or "")
    level = str(row.get("level") or "")
    found: set[str] = set()
    for employee in people:
        if employee.department != dept or employee.role != role or not employee.region:
            continue
        if level and (employee.level or "") != level:
            continue
        if start and employee.hire_date and employee.hire_date.strftime("%Y-%m") != start:
            continue
        found.add(employee.region)
    return next(iter(found)) if len(found) == 1 else ""


def _req_approved(row: dict[str, Any]) -> bool:
    """The file's approval flag. A saved forecast version records the approval in ``approved_status`` instead."""
    if "approved_flag" not in row:
        return True
    flag = str(row.get("approved_flag") or "").strip().lower()
    if flag:
        return flag in {"yes", "y", "true", "1"}
    return str(row.get("approved_status") or "").strip().lower() in APPROVED_REQ_STATUSES


def _table_rows(db: Session, table: str, organization_id: uuid.UUID) -> list[dict[str, Any]]:
    try:
        return fetch_table_rows(db, table, organization_id) if table_exists(db, table) else []
    except SQLAlchemyError:
        db.rollback()
        return []


def _register_close(db: Session, organization_id: uuid.UUID, as_of_period: str) -> str | None:
    months = {str(r.get("period"))[:7] for r in register_rows(db, organization_id, as_of_period)}
    return max(months) if months else None


def base_forecast_reqs(db: Session, organization_id: uuid.UUID, as_of_period: str) -> list[dict[str, Any]]:
    """Open requisitions a new forecast starts from: the close month's file. A saved version's rows are its own edits.

    A company with no payroll register reads the requisitions on its base forecast file.
    """
    close = _register_close(db, organization_id, as_of_period)
    if close:
        return _open_reqs(snapshot_reqs(_table_rows(db, OPEN_REQ_TABLE, organization_id), close), as_of_period)
    table = REQ_TABLES["Forecast"]
    if not table_exists(db, table):
        return []
    rows = [
        dict(row)
        for row in db.execute(
            text(f'select * from "{table}" where cast(organization_id as text) = :org'), {"org": str(organization_id)}
        ).mappings()
    ]
    base = [row for row in rows if not str(row.get("forecast_version_id") or "").strip()]
    roster, _ = load_roster(db, organization_id, "Forecast")
    return _open_reqs(base, as_of_period, roster)


def _open_reqs(
    reqs: list[dict[str, Any]], as_of_period: str, roster: list[RosterEmployee] | None = None
) -> list[dict[str, Any]]:
    out = []
    for row in reqs:
        status = str(row.get("status") or row.get("approved_status") or "").strip().lower()
        start = _req_start(row)
        if status not in APPROVED_REQ_STATUSES:
            continue
        if not _req_approved(row):
            continue
        if start is None or start <= as_of_period:
            continue
        out.append(
            {
                "id": str(row.get("req_id") or ""),
                "dept": str(row.get("department") or ""),
                "role": str(row.get("role") or ""),
                "level": str(row.get("level") or ""),
                "region": _req_region(row, roster, start),
                "pri": str(row.get("priority") or "").strip().title(),
                "start": start,
                "start_on": _req_start_on(row),
                "salary": _req_salary(row),
                "bonusPct": _req_bonus_pct(row),
                "emp": str(row.get("employee_id") or ""),
            }
        )
    return sorted(out, key=lambda r: (r["start"], r["id"]))


def _ramp_curves(ramp: list[dict[str, Any]]) -> dict[str, list[float]]:
    by_curve: dict[str, dict[int, float]] = defaultdict(dict)
    for row in ramp:
        by_curve[str(row["ramp_months"])][int(row["month"])] = float(row["pct"])
    return {
        k: [round(v[m] * 100, 1) for m in sorted(v)]
        for k, v in sorted(by_curve.items(), key=lambda kv: float(kv[0]))
    }


def _roster_rows(roster: list[RosterEmployee], close: date) -> list[dict[str, Any]]:
    rows = []
    for e in roster:
        if not on_roster(e, close):
            continue
        rows.append(
            {
                "id": e.employee_id,
                "name": e.name,
                "dept": e.department,
                "sub": e.sub_department,
                "role": e.role,
                "lvl": e.level or "",
                "region": e.region or "",
                "status": e.employment_status,
                "hire": e.hire_date.isoformat() if e.hire_date else None,
                "base": _money(e.salary_annual),
                "bonus": _money(e.bonus_annual),
                "commission": _money(e.commission_annual),
                "variable": None
                if e.bonus_annual is None and e.commission_annual is None
                else _money((e.bonus_annual or 0) + (e.commission_annual or 0)),
                "cost": _money(e.annual_cash_cost),
                "quota": _money(e.quota_capacity_arr or 0),
                "ramp": e.months_to_full_productivity,
            }
        )
    order = {d: i for i, d in enumerate(_ordered(r["dept"] for r in rows))}
    return sorted(rows, key=lambda r: (order[r["dept"]], r["id"]))


def _req_of(source: str) -> str:
    """The requisition a hire fills or filled, as the people list names it."""
    found = re.search(r"\b(?:FREQ|BREQ|REQ)-\d+\b", source or "")
    return found.group(0) if found else ""


def _year_end_rows(roster: list[RosterEmployee], year_end: date) -> list[dict[str, Any]]:
    """Employees on the roster at the year's last month: the next budget's beginning people, levels and pay."""
    rows = [
        {
            "id": e.employee_id,
            "name": e.name,
            "dept": e.department,
            "sub": e.sub_department,
            "role": e.role,
            "lvl": e.level or "",
            "region": e.region or "",
            "base": _money(e.salary_annual),
            "bonus": _money(e.bonus_annual),
            "commission": _money(e.commission_annual),
            "quota": _money(e.quota_capacity_arr),
            "ramp": e.months_to_full_productivity,
            "hire": e.hire_date.isoformat() if e.hire_date else None,
            "req": _req_of(e.source),
        }
        for e in roster
        if on_roster(e, year_end)
    ]
    return sorted(rows, key=lambda r: (r["dept"], r["lvl"], r["id"]))


PAYROLL_PARTS: tuple[str, ...] = ("wages", "bonus", "benefits", "commissions", "labor")


def _month_payroll(payroll: GlPayrollSet, month: date) -> GlPayroll:
    out = GlPayroll()
    for (period, _), value in payroll.by_department.items():
        if period == month:
            for key in PAYROLL_PARTS:
                setattr(out, key, getattr(out, key) + getattr(value, key))
    return out


def _register_by_team(register: list[dict[str, Any]], months: list[date]) -> dict[str, Decimal]:
    in_range = set(months)
    out: dict[str, Decimal] = defaultdict(Decimal)
    for r in register:
        text = str(r.get("period") or "")[:7]
        if len(text) != 7 or period_to_date(text) not in in_range:
            continue
        amount = str(r.get("total_payroll_cost") or "").replace(",", "").strip()
        if amount:
            out[str(r.get("department") or "").strip() or "Unassigned"] += Decimal(amount)
    return out


def _payroll_check(
    roster: list[RosterEmployee], payroll: GlPayrollSet, closed: list[date], register: list[dict[str, Any]] | None
) -> dict[str, Any]:
    """Register and roster cost vs GL payroll by team over the closed months; reports use GL payroll.

    The register ties to the GL payroll it posted; ``register`` is None when no register is loaded."""
    gl_months = [m for m in closed if m in payroll.periods()]
    gl: dict[str, Decimal] = defaultdict(Decimal)
    gl_posted: dict[str, Decimal] = defaultdict(Decimal)
    cost: dict[str, Decimal] = defaultdict(Decimal)
    for (period, team), value in payroll.by_department.items():
        if period in gl_months:
            gl[team] += value.total
    for (period, team), value in payroll.from_register.items():
        if period in gl_months:
            gl_posted[team] += value
    unpriced = teams_without_pay(roster, gl_months)
    for e in roster:
        if e.annual_cash_cost is None:
            continue
        monthly = e.annual_cash_cost / 12
        for m in gl_months:
            if on_roster(e, m):
                cost[e.department] += monthly
    reg = _register_by_team(register, gl_months) if register else None
    teams = set(gl) | set(cost) | set(reg or {})
    rows = []
    for t in _ordered(teams):
        g, c = gl.get(t, Decimal(0)), cost.get(t, Decimal(0))
        p = gl_posted.get(t, Decimal(0))
        known = t not in unpriced  # someone on staff has no salary: no roster cost, not a low one
        row = {"team": t, "roster": _money(c) if known else None, "gl": _money(g), "variance": _money(c - g) if known else None,
               "gl_from_register": _money(p), "register": None, "register_variance": None}
        if reg is not None:
            r = reg.get(t, Decimal(0))
            row["register"] = _money(r)
            row["register_variance"] = _money(r - p)
        rows.append(row)
    span = f"{gl_months[0]:%Y-%m} to {gl_months[-1]:%Y-%m}" if gl_months else None
    return {"span": span, "rows": rows, "register_loaded": reg is not None, "no_salary": sum(unpriced.values())}


def _apply_register_actuals(
    heads: dict[str, list[int]],
    total: list[int],
    roster: list[RosterEmployee],
    months: list[date],
    close: date,
    close_idx: int,
    register: list[dict[str, Any]] | None,
) -> tuple[dict[str, list[Any]], list[Any], bool, dict[str, Any] | None]:
    """Replace closed months with the payroll register when it names people.

    Months after the close stay on the forecast roster. A closed month whose
    register is only department stubs is left empty, so the roster is not shown
    as the actual. The tie says whether the forecast roster's close month is
    the same people count as the register.
    """
    if register is None:
        return heads, total, False, None
    from app.services.workforce.register_headcount import person_counts_by_month

    counted = person_counts_by_month(register)
    roster_at_close = {
        dept: sum(1 for person in roster if person.department == dept and on_roster(person, close))
        for dept in {person.department for person in roster}
    }
    close_key = f"{close:%Y-%m}"
    close_counts = counted.get(close_key)
    for idx, month in enumerate(months):
        if month > close:
            continue
        counts = counted.get(f"{month:%Y-%m}")
        if counts is None:
            for series in heads.values():
                if idx < len(series):
                    series[idx] = None
            if idx < len(total):
                total[idx] = None
            continue
        for dept, series in heads.items():
            if idx < len(series):
                series[idx] = counts.get(dept, 0)
        for dept, people in counts.items():
            if dept in heads:
                continue
            series = [None] * len(months)
            series[idx] = people
            heads[dept] = series
        if idx < len(total):
            total[idx] = sum(counts.values())
    tie = None
    if close_counts is not None:
        gaps = []
        names = set(close_counts) | set(roster_at_close)
        for dept in sorted(names):
            actual = close_counts.get(dept, 0)
            forward = roster_at_close.get(dept, 0)
            if actual != forward:
                gaps.append({"department": dept, "actual": actual, "forecast": forward})
        tie = {
            "actual": sum(close_counts.values()),
            "forecast": sum(roster_at_close.values()),
            "matches": not gaps,
            "departments": gaps,
        }
    return heads, total, close_counts is not None and close_idx >= 0, tie


def workforce_board_payload(
    *,
    as_of_period: str,
    roster: list[RosterEmployee],
    budget_roster: list[RosterEmployee],
    plan: list[LegacyHeadcountSnapshot],
    budget_plan: list[LegacyHeadcountSnapshot],
    payroll: GlPayrollSet,
    reqs: list[dict[str, Any]],
    ramp: list[dict[str, Any]],
    roster_source: str | None,
    payroll_policies: dict[str, Any] | None = None,
    register: list[dict[str, Any]] | None = None,
    actual_payroll: GlPayrollSet | None = None,
    budget_payroll: GlPayrollSet | None = None,
) -> dict[str, Any]:
    year = as_of_period[:4]
    periods = period_range(f"{year}-01", f"{year}-12")
    months = [period_to_date(p) for p in periods]
    close = period_to_date(as_of_period)
    close_idx = periods.index(as_of_period) if as_of_period in periods else len(periods) - 1

    heads, heads_kind = _heads(roster, plan, months)
    budget_heads, _ = _heads(budget_roster, budget_plan, months)
    total = _totals(heads, len(months))
    total, hires_total, exits_total = apply_engine_plan_after_close(total, plan, months, close)
    budget_total = _budget_totals(budget_heads, budget_plan, months)

    gl_months = payroll.periods()
    teams = _ordered(team for (period, team) in payroll.by_department if period in set(months))
    by_team = {
        t: [_money(payroll.by_department.get((m, t), GlPayroll()).total) if m in gl_months else None for m in months]
        for t in teams
    }
    month_totals = [_month_payroll(payroll, m) if m in gl_months else None for m in months]
    parts = {
        key: [_money(getattr(t, key)) if t is not None else None for t in month_totals]
        for key in PAYROLL_PARTS
    }

    plan_index = defaultdict(lambda: [Decimal(0), Decimal(0)])
    for row in plan:
        # A forecast saved before quota was on its rows shows no capacity, not $0 and not another file's.
        if not row.has_quota and row.period.replace(day=1) > close:
            continue
        slot = plan_index[row.period.replace(day=1)]
        slot[0] += row.quota_capacity_arr
        slot[1] += row.productive_quota_capacity_arr
    quota = [_money(plan_index[m][0]) if m in plan_index else None for m in months]
    quota_ramped = [_money(plan_index[m][1]) if m in plan_index else None for m in months]
    # Close month without an Actual plan row is 0 — never inherit open-month Forecast capacity.
    if 0 <= close_idx < len(months) and close not in plan_index:
        quota[close_idx] = 0
        quota_ramped[close_idx] = 0

    open_reqs = _open_reqs(reqs, as_of_period, roster)
    roster_as_of = close
    payroll_total = [_money(t.total) if t is not None else None for t in month_totals]
    check_months = months[: close_idx + 1]
    # An empty close stays an actual month. Forecast payroll, planned hires, and plan quota wait for the file.
    if actual_payroll is not None and close not in actual_payroll.periods() and 0 <= close_idx < len(months):
        held = period_to_date(prior_period(as_of_period))
        roster_as_of = held
        for dept, series in heads.items():
            if close_idx < len(series):
                series[close_idx] = sum(1 for person in roster if person.department == dept and on_roster(person, held))
        if close_idx < len(total):
            total[close_idx] = sum(series[close_idx] for series in heads.values() if close_idx < len(series))
        if close_idx < len(payroll_total):
            payroll_total[close_idx] = None
        for series in by_team.values():
            if close_idx < len(series):
                series[close_idx] = None
        for series in parts.values():
            if close_idx < len(series):
                series[close_idx] = None
        if close_idx < len(quota):
            quota[close_idx] = 0
        if close_idx < len(quota_ramped):
            quota_ramped[close_idx] = 0
        check_months = [month for month in check_months if month != close]
    heads, total, close_from_register, close_tie = _apply_register_actuals(
        heads, total, roster, months, close, close_idx, register
    )
    roster_rows = _roster_rows(roster, roster_as_of) if heads_kind == "roster" else []

    return {
        "months": periods,
        "close_month": as_of_period,
        "departments": _ordered(heads),
        "heads": {d: heads[d] for d in _ordered(heads)},
        "heads_total": total,
        "heads_budget_total": budget_total,
        "hires_total": hires_total,
        "exits_total": exits_total,
        "ytd_headcount": _ytd_headcount(register, as_of_period),
        "heads_source": "actual_payroll_register" if close_from_register else (
            roster_source if heads_kind == "roster" else heads_kind
        ),
        "heads_forward_source": roster_source,
        "close_headcount_tie": close_tie,
        "payroll": payroll_total,
        "payroll_by_team": by_team,
        "payroll_parts": parts,
        "payroll_source": GL_PAYROLL_SOURCE,
        "quota": quota,
        "quota_ramped": quota_ramped,
        "quota_source": HEADCOUNT_PLAN_SOURCE if plan else None,
        "reqs": open_reqs,
        "ramp": _ramp_curves(ramp),
        "roster": roster_rows,
        "year_end_month": periods[-1],
        "year_end_roster": _year_end_rows(roster, months[-1]) if heads_kind == "roster" else [],
        "payroll_check": _payroll_check(roster, payroll, check_months, register)
        if heads_kind == "roster"
        else {"span": None, "rows": [], "register_loaded": False},
        "payroll_policies": payroll_policies or {"version": None, "policies": [], "retirement_match_realized": None},
        "summary": {
            "close_hc": total[close_idx] if heads else None,
            "start_hc": total[0] if heads else None,
            "dec_hc": total[-1] if heads else None,
            "budget_close_hc": budget_total[close_idx] if budget_total else None,
            "open_reqs": len(open_reqs),
            "close_payroll": payroll_total[close_idx],
        },
        "labor_bridges": build_labor_bridges(
            close=close,
            roster=roster,
            budget_roster=budget_roster,
            actual_payroll=actual_payroll if actual_payroll is not None else payroll,
            budget_payroll=budget_payroll,
        ),
    }


def _forecast_reqs(db: Session, organization_id: uuid.UUID, close: str) -> list[dict[str, Any]]:
    """The forecast's own requisitions when one is in use, otherwise the close month's open requisitions file."""
    held = _register_close(db, organization_id, close)
    if held is None:
        return _load_reqs(db, organization_id, "Forecast")
    own = saved_rows(db, organization_id, REQ_TABLES["Forecast"])
    if own or saved_rows(db, organization_id):
        return own
    return snapshot_reqs(_table_rows(db, OPEN_REQ_TABLE, organization_id), held)


def _load_reqs(db: Session, organization_id: uuid.UUID, version: str) -> list[dict[str, Any]]:
    table = REQ_TABLES.get(version)
    try:
        if table and table_exists(db, table):
            rows = fetch_table_rows(db, table, organization_id)
            if rows:
                return rows
    except SQLAlchemyError:
        db.rollback()
    uploads = db.scalars(
        select(WorkforceOpenRequisition).where(
            WorkforceOpenRequisition.organization_id == organization_id,
            WorkforceOpenRequisition.version == version,
        )
    )
    return [
        {
            "req_id": r.req_id,
            "department": r.department,
            "role": r.role,
            "level": r.level,
            "priority": r.priority,
            "approved_status": r.approved_status,
            "planned_start_date": r.planned_start_date,
            "target_hire_date": r.target_hire_date,
            "salary_annual_override": r.salary_annual_override,
        }
        for r in uploads
    ]


def _load_ramp(db: Session, organization_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(WorkforceHiringRampAssumption).where(
            WorkforceHiringRampAssumption.organization_id == organization_id,
            WorkforceHiringRampAssumption.department == "*",
            WorkforceHiringRampAssumption.role == "*",
        )
    ).all()
    versions = {r.version for r in rows}
    version = "Forecast" if "Forecast" in versions else next(iter(sorted(versions)), None)
    return [
        {"ramp_months": r.level, "month": r.month_offset + 1, "pct": r.productivity_pct}
        for r in rows
        if r.version == version and r.level
    ]


def _roster_covers(roster: list[RosterEmployee], month: date) -> bool:
    """True when a counted employee was hired in or before ``month`` (or has no hire date)."""
    for employee in roster:
        if not employee.counted:
            continue
        if employee.hire_date is None or employee.hire_date.replace(day=1) <= month:
            return True
    return False


def history_heads(db: Session, organization_id: uuid.UUID, periods: list[str]) -> dict[str, int]:
    """Total heads per closed month from the payroll register when it names people.

    A month that is only a department stub is omitted. With no person rows, the
    actual roster is used, otherwise the actual headcount plan.

    Also returns the month before the window when that opening is known. The overview charts
    use it as the first year's BOP. A roster that reaches the first month supplies last
    December's count, including zero. A headcount plan supplies the first month's beginning heads.
    """
    if not periods:
        return {}
    try:
        from app.services.workforce.register_headcount import person_counts_by_month

        loaded = _load_register(db, organization_id)
        counted = person_counts_by_month(loaded) if isinstance(loaded, list) and loaded else {}
    except Exception:
        counted = {}
    if counted:
        return {period: sum(counted[period].values()) for period in periods if period in counted}
    first = period_to_date(periods[0])
    opening = period_to_date(prior_period(periods[0]))
    months = [opening] + [period_to_date(p) for p in periods]
    roster, _ = load_roster(db, organization_id, "Actual")
    has_roster = any(e.counted for e in roster)
    plan = [] if has_roster else load_legacy_headcount_rows(
        db, organization_id, scenario="Actual", start_period=first, end_period=months[-1]
    )
    heads, _ = _heads(roster, plan, months)
    if not heads and not plan:
        return {}
    covered = set(months) if has_roster else {row.period.replace(day=1) for row in plan}
    total = _totals(heads, len(months)) if heads else [0] * len(months)
    out = {p: total[i + 1] for i, p in enumerate(periods) if months[i + 1] in covered}
    if has_roster and _roster_covers(roster, first):
        out[prior_period(periods[0])] = total[0]
    elif not has_roster:
        beginnings = [row.headcount_beginning for row in plan if row.period.replace(day=1) == first]
        if beginnings:
            out[prior_period(periods[0])] = int(round(float(sum(beginnings))))
    return out


def build_workforce_payload(db: Session, organization_id: uuid.UUID, *, as_of_period: str) -> dict[str, Any]:
    year = int(as_of_period[:4])
    start, end = date(year, 1, 1), date(year, 12, 1)
    close = to_period(as_of_period)
    roster, roster_source = load_roster(db, organization_id, "Forecast", close)
    budget_roster, _ = load_roster(db, organization_id, "Budget")
    # Closed months: Actual headcount plan. Open months: Forecast. Never paint Forecast capacity onto close.
    actual_plan = load_legacy_headcount_rows(
        db, organization_id, scenario="Actual", start_period=start, end_period=period_to_date(close)
    )
    open_start = period_to_date(next_period(close))
    forecast_plan = (
        load_legacy_headcount_rows(
            db, organization_id, scenario="Forecast", start_period=open_start, end_period=end
        )
        if open_start <= end
        else []
    )
    return workforce_board_payload(
        as_of_period=close,
        roster=roster,
        budget_roster=budget_roster,
        plan=list(actual_plan) + list(forecast_plan),
        budget_plan=load_legacy_headcount_rows(db, organization_id, scenario="Budget", start_period=start, end_period=end),
        payroll=gl_payroll(db, organization_id, "Forecast"),
        actual_payroll=gl_payroll(db, organization_id, "Actual"),
        budget_payroll=gl_payroll(db, organization_id, "Budget"),
        reqs=_forecast_reqs(db, organization_id, close),
        ramp=_load_ramp(db, organization_id),
        roster_source=roster_source,
        payroll_policies=load_payroll_policies(db, organization_id, as_of_period=as_of_period),
        register=_load_register(db, organization_id),
    )


def budget_labor_walk(db: Session, organization_id: uuid.UUID, as_of_period: str) -> dict[str, Any] | None:
    """Close-versus-budget compensation walk, the same bars the board builds.

    Only a walk that lands on GL compensation is returned. Commissions are not in that total.
    """
    payload = build_workforce_payload(db, organization_id, as_of_period=as_of_period)
    for bridge in payload.get("labor_bridges") or []:
        if bridge.get("id") != "budget" or not bridge.get("available") or not bridge.get("ties"):
            continue
        bars = [
            {
                "key": bar.get("key"),
                "label": bar.get("label"),
                "amount": bar.get("amount"),
                "heads": bar.get("heads"),
            }
            for bar in (bridge.get("bars") or [])
            if bar.get("amount") not in (None, 0)
        ]
        if not bars:
            return None
        return {
            "beginning": bridge.get("beginning"),
            "ending": bridge.get("ending"),
            "change": bridge.get("change"),
            "bars": bars,
        }
    return None


def labor_mix(db: Session, organization_id: uuid.UUID, as_of_period: str) -> dict[str, Any] | None:
    """Salaries, taxes and benefits, and bonus by department, actual and budget.

    The same GL split the board uses. Commissions stay out. Missing either side
    leaves the people chart on its total.
    """
    from app.services.workforce.gl_payroll import gl_payroll

    close = period_to_date(as_of_period)

    def side(version: str) -> dict[str, dict[str, float]]:
        payroll = gl_payroll(db, organization_id, version)
        out: dict[str, dict[str, float]] = {}
        for (period, department), gl in payroll.by_department.items():
            if period != close or not department:
                continue
            out[department] = {
                "salaries": float(gl.wages + gl.labor),
                "taxes_benefits": float(gl.benefits),
                "variable": float(gl.bonus),
            }
        return out

    actual, budget = side("Actual"), side("Budget")
    if not actual or not budget:
        return None
    return {"actual": actual, "budget": budget}


def _load_register(db: Session, organization_id: uuid.UUID) -> list[dict[str, Any]]:
    table = REGISTER_TABLES["Actual"]
    try:
        return fetch_table_rows(db, table, organization_id) if table_exists(db, table) else []
    except SQLAlchemyError:
        db.rollback()
        return []
