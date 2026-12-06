"""Income statement built from GL detail (gl_actuals) — the only P&L source.

Sign rule: GL amounts are debit-positive, credit-negative (standard accounting
export). Revenue is shown as the negated credit balance; expenses as posted.

Line mapping (in order):
  1. statement_category (or statement when the category is blank) names the line.
  2. Operating expense lines go to S&M / R&D / G&A by the category itself when it
     names the function, else by account_group, else by department.
  3. Anything that cannot be mapped is reported as ``unmapped`` and counted in
     total opex — never silently assigned.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from typing import Any, Iterable

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.services.dashboard.query_utils import table_exists
from app.services.reporting.gl_one_book import ONE_BOOK_SQL

LINE_BY_CATEGORY: dict[str, str] = {
    "revenue": "revenue",
    "cogs": "cogs",
    "cost of revenue": "cogs",
    "cost of goods sold": "cogs",
    "cost of sales": "cogs",
    "d&a": "da",
    "depreciation and amortization": "da",
    "interest": "interest",
    "interest expense": "interest",
    "tax": "tax",
    "taxes": "tax",
    "income tax": "tax",
    "tax expense": "tax",
    "provision for income tax": "tax",
    "other": "other",
    "other income": "other",
    "other expense": "other",
    "operating expense": "opex",
    "opex": "opex",
    "sales and marketing": "sm",
    "research and development": "rd",
    "general and administrative": "ga",
}

OPEX_LINE_BY_ACCOUNT_GROUP: dict[str, str] = {
    "s&m": "sm",
    "r&d": "rd",
    "g&a": "ga",
    "d&a": "da",
    "interest": "interest",
}

# Default department → P&L line. Customer Success is part of Sales. Support stays in
# opex (G&A) on the income statement; the Management P&L allocates it to cost of revenue.
OPEX_LINE_BY_DEPARTMENT: dict[str, str] = {
    "sales": "sm",
    "marketing": "sm",
    "sales and marketing": "sm",
    "customer success": "sm",
    "engineering": "rd",
    "product": "rd",
    "research and development": "rd",
    "finance": "ga",
    "g&a": "ga",
    "general and administrative": "ga",
    "all": "ga",
    "support": "ga",
}

SERVICES_REVENUE_TOKENS = ("service", "professional", "implementation", "onboarding", "support", "technical account")
IMPLEMENTATION_REVENUE_TOKENS = ("implementation", "onboarding", "professional")
SERVICES_REVENUE_LABEL = "Implementation & Onboarding"
RECURRING_SERVICES_LABEL = "Recurring Services"


def is_services_revenue(label: str) -> bool:
    """Any services revenue (recurring support/TAM or non-recurring implementation) by account text."""
    text = label.lower()
    return any(t in text for t in SERVICES_REVENUE_TOKENS)


def is_implementation_revenue(label: str) -> bool:
    """Non-recurring services: implementation, onboarding, professional services."""
    text = label.lower()
    return any(t in text for t in IMPLEMENTATION_REVENUE_TOKENS)


def services_revenue_label(label: str) -> str | None:
    """Revenue line for a services account; ``None`` when the account is not services."""
    if not is_services_revenue(label):
        return None
    return SERVICES_REVENUE_LABEL if is_implementation_revenue(label) else RECURRING_SERVICES_LABEL

GL_VERSION_BY_SCENARIO = {"actual": "Actual", "budget": "Budget", "forecast": "Forecast"}


def _norm(value: Any) -> str:
    return str(value or "").strip().lower()


def _is_income_tax_label(row: dict[str, Any]) -> bool:
    """True for income-tax GL rows (not payroll tax / sales tax in opex)."""
    group = _norm(row.get("account_group"))
    expense = _norm(row.get("expense_type"))
    name = _norm(row.get("account_name"))
    if group in {"tax", "taxes"}:
        return True
    if expense in {"tax", "taxes", "tax expense", "income tax", "provision for income tax"}:
        return True
    if name in {"tax expense", "income tax", "income tax expense", "provision for income tax"}:
        return True
    # Avoid payroll tax (6110) and similar opex tax names.
    if "payroll" in name or "payroll" in expense:
        return False
    if "income tax" in name or name.endswith(" tax expense"):
        return True
    return False


def classify_gl_line(row: dict[str, Any]) -> str | None:
    """Return the P&L line for one GL row, ``None`` for balance sheet rows."""
    statement = _norm(row.get("statement"))
    if "balance" in statement:
        return None
    mapped = _norm(row.get("mapped_line"))
    if mapped == "exclude":
        return None
    if mapped in ("revenue", "cogs", "sm", "rd", "ga", "tax", "da", "interest"):
        return mapped
    category = _norm(row.get("statement_category")) or _norm(row.get("category")) or statement
    line = LINE_BY_CATEGORY.get(category)
    group = _norm(row.get("account_group"))
    if line == "other" and OPEX_LINE_BY_ACCOUNT_GROUP.get(group) == "interest":
        return "interest"
    # Income tax must not fall through opex→Finance→G&A when category is blank.
    if line in (None, "opex", "unmapped") and _is_income_tax_label(row):
        return "tax"
    if line != "opex":
        return line or "unmapped"
    if group in OPEX_LINE_BY_ACCOUNT_GROUP:
        return OPEX_LINE_BY_ACCOUNT_GROUP[group]
    return OPEX_LINE_BY_DEPARTMENT.get(_norm(row.get("department")), "unmapped")


def build_income_statement_rows(rows: Iterable[dict[str, Any]]) -> dict[str, dict[str, float]]:
    """Roll GL rows (period, amount, labels) into Board-shaped monthly IS rows."""
    sums: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for raw in rows:
        line = classify_gl_line(raw)
        if line is None:
            continue
        period = str(raw.get("period") or "")[:7]
        if not period:
            continue
        amount = float(raw.get("amount") or 0.0)
        bucket = sums[period]
        if line == "revenue":
            bucket["revenue"] += -amount
            label = f"{_norm(raw.get('account_name'))} {_norm(raw.get('account_group'))}"
            if is_implementation_revenue(label):
                bucket["impl_rev"] += -amount
            elif is_services_revenue(label):
                bucket["rec_svc_rev"] += -amount
            else:
                bucket["sub_rev"] += -amount
        else:
            bucket[line] += amount

    out: dict[str, dict[str, float]] = {}
    for period, b in sums.items():
        revenue = b.get("revenue", 0.0)
        cogs = b.get("cogs", 0.0)
        sm, rd, ga = b.get("sm", 0.0), b.get("rd", 0.0), b.get("ga", 0.0)
        unmapped = b.get("unmapped", 0.0)
        total_opex = sm + rd + ga + unmapped
        gross_profit = revenue - cogs
        ebitda = gross_profit - total_opex
        da, interest, other, tax = b.get("da", 0.0), b.get("interest", 0.0), b.get("other", 0.0), b.get("tax", 0.0)
        op_income = ebitda - da
        pretax = op_income - interest - other
        row = {
            "revenue": revenue,
            "sub_rev": b.get("sub_rev", 0.0),
            "rec_svc_rev": b.get("rec_svc_rev", 0.0),
            "impl_rev": b.get("impl_rev", 0.0),
            "svc_rev": b.get("rec_svc_rev", 0.0) + b.get("impl_rev", 0.0),
            "cogs": cogs,
            "gross_profit": gross_profit,
            "sm": sm,
            "rd": rd,
            "ga": ga,
            "total_opex": total_opex,
            "ebitda": ebitda,
            "da": da,
            "op_income": op_income,
            "interest": interest,
            "other": other,
            "pretax": pretax,
            "tax": tax,
            "net_income": pretax - tax,
        }
        if revenue:
            row["gm_pct"] = gross_profit / revenue
        if unmapped:
            row["unmapped"] = unmapped
        out[period] = row
    return out


OPEX_DETAIL_LINES = ("sm", "rd", "ga", "unmapped")


def opex_detail_key(line: str, department: Any, account_name: Any) -> str:
    return f"{line}|{str(department or '').strip() or 'Unassigned'}|{str(account_name or '').strip() or 'Unassigned'}"


def build_named_account_rows(rows: Iterable[dict[str, Any]], lines: tuple[str, ...]) -> dict[str, dict[str, float]]:
    """Account amounts for the given P&L lines: ``{period: {"line|dept|account": amount}}``."""
    out: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for raw in rows:
        line = classify_gl_line(raw)
        if line not in lines:
            continue
        period = str(raw.get("period") or "")[:7]
        if not period:
            continue
        key = opex_detail_key(line, raw.get("department"), raw.get("account_name"))
        out[period][key] += float(raw.get("amount") or 0.0)
    return {p: dict(v) for p, v in out.items()}


def build_cogs_detail_rows(rows: Iterable[dict[str, Any]]) -> dict[str, dict[str, float]]:
    """Cost of revenue by department and account. Same key shape as operating-expense detail."""
    return build_named_account_rows(rows, ("cogs",))


def build_account_number_rows(rows: Iterable[dict[str, Any]]) -> dict[str, dict[str, str]]:
    """Chart number for each account key. Several numbers on one name stay, separated by a comma."""
    found: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for raw in rows:
        line = classify_gl_line(raw)
        if line not in OPEX_DETAIL_LINES and line != "cogs":
            continue
        period = str(raw.get("period") or "")[:7]
        number = str(raw.get("account_number") or "").strip()
        if not period or not number:
            continue
        key = opex_detail_key(line, raw.get("department"), raw.get("account_name"))
        found[period][key].add(number)
    return {period: {key: ", ".join(sorted(nums)) for key, nums in keys.items()} for period, keys in found.items()}


def build_opex_detail_rows(rows: Iterable[dict[str, Any]]) -> dict[str, dict[str, float]]:
    """Operating expense by P&L line, department and account: ``{period: {"line|dept|account": amount}}``.

    Uses the same line mapping as the income statement, so each line's detail sums to
    that line's IS value (S&M / R&D / G&A / unmapped).
    """
    out: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for raw in rows:
        line = classify_gl_line(raw)
        if line not in OPEX_DETAIL_LINES:
            continue
        period = str(raw.get("period") or "")[:7]
        if not period:
            continue
        key = opex_detail_key(line, raw.get("department"), raw.get("account_name"))
        out[period][key] += float(raw.get("amount") or 0.0)
    return {p: dict(v) for p, v in out.items()}


EXPENSE_TYPE_LINES = OPEX_DETAIL_LINES + ("cogs",)


def build_expense_type_rows(rows: Iterable[dict[str, Any]]) -> dict[str, dict[str, float]]:
    """Operating expense and cost of revenue by P&L line, department and GL expense type:
    ``{period: {"line|dept|expense_type": amount}}``. Each line's types sum to that line's IS value."""
    out: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for raw in rows:
        line = classify_gl_line(raw)
        if line not in EXPENSE_TYPE_LINES:
            continue
        period = str(raw.get("period") or "")[:7]
        if not period:
            continue
        out[period][opex_detail_key(line, raw.get("department"), raw.get("expense_type"))] += float(raw.get("amount") or 0.0)
    return {p: dict(v) for p, v in out.items()}


MARKETING_PROGRAM_TYPES = ("marketing programs",)


def is_marketing_program(row: dict[str, Any]) -> bool:
    """Marketing program spend (paid media, events, content, partners): expense type or account group."""
    return _norm(row.get("expense_type")) in MARKETING_PROGRAM_TYPES or _norm(row.get("account_group")) in MARKETING_PROGRAM_TYPES


def build_marketing_program_rows(rows: Iterable[dict[str, Any]]) -> dict[str, dict[str, float]]:
    """Marketing program spend by account: ``{period: {"line|department|account": amount}}`` (subset of opex detail)."""
    out: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for raw in rows:
        line = classify_gl_line(raw)
        if line not in OPEX_DETAIL_LINES or not is_marketing_program(raw):
            continue
        period = str(raw.get("period") or "")[:7]
        if not period:
            continue
        out[period][opex_detail_key(line, raw.get("department"), raw.get("account_name"))] += float(raw.get("amount") or 0.0)
    return {p: dict(v) for p, v in out.items()}


def fetch_gl_pl_rows(db: Session, organization_id: uuid.UUID, version: str) -> list[dict[str, Any]]:
    from app.services.reporting.read_cache import cached_read

    def load() -> list[dict[str, Any]]:
        return _fetch_gl_pl_rows(db, organization_id, version)

    return cached_read(("gl_pl", str(organization_id), version.lower()), load)


def _fetch_gl_pl_rows(db: Session, organization_id: uuid.UUID, version: str) -> list[dict[str, Any]]:
    if not table_exists(db, "gl_actuals"):
        return []
    result = db.execute(
        text(
            f"""
            select to_char(period, 'YYYY-MM') as period, statement, statement_category, category,
                   account_group, expense_type, account_number, account_name, department,
                   source_system, sum(amount) as amount
            from gl_actuals
            where organization_id = :org and lower(version) = lower(:version)
              and {ONE_BOOK_SQL}
            group by 1, 2, 3, 4, 5, 6, 7, 8, 9, 10
            """
        ),
        {"org": str(organization_id), "version": version},
    )
    rows = [dict(r) for r in result.mappings()]
    from app.services.reporting.account_maps import load_account_maps, stamp_account_maps

    stamp_account_maps(rows, load_account_maps(db, organization_id))
    return rows


def _overlay_pack_tax_expense(
    db: Session,
    organization_id: uuid.UUID,
    by_period: dict[str, dict[str, float]],
) -> None:
    """When Actual GL tax is zeroed, fill from ``actual_income_statement.tax_expense``.

    Historical Demo Model loads left account 7200 at $0 while the income-statement
    pack carried the provision. Prefer the pack so the reporting engine shows tax.
    """
    if not by_period or not table_exists(db, "actual_income_statement"):
        return
    rows = db.execute(
        text(
            """
            select period, tax_expense::float as tax_expense
            from actual_income_statement
            where organization_id = :org
              and tax_expense is not null
            """
        ),
        {"org": str(organization_id)},
    ).mappings()
    pack = {str(r["period"])[:7]: float(r["tax_expense"]) for r in rows}
    for period, row in by_period.items():
        pack_tax = pack.get(period)
        if pack_tax is None or abs(pack_tax) < 0.005:
            continue
        current = float(row.get("tax") or 0.0)
        if abs(current) >= 0.005:
            continue
        row["tax"] = pack_tax
        pretax = row.get("pretax")
        if pretax is not None:
            row["net_income"] = float(pretax) - pack_tax


def gl_income_statement_by_period(
    db: Session,
    organization_id: uuid.UUID,
    scenario: str,
) -> dict[str, dict[str, float]]:
    """Monthly income statement for ``actual`` / ``budget`` / ``forecast`` from the GL."""
    version = GL_VERSION_BY_SCENARIO[scenario.lower()]
    by_period = build_income_statement_rows(fetch_gl_pl_rows(db, organization_id, version))
    if scenario.lower() == "actual":
        _overlay_pack_tax_expense(db, organization_id, by_period)
    return by_period


def gl_opex_detail_by_period(
    db: Session,
    organization_id: uuid.UUID,
    scenario: str,
) -> dict[str, dict[str, float]]:
    """Monthly opex detail by line, department and account for ``actual`` / ``budget`` / ``forecast``."""
    version = GL_VERSION_BY_SCENARIO[scenario.lower()]
    return build_opex_detail_rows(fetch_gl_pl_rows(db, organization_id, version))
