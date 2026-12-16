"""Actual headcount from the payroll register.

A closed month counts when the register has one row per person. A row whose id
starts with ``HC-`` is a department stub, not a person, and is not a headcount.
The department count is every person in the department. A statement section
counts only the people whose GL account maps to that section, the same way the
income statement maps the account. ``61xx`` is not an account, so those people
stay in the department count and off the statement.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.services.dashboard.query_utils import fetch_table_rows, table_exists
from app.services.reporting.gl_income_statement import classify_gl_line, fetch_gl_pl_rows
from app.services.workforce.payroll_policies import REGISTER_TABLES

STATEMENT_LINES = frozenset({"cogs", "sm", "rd", "ga"})


def is_person_row(row: dict[str, Any]) -> bool:
    """True for a paid person. False for a one-row-per-department stub."""
    employee_id = str(row.get("employee_id") or "").strip()
    name = str(row.get("employee_name") or "").strip()
    department = str(row.get("department") or "").strip()
    if not employee_id or not department:
        return False
    if employee_id.upper().startswith("HC-"):
        return False
    if name.lower().startswith("headcount plan"):
        return False
    return True


def _period(row: dict[str, Any]) -> str:
    text = str(row.get("period") or "")[:7]
    return text if len(text) == 7 else ""


def _people_in_month(rows: list[dict[str, Any]], period: str) -> set[str] | None:
    """Person ids in one month. ``None`` when that month is missing or a person is listed twice."""
    found: list[str] = []
    for row in rows:
        if not is_person_row(row) or _period(row) != period:
            continue
        found.append(str(row.get("employee_id") or "").strip())
    if not found or len(found) != len(set(found)):
        return None
    return set(found)


def register_movement(rows: list[dict[str, Any]], opening: str, closing: str) -> dict[str, Any] | None:
    """People on the register at ``closing`` who were not there at ``opening``, and the reverse.

    Both months must be loaded, and each person once. The hires minus the departures
    equal the change in headcount. A month that fails that is left off.
    """
    start = (opening or "").strip()[:7]
    end = (closing or "").strip()[:7]
    if len(start) != 7 or len(end) != 7 or start == end:
        return None
    before = _people_in_month(rows, start)
    after = _people_in_month(rows, end)
    if before is None or after is None:
        return None
    hires = len(after - before)
    departures = len(before - after)
    if hires - departures != len(after) - len(before):
        return None
    return {
        "from": start,
        "to": end,
        "opening": len(before),
        "ending": len(after),
        "hires": hires,
        "departures": departures,
    }


def register_window(rows: list[dict[str, Any]], periods: list[str]) -> dict[str, Any] | None:
    """Month-end headcount for each period. Omitted when any month is missing or duplicated."""
    keys = [(period or "").strip()[:7] for period in periods]
    if not keys or any(len(key) != 7 for key in keys):
        return None
    counts: list[int] = []
    for key in keys:
        people = _people_in_month(rows, key)
        if people is None:
            return None
        counts.append(len(people))
    return {"from": keys[0], "to": keys[-1], "counts": counts, "total": sum(counts)}


def person_counts_by_month(rows: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    """``{YYYY-MM: {department: people}}`` for person rows only."""
    counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for row in rows:
        if not is_person_row(row):
            continue
        period = _period(row)
        if not period:
            continue
        counts[period][str(row.get("department") or "").strip()] += 1
    return {period: dict(departments) for period, departments in counts.items()}


def _amount(row: dict[str, Any], key: str) -> Decimal | None:
    raw = row.get(key)
    if raw is None or str(raw).strip() == "":
        return None
    try:
        return Decimal(str(raw).replace(",", "").strip())
    except InvalidOperation:
        return None


def _sum_amounts(group: list[dict[str, Any]], *keys: str) -> Decimal | None:
    total: Decimal | None = None
    for row in group:
        for key in keys:
            amount = _amount(row, key)
            if amount is None:
                continue
            total = amount if total is None else total + amount
    return total


def actual_department_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One department row per month from the payroll register.

    Headcount is the people. Wage columns are summed for a tie to the GL when a
    month has them. A report does not read those columns. Use
    ``report_department_rows`` and pass the GL payroll.
    """
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        if not is_person_row(row):
            continue
        period = _period(row)
        department = str(row.get("department") or "").strip()
        if not period or not department:
            continue
        grouped[(period, department)].append(row)
    months = sorted({period for period, _department in grouped})
    previous_month = {months[index]: months[index - 1] for index in range(1, len(months))}
    identifiers = {
        key: {str(row.get("employee_id") or "").strip() for row in group}
        for key, group in grouped.items()
    }
    out: list[dict[str, Any]] = []
    for (period, department), group in sorted(grouped.items()):
        now = identifiers[(period, department)]
        item: dict[str, Any] = {
            "period": period,
            "department": department,
            "headcount": Decimal(len(now)),
            "source_table": "actual_payroll_register",
        }
        prior = previous_month.get(period)
        if prior is not None:
            before = identifiers.get((prior, department), set())
            item["heads_open"] = Decimal(len(before))
            item["hires"] = Decimal(len(now - before))
            item["departures"] = Decimal(len(before - now))
        salaries = _sum_amounts(group, "regular_wages", "severance")
        taxes = _sum_amounts(group, "employer_payroll_tax", "health_benefits", "retirement_match")
        bonus = _sum_amounts(group, "bonus")
        if salaries is not None:
            item["salaries"] = salaries
        if taxes is not None:
            item["taxes_benefits"] = taxes
        if bonus is not None:
            item["variable_pay"] = bonus
        out.append(item)
    return out


_REGISTER_PAY_KEYS = ("salaries", "taxes_benefits", "variable_pay", "stock_comp")


def report_department_rows(
    rows: list[dict[str, Any]],
    payroll_by_department: dict[tuple[str, str], Any],
) -> list[dict[str, Any]]:
    """People from the register. Pay from the GL for that month and department.

    ``payroll_by_department`` is keyed by ``YYYY-MM`` and department. Each value
    has ``wages``, ``labor``, ``benefits``, and ``bonus``, the same split the
    board already uses. Register wage columns are left off the row.
    """
    out: list[dict[str, Any]] = []
    for item in actual_department_rows(rows):
        row = {key: value for key, value in item.items() if key not in _REGISTER_PAY_KEYS}
        payroll = payroll_by_department.get((item["period"], item["department"]))
        if payroll is not None:
            row["salaries"] = payroll.wages + payroll.labor
            row["taxes_benefits"] = payroll.benefits
            row["variable_pay"] = payroll.bonus
        out.append(row)
    return out


def periods_on_register(rows: list[dict[str, Any]]) -> set[str]:
    return {period for row in rows if (period := _period(row))}


def fetch_register_rows(db: Session, organization_id: uuid.UUID) -> list[dict[str, Any]] | None:
    """Register rows, or ``None`` when the table is not loaded."""
    table = REGISTER_TABLES["Actual"]
    try:
        if not table_exists(db, table):
            return None
        rows = fetch_table_rows(db, table, organization_id)
    except SQLAlchemyError:
        db.rollback()
        return None
    return rows if isinstance(rows, list) else None


def account_attributes(db: Session, organization_id: uuid.UUID) -> dict[str, dict[str, Any]]:
    """One GL attribute set per account, so a person follows that account's statement line."""
    try:
        rows = fetch_gl_pl_rows(db, organization_id, "Actual")
    except SQLAlchemyError:
        db.rollback()
        return {}
    found: dict[str, dict[str, Any]] = {}
    for row in rows:
        account = str(row.get("account_number") or "").strip()
        if account and account not in found:
            found[account] = row
    return found


def statement_line(account: str, department: str, attributes: dict[str, dict[str, Any]]) -> str | None:
    """P&L section for one person. Unknown accounts, including ``61xx``, are not a section."""
    meta = attributes.get(str(account or "").strip())
    if not meta:
        return None
    line = classify_gl_line(
        {
            "statement": meta.get("statement"),
            "statement_category": meta.get("statement_category"),
            "category": meta.get("category"),
            "account_group": meta.get("account_group"),
            "mapped_line": meta.get("mapped_line"),
            "department": department,
        }
    )
    if line not in STATEMENT_LINES:
        return None
    return line


def section_counts_from_rows(
    rows: list[dict[str, Any]],
    period: str,
    section_id: str,
    attributes: dict[str, dict[str, Any]],
) -> dict[str, int]:
    """People in ``period`` whose account maps to ``section_id``, by department."""
    target = section_id.strip().lower()
    key = period[:7]
    counts: dict[str, int] = defaultdict(int)
    for row in rows:
        if not is_person_row(row) or _period(row) != key:
            continue
        department = str(row.get("department") or "").strip()
        line = statement_line(str(row.get("gl_account") or ""), department, attributes)
        if line == target:
            counts[department] += 1
    return dict(counts)


def section_headcount(
    db: Session,
    organization_id: uuid.UUID,
    period: str,
    section_id: str,
) -> dict[str, int] | None:
    """Section counts for one month, including months after the close.

    Closed months count the payroll register. A later month starts from the last
    register and adds open requisitions by planned start. ``None`` only when the
    register table is missing. An empty dict means that month has no people on
    this section. The headcount plan and the forecast roster are not a fallback.
    """
    return section_counts_for_month(db, organization_id, period, section_id)


def next_month(period: str) -> str:
    year, month = int(period[:4]), int(period[5:7])
    if month == 12:
        return f"{year + 1:04d}-01"
    return f"{year:04d}-{month + 1:02d}"


def person_close(rows: list[dict[str, Any]]) -> str | None:
    months = list(person_counts_by_month(rows))
    return max(months) if months else None


def req_is_open(row: dict[str, Any]) -> bool:
    status = str(row.get("status") or row.get("approved_status") or "").strip().lower()
    if status not in {"open", "approved"}:
        return False
    if "approved_flag" in row:
        flag = str(row.get("approved_flag") or "").strip().lower()
        if flag and flag not in {"yes", "y", "true", "1"}:
            return False
    return True


def req_start_month(row: dict[str, Any]) -> str:
    return str(row.get("planned_start_date") or row.get("target_hire_date") or "")[:7]


def req_in_snapshot(row: dict[str, Any], close: str) -> bool:
    """A row dated as a close snapshot counts only for that close."""
    as_of = str(row.get("as_of") or "")[:7]
    if len(as_of) == 7:
        return as_of == close
    period = str(row.get("period") or "")[:7]
    start = req_start_month(row)
    if len(period) == 7 and len(start) == 7 and period != start:
        return period == close
    return True


def hires_in_month(
    reqs: list[dict[str, Any]],
    month: str,
    close: str,
    *,
    include: Any = None,
) -> dict[str, int]:
    """Open roles that add a person in ``month``.

    A role dated in the close month, or earlier, that is still open is hired in
    the first month after the close. It is not counted again after that.
    """
    if month <= close:
        return {}
    first = next_month(close)
    adds: dict[str, int] = defaultdict(int)
    for row in reqs:
        if not req_is_open(row) or not req_in_snapshot(row, close):
            continue
        if include is not None and not include(row):
            continue
        start = req_start_month(row)
        department = str(row.get("department") or "").strip()
        if len(start) != 7 or not department:
            continue
        if start == month or (month == first and start <= close):
            adds[department] += 1
    return dict(adds)


def counts_after_close(
    base: dict[str, int],
    reqs: list[dict[str, Any]],
    close: str,
    month: str,
    *,
    include: Any = None,
) -> dict[str, int]:
    """Headcount in ``month`` from the close register plus open requisitions."""
    if month <= close:
        return dict(base)
    running = dict(base)
    cursor = next_month(close)
    while cursor <= month:
        for department, count in hires_in_month(reqs, cursor, close, include=include).items():
            running[department] = running.get(department, 0) + count
        if cursor == month:
            break
        cursor = next_month(cursor)
    return running


def fetch_open_reqs(db: Session, organization_id: uuid.UUID) -> list[dict[str, Any]]:
    try:
        if not table_exists(db, "actual_open_requisitions"):
            return []
        rows = fetch_table_rows(db, "actual_open_requisitions", organization_id)
    except SQLAlchemyError:
        db.rollback()
        return []
    return rows if isinstance(rows, list) else []


def section_counts_for_month(
    db: Session,
    organization_id: uuid.UUID,
    period: str,
    section_id: str,
) -> dict[str, int] | None:
    rows = fetch_register_rows(db, organization_id)
    if rows is None:
        return None
    close = person_close(rows)
    if not close:
        return {}
    month = period[:7]
    attributes = account_attributes(db, organization_id)
    if month <= close:
        return section_counts_from_rows(rows, month, section_id, attributes)
    base = section_counts_from_rows(rows, close, section_id, attributes)

    def on_section(row: dict[str, Any]) -> bool:
        return statement_line(str(row.get("gl_account") or ""), str(row.get("department") or ""), attributes) == section_id.strip().lower()

    return counts_after_close(base, fetch_open_reqs(db, organization_id), close, month, include=on_section)
