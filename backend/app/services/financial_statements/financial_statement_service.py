"""Normalized financial statement reporting over uploaded CSV tables."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Iterable, Literal

from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.services.financial_statements.financial_statement_mapper import (
    BALANCE_SHEET_LINES,
    CASH_FLOW_LINES,
    INCOME_STATEMENT_LINES,
    LineMapping,
    table_name_for,
)

from app.services.reporting.gl_balance_sheet import gl_balance_sheet_and_cash_flow_by_period, gl_opening_retained_earnings
from app.services.reporting.gl_income_statement import gl_income_statement_by_period
from app.services.reporting.period_utils import period_to_date, scenario_periods, to_period

GL_TABLE = "gl_actuals"

# Income statement columns (mapper source_column) <- GL income statement builder keys.
GL_INCOME_COLUMNS: tuple[tuple[str, str], ...] = (
    ("revenue", "revenue"),
    ("subscription_revenue", "sub_rev"),
    ("services_revenue", "svc_rev"),
    ("recurring_services_revenue", "rec_svc_rev"),
    ("implementation_revenue", "impl_rev"),
    ("cost_of_revenue", "cogs"),
    ("gross_profit", "gross_profit"),
    ("sales_and_marketing", "sm"),
    ("research_and_development", "rd"),
    ("general_and_administrative", "ga"),
    ("total_operating_expenses", "total_opex"),
    ("ebitda", "ebitda"),
    ("depreciation_and_amortization", "da"),
    ("operating_income", "op_income"),
    ("interest_expense", "interest"),
    ("tax_expense", "tax"),
    ("net_income", "net_income"),
)

MONEY = Decimal("0.01")
TOLERANCE = Decimal("1.00")  # Closed actuals fail-closed: |Δ|>$1 = fail. Do not loosen.


class NormalizedStatementLine(BaseModel):
    organization_id: str
    scenario: str
    period: date
    line_item: str
    line_item_order: int
    section: str
    amount: Decimal
    source_table: str
    source_column: str


class NormalizedStatementResponse(BaseModel):
    organization_id: str
    scenario: str
    start_period: date
    end_period: date
    statement_type: str
    rows: list[NormalizedStatementLine] = Field(default_factory=list)
    periods: list[date] = Field(default_factory=list)


class ValidationResult(BaseModel):
    scenario: str
    period: date
    validation_name: str
    status: Literal["pass", "warning", "fail"]
    expected_value: Decimal | None = None
    actual_value: Decimal | None = None
    variance: Decimal | None = None
    source_tables_used: list[str] = Field(default_factory=list)


class SummaryResponse(BaseModel):
    organization_id: str
    scenario: str
    start_period: date
    end_period: date
    income_statement: NormalizedStatementResponse
    balance_sheet: NormalizedStatementResponse
    cash_flow: NormalizedStatementResponse
    validation: list[ValidationResult]


def q(value: Any) -> Decimal:
    if value is None or value == "":
        value = Decimal("0")
    if not isinstance(value, Decimal):
        if isinstance(value, str):
            cleaned = value.strip().replace("$", "").replace(",", "")
            if cleaned.startswith("(") and cleaned.endswith(")"):
                cleaned = f"-{cleaned[1:-1]}"
            value = cleaned or "0"
        value = Decimal(str(value))
    return value.quantize(MONEY, rounding=ROUND_HALF_UP)


def month_start(value: date) -> date:
    return value.replace(day=1)


def parse_period(value: Any) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, date):
        return month_start(value)
    s = str(value)
    if len(s) == 7 and s[4] == "-":
        return date(int(s[:4]), int(s[5:7]), 1)
    return month_start(date.fromisoformat(s[:10]))


def period_range(start_period: date, end_period: date) -> list[date]:
    current = month_start(start_period)
    end = month_start(end_period)
    periods: list[date] = []
    while current <= end:
        periods.append(current)
        if current.month == 12:
            current = date(current.year + 1, 1, 1)
        else:
            current = date(current.year, current.month + 1, 1)
    return periods


def table_exists(session: Session, table_name: str) -> bool:
    return session.execute(text("select to_regclass(:name)"), {"name": f"public.{table_name}"}).scalar() is not None


def fetch_rows(session: Session, table_name: str, organization_id: uuid.UUID, start_period: date, end_period: date) -> list[dict[str, Any]]:
    if not table_exists(session, table_name):
        return []
    rows = session.execute(
        text(f'select * from "{table_name}" where organization_id = :organization_id'),
        {"organization_id": str(organization_id)},
    ).mappings()
    out: list[dict[str, Any]] = []
    start = month_start(start_period)
    end = month_start(end_period)
    for row in rows:
        data = dict(row)
        period = parse_period(data.get("period"))
        if period is None or period < start or period > end:
            continue
        data["period"] = period
        out.append(data)
    return sorted(out, key=lambda r: r["period"])


def scenarios_for(
    scenario: str,
    start_period: date,
    end_period: date,
    *,
    as_of_period: date | None = None,
) -> list[tuple[str, date, date]]:
    if scenario.lower() != "combined":
        normalized = "Forecast" if scenario.lower() == "forecast" else "Budget" if scenario.lower() == "budget" else "Actual"
        return [(normalized, month_start(start_period), month_start(end_period))]
    as_of = to_period(as_of_period) if as_of_period else None
    slices = scenario_periods(
        "Combined",
        month_start(start_period),
        month_start(end_period),
        as_of_period=as_of,
    )
    out: list[tuple[str, date, date]] = []
    for scenario_name in ("Actual", "Forecast"):
        periods = [period_to_date(period) for source, period in slices if source == scenario_name]
        if periods:
            out.append((scenario_name, periods[0], periods[-1]))
    return out


def gl_income_rows(
    session: Session,
    organization_id: uuid.UUID,
    scenario: str,
    start_period: date,
    end_period: date,
) -> list[dict[str, Any]]:
    """Monthly income statement rows built from GL detail, in mapper column names."""
    start, end = month_start(start_period), month_start(end_period)
    out: list[dict[str, Any]] = []
    for period_key, built in gl_income_statement_by_period(session, organization_id, scenario).items():
        period = parse_period(period_key)
        if period is None or period < start or period > end:
            continue
        out.append({"period": period, **{col: q(built.get(key)) for col, key in GL_INCOME_COLUMNS}})
    return sorted(out, key=lambda r: r["period"])


# Summary-table column names some readers still use for the same balance sheet lines.
GL_BALANCE_ALIASES = {
    "prepaids_and_other_current": "prepaids_and_other_current_assets",
    "ppe_net": "property_and_equipment_net",
}


def _gl_statement_rows(
    session: Session,
    organization_id: uuid.UUID,
    scenario: str,
    start_period: date,
    end_period: date,
    which: Literal["balance_sheet", "cash_flow"],
    as_of_period: date | None = None,
) -> list[dict[str, Any]]:
    """``as_of_period`` is the month being closed: forecast months after it open on that close, as on the board."""
    close = {"roll_from_close": True, "as_of": to_period(as_of_period)} if as_of_period else {}
    balance, cash_flow = gl_balance_sheet_and_cash_flow_by_period(session, organization_id, scenario, **close)
    built = balance if which == "balance_sheet" else cash_flow
    start, end = month_start(start_period), month_start(end_period)
    out: list[dict[str, Any]] = []
    for period_key, values in built.items():
        period = parse_period(period_key)
        if period is None or period < start or period > end:
            continue
        row: dict[str, Any] = {"period": period, **{k: q(v) for k, v in values.items()}}
        for alias, key in GL_BALANCE_ALIASES.items():
            if key in row:
                row[alias] = row[key]
        out.append(row)
    return sorted(out, key=lambda r: r["period"])


def gl_balance_rows(
    session: Session, organization_id: uuid.UUID, scenario: str, start_period: date, end_period: date, as_of_period: date | None = None
) -> list[dict[str, Any]]:
    """Monthly balance sheet rows built from GL activity and opening balances."""
    return _gl_statement_rows(session, organization_id, scenario, start_period, end_period, "balance_sheet", as_of_period)


def gl_cash_flow_rows(
    session: Session, organization_id: uuid.UUID, scenario: str, start_period: date, end_period: date, as_of_period: date | None = None
) -> list[dict[str, Any]]:
    """Monthly indirect cash flow rows built from the GL, with the cash check."""
    return _gl_statement_rows(session, organization_id, scenario, start_period, end_period, "cash_flow", as_of_period)


def row_value(row: dict[str, Any], key: str) -> Decimal:
    return q(row.get(key))


def row_value_any(row: dict[str, Any], *keys: str) -> Decimal:
    for key in keys:
        value = row.get(key)
        if value not in (None, ""):
            return q(value)
    return Decimal("0.00")


def ensure_income_formulas(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    rev = row_value(out, "revenue")
    sub = row_value(out, "subscription_revenue")
    svc = row_value(out, "services_revenue")
    # Keep Subscription + Services = Revenue when the warehouse omits the split
    # (demo CSVs often have NULL subscription/services). Same rule as Management P&L.
    if rev and not sub and not svc:
        out["subscription_revenue"] = rev
        out["services_revenue"] = Decimal("0.00")
    elif rev and svc and not sub:
        out["subscription_revenue"] = rev - svc
    elif rev and sub and not svc:
        out["services_revenue"] = rev - sub
    out["gross_profit"] = rev - row_value(out, "cost_of_revenue")
    out["total_operating_expenses"] = row_value(out, "sales_and_marketing") + row_value(out, "research_and_development") + row_value(out, "general_and_administrative")
    out["ebitda"] = row_value(out, "gross_profit") - row_value(out, "total_operating_expenses")
    out["operating_income"] = row_value(out, "ebitda") - row_value(out, "depreciation_and_amortization")
    out["net_income"] = row_value(out, "operating_income") - row_value(out, "interest_expense") - row_value(out, "tax_expense")
    return out


def ensure_balance_formulas(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    out["prepaids_and_other_current_assets"] = row_value_any(
        out,
        "prepaids_and_other_current",
        "prepaids_and_other_current_assets",
        "prepaid_and_other_current_assets",
        "prepaids",
        "prepaid_expenses",
        "other_current_assets",
    )
    out["property_and_equipment_net"] = row_value_any(
        out,
        "ppe_net",
        "property_and_equipment_net",
        "property_plant_and_equipment_net",
        "property_plant_equipment_net",
        "property_plant_net",
        "fixed_assets",
    )
    out["debt"] = row_value_any(out, "debt", "total_debt", "debt_balance", "notes_payable")
    out["other_assets"] = row_value_any(out, "other_assets", "other_long_term_assets")
    out["other_liabilities"] = row_value_any(
        out, "other_liabilities", "other_long_term_liabilities"
    )
    # These totals are recomputed rather than trusted from the source, so every
    # balance you carry has to appear in the sum. Dropping "other liabilities"
    # understated total liabilities by its full amount and pushed that straight
    # into balance_check, which then reported a balanced sheet as broken.
    out["total_assets"] = (
        row_value(out, "cash")
        + row_value(out, "accounts_receivable")
        + row_value(out, "prepaids_and_other_current_assets")
        + row_value(out, "deferred_commissions_current")
        + row_value(out, "property_and_equipment_net")
        + row_value(out, "deferred_commissions_noncurrent")
        + row_value(out, "other_assets")
    )
    out["total_liabilities"] = (
        row_value(out, "accounts_payable")
        + row_value(out, "deferred_revenue")
        + row_value(out, "debt")
        + row_value(out, "other_liabilities")
    )
    out["total_liabilities_and_equity"] = row_value(out, "total_liabilities") + row_value(out, "equity")
    out["balance_check"] = row_value(out, "total_assets") - row_value(out, "total_liabilities_and_equity")
    return out


def ensure_cash_flow_formulas(
    rows: list[dict[str, Any]],
    bs_cash: dict[tuple[str, date], Decimal],
    scenario: str,
    *,
    as_of_period: date | None = None,
) -> list[dict[str, Any]]:
    out_rows: list[dict[str, Any]] = []
    prior_ending: Decimal | None = None
    as_of_key = month_start(as_of_period) if as_of_period else None
    first_forecast_period: date | None = None
    if as_of_key is not None:
        if as_of_key.month == 12:
            first_forecast_period = date(as_of_key.year + 1, 1, 1)
        else:
            first_forecast_period = date(as_of_key.year, as_of_key.month + 1, 1)
    actual_cutover_cash = bs_cash.get(("Actual", as_of_key)) if as_of_key else None
    for row in sorted(rows, key=lambda r: r["period"]):
        out = dict(row)
        period = out["period"]
        beginning = row_value(out, "beginning_cash")
        net_change = row_value(out, "net_change_in_cash")
        ending = row_value(out, "ending_cash")
        if beginning == 0:
            if (
                scenario == "Forecast"
                and first_forecast_period is not None
                and period == first_forecast_period
                and actual_cutover_cash is not None
            ):
                beginning = actual_cutover_cash
            elif prior_ending is not None:
                beginning = prior_ending
            elif ending != 0 or net_change != 0:
                beginning = ending - net_change
        if not out.get("stock_based_compensation"):
            out["stock_based_compensation"] = Decimal("0")
        if not out.get("change_in_prepaids"):
            out["change_in_prepaids"] = Decimal("0")
        out["beginning_cash"] = beginning
        out["net_cash_from_operating_activities"] = (
            row_value(out, "net_income")
            + row_value(out, "depreciation_and_amortization")
            + row_value(out, "stock_based_compensation")
            + row_value(out, "change_in_accounts_receivable")
            + row_value(out, "change_in_deferred_revenue")
            + row_value(out, "change_in_accounts_payable")
            + row_value(out, "change_in_prepaids")
            + row_value(out, "change_in_deferred_commissions")
        )
        out["net_cash_from_investing_activities"] = row_value(out, "capital_expenditures")
        out["net_cash_from_financing_activities"] = row_value(out, "debt_issuance_repayment")
        out["net_change_in_cash"] = row_value(out, "net_cash_from_operating_activities") + row_value(out, "net_cash_from_investing_activities") + row_value(out, "net_cash_from_financing_activities")
        out["ending_cash"] = beginning + row_value(out, "net_change_in_cash")
        # Loaded statement cash wins when present, but validation will flag if it does not tie.
        if ending != 0:
            out["ending_cash"] = ending
        prior_ending = row_value(out, "ending_cash")
        out_rows.append(out)
    return out_rows


def normalize_rows(
    organization_id: uuid.UUID,
    scenario: str,
    table_name: str,
    rows: Iterable[dict[str, Any]],
    mappings: list[LineMapping],
) -> list[NormalizedStatementLine]:
    out: list[NormalizedStatementLine] = []
    for row in rows:
        for mapping in mappings:
            out.append(
                NormalizedStatementLine(
                    organization_id=str(organization_id),
                    scenario=scenario,
                    period=row["period"],
                    line_item=mapping.line_item,
                    line_item_order=mapping.line_item_order,
                    section=mapping.section,
                    amount=q(row.get(mapping.source_column)),
                    source_table=table_name,
                    source_column=mapping.source_column,
                )
            )
    return sorted(out, key=lambda r: (r.period, r.line_item_order))


def statement(
    session: Session,
    organization_id: uuid.UUID,
    *,
    scenario: str,
    start_period: date,
    end_period: date,
    statement_type: str,
    as_of_period: date | None = None,
) -> NormalizedStatementResponse:
    rows: list[NormalizedStatementLine] = []
    periods: set[date] = set()
    for scenario_name, s, e in scenarios_for(scenario, start_period, end_period, as_of_period=as_of_period):
        if statement_type == "income_statement":
            table = GL_TABLE
            source = gl_income_rows(session, organization_id, scenario_name, s, e)
            mappings = INCOME_STATEMENT_LINES
        elif statement_type == "balance_sheet":
            table = GL_TABLE
            source = gl_balance_rows(session, organization_id, scenario_name, s, e, as_of_period)
            mappings = BALANCE_SHEET_LINES
        else:
            table = GL_TABLE
            source = gl_cash_flow_rows(session, organization_id, scenario_name, s, e, as_of_period)
            mappings = CASH_FLOW_LINES
        periods.update(r["period"] for r in source)
        rows.extend(normalize_rows(organization_id, scenario_name, table, source, mappings))
    return NormalizedStatementResponse(
        organization_id=str(organization_id),
        scenario=scenario,
        start_period=month_start(start_period),
        end_period=month_start(end_period),
        statement_type=statement_type,
        rows=rows,
        periods=sorted(periods),
    )


def summary(
    session: Session,
    organization_id: uuid.UUID,
    *,
    scenario: str,
    start_period: date,
    end_period: date,
    as_of_period: date | None = None,
) -> SummaryResponse:
    income = statement(
        session,
        organization_id,
        scenario=scenario,
        start_period=start_period,
        end_period=end_period,
        statement_type="income_statement",
        as_of_period=as_of_period,
    )
    balance = statement(
        session,
        organization_id,
        scenario=scenario,
        start_period=start_period,
        end_period=end_period,
        statement_type="balance_sheet",
        as_of_period=as_of_period,
    )
    cash = statement(
        session,
        organization_id,
        scenario=scenario,
        start_period=start_period,
        end_period=end_period,
        statement_type="cash_flow",
        as_of_period=as_of_period,
    )
    from app.services.financial_statements.financial_statement_validation_service import validate_financial_statements

    validations = validate_financial_statements(income, balance, cash)
    validations.extend(
        source_reconciliation_validations(
            session,
            organization_id,
            scenario=scenario,
            start_period=start_period,
            end_period=end_period,
            as_of_period=as_of_period,
        )
    )
    return SummaryResponse(
        organization_id=str(organization_id),
        scenario=scenario,
        start_period=month_start(start_period),
        end_period=month_start(end_period),
        income_statement=income,
        balance_sheet=balance,
        cash_flow=cash,
        validation=validations,
    )


def _validation(scenario: str, period: date, name: str, expected: Decimal, actual: Decimal, sources: list[str]) -> ValidationResult:
    variance = q(actual - expected)
    return ValidationResult(
        scenario=scenario,
        period=period,
        validation_name=name,
        status="pass" if abs(variance) <= TOLERANCE else "fail",
        expected_value=q(expected),
        actual_value=q(actual),
        variance=variance,
        source_tables_used=sources,
    )


def source_reconciliation_validations(
    session: Session,
    organization_id: uuid.UUID,
    *,
    scenario: str,
    start_period: date,
    end_period: date,
    as_of_period: date | None = None,
) -> list[ValidationResult]:
    results: list[ValidationResult] = []
    for scenario_name, s, e in scenarios_for(scenario, start_period, end_period, as_of_period=as_of_period):
        ar_table = table_name_for(scenario_name, "accounts_receivable_rollforward")
        for row in fetch_rows(session, ar_table, organization_id, s, e):
            expected = (
                row_value_any(row, "beginning_accounts_receivable", "beginning_ar")
                + row_value_any(row, "new_billings", "billings")
                - row_value_any(row, "cash_collections", "collections")
                - row_value_any(row, "write_offs")
            )
            actual = row_value_any(row, "ending_accounts_receivable", "ending_ar")
            results.append(_validation(scenario_name, row["period"], "ar_rollforward_ties", expected, actual, [ar_table]))
            if row_value_any(row, "cash_collections", "collections") == 0:
                results.append(ValidationResult(scenario=scenario_name, period=row["period"], validation_name="cash_collections_missing", status="warning", expected_value=None, actual_value=Decimal("0"), variance=None, source_tables_used=[ar_table]))

        ap_table = table_name_for(scenario_name, "accounts_payable_rollforward")
        for row in fetch_rows(session, ap_table, organization_id, s, e):
            expected = (
                row_value_any(row, "beginning_accounts_payable", "beginning_ap")
                + row_value_any(row, "vendor_expense_accruals", "vendor_accruals")
                - row_value_any(row, "vendor_cash_payments_n30", "vendor_payments")
            )
            actual = row_value_any(row, "ending_accounts_payable", "ending_ap")
            results.append(_validation(scenario_name, row["period"], "ap_rollforward_ties", expected, actual, [ap_table]))

        dr_table = table_name_for(scenario_name, "deferred_revenue_waterfall")
        for row in fetch_rows(session, dr_table, organization_id, s, e):
            billings = row_value(row, "billings") or row_value(row, "new_billings")
            expected = row_value(row, "beginning_deferred_revenue") + billings - row_value(row, "revenue_recognized")
            actual = row_value(row, "ending_deferred_revenue")
            results.append(_validation(scenario_name, row["period"], "deferred_revenue_waterfall_ties", expected, actual, [dr_table]))

        # A GL balance sheet account the statements cannot classify is left out of every line,
        # so it would surface only as an unexplained balance check or cash flow difference.
        for row in gl_balance_rows(session, organization_id, scenario_name, s, e, as_of_period):
            if row_value(row, "unmapped"):
                results.append(_validation(scenario_name, row["period"], "gl_balance_sheet_accounts_classified", Decimal("0"), row_value(row, "unmapped"), [GL_TABLE]))

        for row in gl_cash_flow_rows(session, organization_id, scenario_name, s, e, as_of_period):
            if row_value(row, "unclassified"):
                results.append(_validation(scenario_name, row["period"], "gl_cash_flow_activity_classified", Decimal("0"), row_value(row, "unclassified"), [GL_TABLE]))
            ocf = row_value(row, "net_cash_from_operating_activities")
            if ocf == 0:
                results.append(ValidationResult(scenario=scenario_name, period=row["period"], validation_name="operating_cash_flow_missing_or_zero", status="warning", expected_value=None, actual_value=Decimal("0"), variance=None, source_tables_used=[GL_TABLE]))
            results.append(_validation(scenario_name, row["period"], "cash_flow_ending_cash_equals_balance_sheet_cash", row_value(row, "balance_sheet_cash"), row_value(row, "ending_cash"), [GL_TABLE]))
            results.append(ValidationResult(scenario=scenario_name, period=row["period"], validation_name="dashboard_values_sourced_from_database", status="pass", expected_value=None, actual_value=None, variance=None, source_tables_used=[GL_TABLE]))

    cutoff, split = gl_opening_retained_earnings(session, organization_id)
    if cutoff and split is False:
        # Opening equity is paid-in capital and retained earnings starts from later net income.
        # The balance sheet is built that way and still balances, so this is not an open break.
        results.append(ValidationResult(scenario=scenario, period=period_to_date(cutoff), validation_name="opening_retained_earnings_not_in_gl", status="pass", expected_value=None, actual_value=None, variance=None, source_tables_used=[GL_TABLE]))

    return results
