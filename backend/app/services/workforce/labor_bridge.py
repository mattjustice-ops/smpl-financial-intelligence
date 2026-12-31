"""Dollar labor bridge for compensation commentary.

Hires and departures are priced from the roster's current salary, bonus, and benefits
load. Commissions are excluded. The roster keeps one pay rate, so a month-over-month
mix or raise cannot be separated and stays in the GL reconciling bar. That bar is the
amount that makes the bridge land on GL compensation. Versus budget, the same employee
ID at a different salary is a rate bar. Seats that sit on only one roster are not all
turnover: within a department they offset, and only the headcount that does not offset
is a hire or a departure. The pay difference on the offsetting seats is its own bar.

The board reads these saved bars. It does not recompute them.
"""

from __future__ import annotations

import calendar
from collections import defaultdict
from dataclasses import replace
from datetime import date
from decimal import Decimal
from typing import Any

from app.services.reporting.period_utils import period_to_date, prior_period, to_period
from app.services.workforce.gl_payroll import GlPayroll, GlPayrollSet
from app.services.workforce.roster import RosterEmployee, on_roster

CENT = Decimal("0.01")
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

COMPENSATION_INCLUDES = (
    "wages, severance, bonus, benefits, payroll taxes, retirement match, and unsplit labor"
)
PRICE_BASIS = (
    "Hires and departures are the current roster salary, bonus, and benefits load divided by 12. "
    "Commissions are excluded. One roster pay rate cannot separate mix or raises, so those stay "
    "in GL reconciling, which is what makes the bars land on GL compensation."
)


def person_month_cost(employee: RosterEmployee, month: date | None = None) -> Decimal:
    """Monthly compensation used to price a person. Commissions are not included.

    With a ``month``, a budgeted raise counts from its date on.
    """
    salary = employee.salary_annual or Decimal(0)
    bonus = employee.bonus_annual or Decimal(0)
    pct = employee.benefits_load_pct or Decimal(0)
    raised = month is not None and employee.merit_pct and employee.merit_date and employee.merit_date.replace(day=1) <= month
    uplift = Decimal(1) + employee.merit_pct if raised else Decimal(1)
    return (salary + bonus) * uplift * (Decimal(1) + pct) / Decimal(12)


def compensation_of(payroll: GlPayroll) -> Decimal:
    return payroll.wages + payroll.bonus + payroll.benefits + payroll.labor


def _q(amount: Decimal) -> Decimal:
    return amount.quantize(CENT)


def _money(amount: Decimal) -> float:
    return float(_q(amount))


def _fmt(amount: Decimal) -> str:
    signed = _q(amount)
    sign = "-" if signed < 0 else ""
    return f"{sign}${abs(signed):,.2f}"


def _month_label(period: date) -> str:
    return f"{_MONTHS[period.month - 1]} {period.year}"


def _dept(employee: RosterEmployee) -> str:
    return employee.department.strip() or "Unassigned"


def _people(roster: list[RosterEmployee], period: date) -> dict[str, RosterEmployee]:
    out: dict[str, RosterEmployee] = {}
    for employee in roster:
        if employee.employee_id and on_roster(employee, period):
            out[employee.employee_id] = employee
    return out


def _gl_by_department(payroll: GlPayrollSet, period: date) -> dict[str, Decimal] | None:
    if period not in payroll.periods():
        return None
    out: dict[str, Decimal] = defaultdict(lambda: Decimal(0))
    for (when, department), value in payroll.by_department.items():
        if when == period:
            out[department.strip() or "Unassigned"] += compensation_of(value)
    return dict(out)


def _bar(key: str, label: str, amount: Decimal, heads: int | None) -> dict[str, Any]:
    row: dict[str, Any] = {"key": key, "label": label, "amount": _money(amount)}
    if heads is not None:
        row["heads"] = heads
    return row


def _bars(
    hires: Decimal,
    hire_heads: int,
    departures: Decimal,
    departure_heads: int,
    rate: Decimal,
    rate_heads: int,
    offset: Decimal = Decimal(0),
    tenure: Decimal = Decimal(0),
    tenure_heads: int = 0,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if _q(hires) != 0:
        rows.append(_bar("hires", "Hires", hires, hire_heads))
    if _q(departures) != 0:
        rows.append(_bar("departures", "Departures", departures, departure_heads))
    if _q(tenure) != 0:
        rows.append(_bar("months", "Months on the roster", tenure, tenure_heads))
    if _q(offset) != 0:
        rows.append(_bar("offset", "Same seats", offset, None))
    if _q(rate) != 0:
        rows.append(_bar("rate", "Rate", rate, rate_heads))
    return rows


def _net_unmatched(actual_costs: list[Decimal], budget_costs: list[Decimal]) -> tuple[Decimal, Decimal, Decimal, int, int]:
    """Pair seats that do not share an ID. Only the surplus headcount is a hire or a departure.

    Returns hire dollars, departure dollars, the pay difference on the paired seats, and the two headcounts.
    """
    if len(actual_costs) <= len(budget_costs):
        short, long, short_is_actual = list(actual_costs), list(budget_costs), True
    else:
        short, long, short_is_actual = list(budget_costs), list(actual_costs), False
    used: set[int] = set()
    paired_short: list[Decimal] = []
    paired_long: list[Decimal] = []
    for cost in short:
        best_i: int | None = None
        best_gap: Decimal | None = None
        for index, other in enumerate(long):
            if index in used:
                continue
            gap = abs(other - cost)
            if best_gap is None or gap < best_gap:
                best_gap = gap
                best_i = index
        if best_i is None:
            break
        used.add(best_i)
        paired_short.append(cost)
        paired_long.append(long[best_i])
    leftover = [cost for index, cost in enumerate(long) if index not in used]
    if short_is_actual:
        paired_actual, paired_budget = paired_short, paired_long
        hire_costs, departure_costs = [], leftover
    else:
        paired_actual, paired_budget = paired_long, paired_short
        hire_costs, departure_costs = leftover, []
    hires = sum(hire_costs, Decimal(0))
    departures = -sum(departure_costs, Decimal(0))
    offset = sum(paired_actual, Decimal(0)) - sum(paired_budget, Decimal(0))
    return hires, departures, offset, len(hire_costs), len(departure_costs)


def _finish(
    *,
    bridge_id: str,
    title: str,
    from_label: str,
    to_label: str,
    beginning: Decimal,
    ending: Decimal,
    volume: list[dict[str, Any]],
    sentence: str,
    departments: list[dict[str, Any]],
) -> dict[str, Any]:
    begin = _q(beginning)
    end = _q(ending)
    priced = sum((_q(Decimal(str(bar["amount"]))) for bar in volume), Decimal(0))
    reconciling = end - begin - priced
    bars = list(volume)
    if reconciling != 0:
        bars.append(_bar("reconciling", "GL reconciling", reconciling, None))
    return {
        "id": bridge_id,
        "available": True,
        "title": title,
        "from_label": from_label,
        "to_label": to_label,
        "beginning": _money(begin),
        "ending": _money(end),
        "change": _money(end - begin),
        "bars": bars,
        "ties": begin + sum((_q(Decimal(str(bar["amount"]))) for bar in bars), Decimal(0)) == end,
        "commentary": sentence,
        "price_basis": PRICE_BASIS,
        "compensation_includes": COMPENSATION_INCLUDES,
        "departments": departments,
    }


def _unavailable(bridge_id: str, title: str, reason: str) -> dict[str, Any]:
    return {"id": bridge_id, "available": False, "title": title, "reason": reason}


def _sentence_change(change: Decimal, lead: str, bars: list[dict[str, Any]]) -> str:
    if _q(change) == 0 and not bars:
        return lead
    parts: list[str] = []
    for bar in bars:
        heads = bar.get("heads")
        who = ""
        if heads:
            who = f" ({heads} person)" if heads == 1 else f" ({heads} people)"
        parts.append(f"{bar['label']} {_fmt(Decimal(str(bar['amount'])))}{who}")
    if not parts:
        return lead
    return f"{lead} {'; '.join(parts)}."


def _department_rows(
    beginning: dict[str, Decimal],
    ending: dict[str, Decimal],
    hires: dict[str, Decimal],
    hire_heads: dict[str, int],
    departures: dict[str, Decimal],
    departure_heads: dict[str, int],
    rate: dict[str, Decimal],
    rate_heads: dict[str, int],
    offset: dict[str, Decimal],
    tenure: dict[str, Decimal] | None = None,
    tenure_heads: dict[str, int] | None = None,
) -> list[dict[str, Any]]:
    tenure = tenure or {}
    tenure_heads = tenure_heads or {}
    names = sorted(
        set(beginning) | set(ending) | set(hires) | set(departures) | set(rate) | set(offset) | set(tenure)
    )
    rows: list[dict[str, Any]] = []
    for name in names:
        begin = beginning.get(name, Decimal(0))
        end = ending.get(name, Decimal(0))
        bars = _bars(
            hires.get(name, Decimal(0)),
            hire_heads.get(name, 0),
            departures.get(name, Decimal(0)),
            departure_heads.get(name, 0),
            rate.get(name, Decimal(0)),
            rate_heads.get(name, 0),
            offset.get(name, Decimal(0)),
            tenure.get(name, Decimal(0)),
            tenure_heads.get(name, 0),
        )
        finished = _finish(
            bridge_id=name,
            title=name,
            from_label="",
            to_label="",
            beginning=begin,
            ending=end,
            volume=bars,
            sentence="",
            departments=[],
        )
        if finished["beginning"] == 0 and finished["ending"] == 0 and not finished["bars"]:
            continue
        rows.append(
            {
                "department": name,
                "beginning": finished["beginning"],
                "ending": finished["ending"],
                "change": finished["change"],
                "bars": finished["bars"],
                "ties": finished["ties"],
            }
        )
    return rows


def _volume_bridge(
    close: date,
    prior: date,
    roster: list[RosterEmployee],
    payroll: GlPayrollSet,
    bridge_id: str,
) -> dict[str, Any]:
    """Roster-priced hires and departures between two months. Mix and raises stay in GL reconciling."""
    title = f"Compensation bridge — {_month_label(prior)} to {_month_label(close)}"
    opening = _gl_by_department(payroll, prior)
    closing = _gl_by_department(payroll, close)
    if opening is None or closing is None:
        missing = _month_label(prior) if opening is None else _month_label(close)
        return _unavailable(bridge_id, title, f"No GL compensation for {missing}.")
    before = _people(roster, prior)
    after = _people(roster, close)
    hires: dict[str, Decimal] = defaultdict(lambda: Decimal(0))
    hire_heads: dict[str, int] = defaultdict(int)
    departures: dict[str, Decimal] = defaultdict(lambda: Decimal(0))
    departure_heads: dict[str, int] = defaultdict(int)
    for emp_id, employee in after.items():
        if emp_id not in before:
            hires[_dept(employee)] += person_month_cost(employee)
            hire_heads[_dept(employee)] += 1
    for emp_id, employee in before.items():
        if emp_id not in after:
            departures[_dept(employee)] -= person_month_cost(employee)
            departure_heads[_dept(employee)] += 1
    moved = [after[i] for i in after if i not in before] + [before[i] for i in before if i not in after]
    unpriced = sum(1 for employee in moved if employee.salary_annual is None)
    if unpriced:
        who = "person who joined or left has" if unpriced == 1 else "people who joined or left have"
        return _unavailable(bridge_id, title, f"{unpriced} {who} no salary on the payroll register.")
    empty: dict[str, Decimal] = {}
    empty_heads: dict[str, int] = {}
    departments = _department_rows(opening, closing, hires, hire_heads, departures, departure_heads, empty, empty_heads, empty)
    company_bars = _bars(
        sum(hires.values(), Decimal(0)),
        sum(hire_heads.values()),
        sum(departures.values(), Decimal(0)),
        sum(departure_heads.values()),
        Decimal(0),
        0,
    )
    begin = sum(opening.values(), Decimal(0))
    end = sum(closing.values(), Decimal(0))
    change = _q(end) - _q(begin)
    if change > 0:
        lead = f"Compensation rose {_fmt(change)} from {_month_label(prior)} to {_month_label(close)}."
    elif change < 0:
        lead = f"Compensation fell {_fmt(abs(change))} from {_month_label(prior)} to {_month_label(close)}."
    else:
        lead = f"Compensation was unchanged from {_month_label(prior)} to {_month_label(close)}."
    preview = _finish(
        bridge_id=bridge_id,
        title=title,
        from_label=_month_label(prior),
        to_label=_month_label(close),
        beginning=begin,
        ending=end,
        volume=company_bars,
        sentence="",
        departments=departments,
    )
    preview["commentary"] = _sentence_change(change, lead, preview["bars"])
    return preview


def _mom_bridge(close: date, roster: list[RosterEmployee], payroll: GlPayrollSet) -> dict[str, Any]:
    prior = period_to_date(prior_period(to_period(close.isoformat()[:7])))
    return _volume_bridge(close, prior, roster, payroll, "mom")


def _span_label(start: date, end: date) -> str:
    start_name = calendar.month_name[start.month]
    end_name = calendar.month_name[end.month]
    if start.year == end.year and start.month == end.month:
        return f"{end_name} {end.year}"
    if start.year == end.year:
        return f"{start_name} through {end_name} {end.year}"
    return f"{start_name} {start.year} through {end_name} {end.year}"


def _window(year: int, through_month: int) -> list[date]:
    return [date(year, month, 1) for month in range(1, through_month + 1)]


def _sum_gl(payroll: GlPayrollSet, months: list[date]) -> dict[str, Decimal] | None:
    """Compensation by department across ``months``. ``None`` when any month has no GL."""
    totals: dict[str, Decimal] = defaultdict(lambda: Decimal(0))
    for month in months:
        one = _gl_by_department(payroll, month)
        if one is None:
            return None
        for department, amount in one.items():
            totals[department] += amount
    return dict(totals)


def _period_lead(change: Decimal, begin: Decimal, end: Decimal, prior_label: str, current_label: str) -> str:
    if change > 0:
        return (
            f"Compensation for {current_label} was {_fmt(end)}, "
            f"{_fmt(change)} above {prior_label} ({_fmt(begin)})."
        )
    if change < 0:
        return (
            f"Compensation for {current_label} was {_fmt(end)}, "
            f"{_fmt(abs(change))} below {prior_label} ({_fmt(begin)})."
        )
    return f"Compensation for {current_label} matched {prior_label} at {_fmt(end)}."


def _ytd_bridge(close: date, roster: list[RosterEmployee], payroll: GlPayrollSet) -> dict[str, Any] | None:
    """January through the close, against the same months last year.

    A person is priced for each month they were on the roster in that window.
    Someone in both windows for a different number of months is that month difference.
    Mix and raises stay in GL reconciling. Omitted when any month in either window
    has no compensation, or when someone who joined or left has no salary.
    """
    current_months = _window(close.year, close.month)
    prior_months = _window(close.year - 1, close.month)
    current_label = _span_label(current_months[0], current_months[-1])
    prior_label = _span_label(prior_months[0], prior_months[-1])
    title = f"Compensation bridge — {prior_label} to {current_label}"
    opening = _sum_gl(payroll, prior_months)
    closing = _sum_gl(payroll, current_months)
    if opening is None or closing is None:
        return None
    by_id: dict[str, RosterEmployee] = {}
    for employee in roster:
        if employee.employee_id:
            by_id[employee.employee_id] = employee
    hires: dict[str, Decimal] = defaultdict(lambda: Decimal(0))
    hire_heads: dict[str, int] = defaultdict(int)
    departures: dict[str, Decimal] = defaultdict(lambda: Decimal(0))
    departure_heads: dict[str, int] = defaultdict(int)
    tenure: dict[str, Decimal] = defaultdict(lambda: Decimal(0))
    tenure_heads: dict[str, int] = defaultdict(int)
    for employee in by_id.values():
        now = sum(1 for month in current_months if on_roster(employee, month))
        then = sum(1 for month in prior_months if on_roster(employee, month))
        if now == 0 and then == 0:
            continue
        if now != then and employee.salary_annual is None:
            return None
        cost = person_month_cost(employee)
        department = _dept(employee)
        if then == 0:
            hires[department] += cost * now
            hire_heads[department] += 1
        elif now == 0:
            departures[department] -= cost * then
            departure_heads[department] += 1
        elif now != then:
            tenure[department] += cost * (now - then)
            tenure_heads[department] += 1
    departments = _department_rows(
        opening,
        closing,
        hires,
        hire_heads,
        departures,
        departure_heads,
        {},
        {},
        {},
        tenure,
        tenure_heads,
    )
    company_bars = _bars(
        sum(hires.values(), Decimal(0)),
        sum(hire_heads.values()),
        sum(departures.values(), Decimal(0)),
        sum(departure_heads.values()),
        Decimal(0),
        0,
        Decimal(0),
        sum(tenure.values(), Decimal(0)),
        sum(tenure_heads.values()),
    )
    begin = sum(opening.values(), Decimal(0))
    end = sum(closing.values(), Decimal(0))
    change = _q(end) - _q(begin)
    preview = _finish(
        bridge_id="ytd",
        title=title,
        from_label=prior_label,
        to_label=current_label,
        beginning=begin,
        ending=end,
        volume=company_bars,
        sentence="",
        departments=departments,
    )
    preview["commentary"] = _sentence_change(
        change, _period_lead(change, _q(begin), _q(end), prior_label, current_label), preview["bars"]
    )
    return preview


def _budget_bridge(
    close: date,
    roster: list[RosterEmployee],
    budget_roster: list[RosterEmployee],
    actual_payroll: GlPayrollSet,
    budget_payroll: GlPayrollSet,
) -> dict[str, Any] | None:
    title = f"Compensation bridge — {_month_label(close)} vs budget"
    actual_gl = _gl_by_department(actual_payroll, close)
    budget_gl = _gl_by_department(budget_payroll, close)
    if actual_gl is None or budget_gl is None:
        return None
    actual = _people(roster, close)
    budget = _people(budget_roster, close)
    if any(employee.salary_annual is None for employee in actual.values()):
        return None
    hires: dict[str, Decimal] = defaultdict(lambda: Decimal(0))
    hire_heads: dict[str, int] = defaultdict(int)
    departures: dict[str, Decimal] = defaultdict(lambda: Decimal(0))
    departure_heads: dict[str, int] = defaultdict(int)
    rate: dict[str, Decimal] = defaultdict(lambda: Decimal(0))
    rate_heads: dict[str, int] = defaultdict(int)
    offset: dict[str, Decimal] = defaultdict(lambda: Decimal(0))
    actual_only: dict[str, list[Decimal]] = defaultdict(list)
    budget_only: dict[str, list[Decimal]] = defaultdict(list)
    for emp_id, employee in actual.items():
        planned = budget.get(emp_id)
        if planned is None:
            actual_only[_dept(employee)].append(person_month_cost(employee))
        elif _dept(planned) != _dept(employee):
            departures[_dept(planned)] -= person_month_cost(planned, close)
            departure_heads[_dept(planned)] += 1
            hires[_dept(employee)] += person_month_cost(employee)
            hire_heads[_dept(employee)] += 1
        else:
            # The same benefits load on both sides: a load difference is not a pay rate and stays in GL reconciling.
            same_load = replace(planned, benefits_load_pct=employee.benefits_load_pct)
            delta = person_month_cost(employee) - person_month_cost(same_load, close)
            if _q(delta) != 0:
                rate[_dept(employee)] += delta
                rate_heads[_dept(employee)] += 1
    for emp_id, employee in budget.items():
        if emp_id not in actual:
            budget_only[_dept(employee)].append(person_month_cost(employee, close))
    for name in set(actual_only) | set(budget_only):
        hire_amt, dep_amt, off_amt, added, removed = _net_unmatched(
            actual_only.get(name, []), budget_only.get(name, [])
        )
        if added:
            hires[name] += hire_amt
            hire_heads[name] += added
        if removed:
            departures[name] += dep_amt
            departure_heads[name] += removed
        if _q(off_amt) != 0:
            offset[name] += off_amt
    departments = _department_rows(
        budget_gl, actual_gl, hires, hire_heads, departures, departure_heads, rate, rate_heads, offset
    )
    company_bars = _bars(
        sum(hires.values(), Decimal(0)),
        sum(hire_heads.values()),
        sum(departures.values(), Decimal(0)),
        sum(departure_heads.values()),
        sum(rate.values(), Decimal(0)),
        sum(rate_heads.values()),
        sum(offset.values(), Decimal(0)),
    )
    begin = sum(budget_gl.values(), Decimal(0))
    end = sum(actual_gl.values(), Decimal(0))
    change = _q(end) - _q(begin)
    if change > 0:
        lead = f"{_month_label(close)} compensation was {_fmt(change)} above budget."
    elif change < 0:
        lead = f"{_month_label(close)} compensation was {_fmt(abs(change))} below budget."
    else:
        lead = f"{_month_label(close)} compensation matched budget."
    finished = _finish(
        bridge_id="budget",
        title=title,
        from_label=f"{_month_label(close)} budget",
        to_label=_month_label(close),
        beginning=begin,
        ending=end,
        volume=company_bars,
        sentence="",
        departments=departments,
    )
    finished["commentary"] = _sentence_change(change, lead, finished["bars"])
    return finished


def build_labor_bridges(
    *,
    close: date,
    roster: list[RosterEmployee],
    budget_roster: list[RosterEmployee],
    actual_payroll: GlPayrollSet,
    budget_payroll: GlPayrollSet | None,
) -> list[dict[str, Any]]:
    """Saved compensation bridges for the close month.

    Versus budget is omitted when that GL is absent. Year to date is January through
    the close against the same months last year, and is omitted when any of those
    months has no compensation.
    """
    bridges = [_mom_bridge(close, roster, actual_payroll)]
    if budget_payroll is not None:
        versus_budget = _budget_bridge(close, roster, budget_roster, actual_payroll, budget_payroll)
        if versus_budget is not None:
            bridges.append(versus_budget)
    year_to_date = _ytd_bridge(close, roster, actual_payroll)
    if year_to_date is not None:
        bridges.append(year_to_date)
    return bridges
