"""Build board-compatible TS_DATA and forecast-engine SRC payloads from warehouse."""

from __future__ import annotations

import logging
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.services.dashboard.query_utils import fetch_table_rows, table_exists, value_any
from app.services.mrr.bucket_columns import BUCKET_COLUMNS, has_bucket_columns
from app.services.reporting.as_of_period import bind_as_of_period, reset_as_of_period
from app.services.reporting.export.data_collector import collect_reporting_bundle
from app.services.reporting.gl_balance_sheet import gl_balance_sheet_and_cash_flow_by_period
from app.services.reporting.gl_income_statement import (
    GL_VERSION_BY_SCENARIO,
    OPEX_LINE_BY_DEPARTMENT,
    build_account_number_rows,
    build_cogs_detail_rows,
    build_expense_type_rows,
    build_income_statement_rows,
    build_marketing_program_rows,
    build_opex_detail_rows,
    fetch_gl_pl_rows,
    gl_income_statement_by_period,
)
from app.services.reporting.gl_rollup import trees_by_period
from app.services.reporting.account_activity import (
    attach_account_activity,
    attach_commission_payouts,
    attach_compensation_bridge,
    compensation_bridges_by_period,
    load_activity_rows,
    load_commission_inputs,
    rows_for_period,
)
from app.services.reporting.commentary_feeds import attach_commentary_feeds, feeds_for_period, load_commentary_feeds
from app.services.reporting.vendor_usage import attach_usage_measures, build_vendor_usage_payload
from app.services.reporting.fiscal_year import plan_months_kept
from app.services.reporting.org_reporting_settings import (
    ensure_org_reporting_defaults,
    review_reporting_window,
)
from app.services.reporting.period_utils import period_range, prior_period, to_period
from app.services.reporting.pipeline_deals import (
    build_implementation_fees,
    build_opp_pipeline,
    build_pipeline_book,
    closed_new_business_acv,
)
from app.services.reporting.commission_book import build_commission_book, build_commission_expense
from app.services.reporting.validation_gate import raise_if_validation_blocked

IS_FIELD_SPECS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("revenue", ("revenue",)),
    ("cogs", ("cogs", "cost_of_revenue")),
    ("gross_profit", ("gross_profit",)),
    ("sm", ("sm", "sales_and_marketing")),
    ("rd", ("rd", "research_and_development")),
    ("ga", ("ga", "general_and_administrative")),
    ("total_opex", ("total_opex", "total_operating_expenses")),
    ("ebitda", ("ebitda",)),
    ("da", ("da", "depreciation_and_amortization")),
    ("interest", ("interest", "interest_expense")),
    ("tax", ("tax", "tax_expense")),
    ("op_income", ("op_income", "operating_income")),
    ("pretax", ("pretax", "pretax_income", "income_before_tax")),
    ("net_income", ("net_income",)),
    ("sbc", ("sbc", "stock_based_compensation")),
)

BS_FIELD_SPECS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("cash", ("cash",)),
    ("ar", ("ar", "accounts_receivable")),
    (
        "prepaids",
        (
            "prepaids_and_other_current",
            "prepaids",
            "prepaid_expenses",
            "prepaids_and_other_current_assets",
            "prepaid_and_other_current_assets",
        ),
    ),
    (
        "prepaids_and_other_current_assets",
        (
            "prepaids_and_other_current",
            "prepaids_and_other_current_assets",
            "prepaids",
            "prepaid_expenses",
            "prepaid_and_other_current_assets",
        ),
    ),
    ("other_current", ("other_current_assets", "other_current")),
    ("deferred_commissions_current", ("deferred_commissions_current",)),
    ("deferred_commissions_noncurrent", ("deferred_commissions_noncurrent",)),
    (
        "ppe",
        (
            "ppe_net",
            "ppe",
            "property_and_equipment_net",
            "property_plant_equipment_net",
            "property_plant_and_equipment_net",
            "property_plant_net",
            "fixed_assets",
        ),
    ),
    (
        "property_and_equipment_net",
        (
            "ppe_net",
            "property_and_equipment_net",
            "ppe",
            "property_plant_equipment_net",
            "property_plant_and_equipment_net",
            "property_plant_net",
            "fixed_assets",
        ),
    ),
    ("other_assets", ("other_assets",)),
    ("unmapped", ("unmapped",)),
    ("ap", ("ap", "accounts_payable")),
    ("dr", ("deferred_revenue", "dr")),
    ("deferred_rev", ("deferred_revenue", "dr", "deferred_rev")),
    ("debt", ("debt", "total_debt", "debt_balance", "notes_payable")),
    ("other_liabilities", ("other_liabilities",)),
    ("paid_in_capital", ("paid_in_capital",)),
    ("apic_sbc", ("apic_stock_compensation",)),
    ("retained_earnings", ("retained_earnings",)),
    ("current_period_net_income", ("current_period_net_income",)),
    ("equity", ("equity",)),
    ("total_assets", ("total_assets",)),
    ("total_liabilities", ("total_liabilities", "total_liab")),
    ("total_le", ("total_liabilities_and_equity", "total_le")),
)

CFS_FIELD_SPECS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("beginning_cash", ("beginning_cash",)),
    ("net_income", ("net_income",)),
    ("da", ("da", "depreciation_and_amortization")),
    ("sbc", ("sbc", "stock_based_compensation")),
    ("other_non_cash", ("other_non_cash",)),
    ("chg_ar", ("chg_ar", "change_in_accounts_receivable")),
    ("chg_dr", ("chg_dr", "change_in_deferred_revenue")),
    ("chg_ap", ("chg_ap", "change_in_accounts_payable")),
    ("chg_prepaids", ("chg_prepaids", "change_in_prepaids")),
    ("chg_deferred_commissions", ("chg_deferred_commissions", "change_in_deferred_commissions")),
    ("chg_other_liab", ("change_in_other_liabilities",)),
    ("chg_other_assets", ("change_in_other_assets", "chg_other_assets")),
    ("unclassified", ("unclassified",)),
    ("cfo", ("cfo", "net_cash_from_operating_activities")),
    ("capex", ("capex", "capital_expenditures")),
    ("cfi", ("cfi", "net_cash_from_investing_activities")),
    ("cff", ("cff", "net_cash_from_financing_activities")),
    ("debt", ("debt", "debt_issuance_repayment")),
    ("equity_issuance", ("equity_issuance",)),
    ("net_change", ("net_change", "net_change_in_cash")),
    ("ending_cash", ("ending_cash",)),
    ("cash_check", ("cash_check",)),
)

# Legacy maps retained for modules that import by name.
IS_KEY_MAP = dict(IS_FIELD_SPECS)
BS_KEY_MAP = dict(BS_FIELD_SPECS)
CFS_KEY_MAP = dict(CFS_FIELD_SPECS)

# Waterfall lines follow the movement columns. New Business is the new-logo amount.
# Winback is Reactivation. First-year expansion is Expansion. First-year contraction is
# Contraction. No-start is Churn. Customer Success columns stay on the retention base.
MRR_FIELD_SPECS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("arr_bop", ("beginning_arr", "beginning_mrr")),
    ("arr_nb", ("new_logo_arr", "new_business_arr", "new_mrr")),
    ("arr_exp", ("expansion_arr", "expansion_mrr")),
    ("arr_cont", ("contraction_arr", "contraction_mrr")),
    ("arr_churn", ("churn_arr", "churn_mrr")),
    ("arr_react", ("reactivation_arr", "reactivation_mrr")),
    ("arr_nn", ("net_new_arr", "net_new_mrr")),
    ("arr_eop", ("ending_arr", "ending_mrr")),
    ("arr_cs_bop", ("customer_success_beginning_arr",)),
)
# Retention stays on Customer Success when those columns are loaded. The waterfall
# lines above include winback, first-year expansion, first-year contraction, and no-start.
MRR_RETENTION_SPECS: tuple[tuple[str, str], ...] = (
    ("arr_cs_exp", "customer_success_expansion_arr"),
    ("arr_cs_cont", "customer_success_contraction_arr"),
    ("arr_cs_churn", "customer_success_churn_arr"),
    ("arr_cs_react", "customer_success_reactivation_arr"),
)

ARR_WATERFALL_ROW_KEYS: tuple[str, ...] = (
    "Beginning",
    "New Business",
    "Expansion",
    "Contraction",
    "Churn",
    "Reactivation",
    "Ending",
)
BUDGET_WF_PREFIX = "Budget_"


def _dec(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(Decimal(str(value)))
    except Exception:
        return None


def _read_statement_table(
    db: Session,
    organization_id: uuid.UUID,
    table_name: str,
) -> list[dict[str, Any]]:
    if not table_exists(db, table_name):
        return []
    return fetch_table_rows(db, table_name, organization_id)


def _gl_statement_rows(
    db: Session,
    organization_id: uuid.UUID,
    prefix: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Balance sheet and cash flow rows for ``actual`` / ``budget`` / ``forecast`` from the GL.

    Every Forecast month opens on the prior Actual month when that month is closed, and January opens on
    December (``roll_after_close``).
    """
    balance, cash_flow = gl_balance_sheet_and_cash_flow_by_period(db, organization_id, prefix, roll_from_close=True)
    return (
        [{"period": p, **row} for p, row in sorted(balance.items())],
        [{"period": p, **row} for p, row in sorted(cash_flow.items())],
    )


def _row_field_value(raw: dict[str, Any], *aliases: str) -> float | None:
    for key in aliases:
        if raw.get(key) not in (None, ""):
            return _dec(raw.get(key))
    return None


def _loaded_collections(raw: dict[str, Any]) -> float | None:
    """A blank collections month stays blank. The invoice column's zero is not a loaded month."""
    primary = _row_field_value(raw, "cash_collections", "collections")
    if primary is not None:
        return primary
    invoice = _row_field_value(raw, "cash_collections_from_invoices")
    if invoice is None or invoice == 0:
        return None
    return invoice


def _period_dict_from_field_specs(
    rows: list[dict[str, Any]],
    field_specs: tuple[tuple[str, tuple[str, ...]], ...],
    *,
    extra: dict[str, Any] | None = None,
) -> dict[str, dict[str, float | None]]:
    out: dict[str, dict[str, float | None]] = {}
    for raw in rows:
        period_raw = raw.get("period") or raw.get("posting_period")
        if not period_raw:
            continue
        period = to_period(str(period_raw))
        bucket = out.setdefault(period, {})
        for dst, aliases in field_specs:
            val = _row_field_value(raw, *aliases)
            if val is not None:
                bucket[dst] = val
        if extra:
            for k, fn in extra.items():
                bucket[k] = fn(bucket)
    return out


def _period_dict_from_rows(
    rows: list[dict[str, Any]],
    key_map: dict[str, str | tuple[str, ...]],
    *,
    extra: dict[str, Any] | None = None,
) -> dict[str, dict[str, float | None]]:
    field_specs = tuple(
        (dst, aliases if isinstance(aliases, tuple) else (aliases,))
        for aliases, dst in ((v, k) for k, v in key_map.items())
    )
    return _period_dict_from_field_specs(rows, field_specs, extra=extra)


_OPPORTUNITY_METRIC = {
    "new business": "arr_nb",
    "expansion": "arr_exp",
    "contraction": "arr_cont",
    "churn": "arr_churn",
    "reactivation": "arr_react",
}
def _assemble_actual_arr(
    movements: dict[str, dict[str, float]],
    unmapped: dict[str, float],
    endings: dict[str, float],
) -> dict[str, dict[str, float | None]]:
    """Actual ARR from opportunity rows and subscriptions open on the month-end date.

    A movement whose type is not one of the five lines stays off those lines, on
    ``arr_unmapped``. Ending ARR is the open subscriptions. ``arr_tie_gap`` is
    that ending minus the prior ending and the named movements. Neither gap is
    folded into a line.
    """
    periods = sorted(set(movements) | set(unmapped) | set(endings))
    out: dict[str, dict[str, float | None]] = {}
    for period in periods:
        if len(period) != 7:
            continue
        prior = _prior_period(period)
        row: dict[str, float | None] = {"arr_bop": endings.get(prior)}
        moved = movements.get(period) or {}
        for metric in _OPPORTUNITY_METRIC.values():
            row[metric] = round(moved.get(metric, 0.0), 2)
        if period in endings:
            row["arr_eop"] = round(endings[period], 2)
        else:
            row["arr_eop"] = None
        extra = unmapped.get(period) or 0.0
        if abs(extra) >= 0.005:
            row["arr_unmapped"] = round(extra, 2)
        bop, eop = row.get("arr_bop"), row.get("arr_eop")
        if bop is not None and eop is not None:
            named = (
                bop
                + (row["arr_nb"] or 0)
                + (row["arr_exp"] or 0)
                + (row["arr_react"] or 0)
                - abs(row["arr_cont"] or 0)
                - abs(row["arr_churn"] or 0)
            )
            gap = round(eop - named, 2)
            if abs(gap) >= 0.5:
                row["arr_tie_gap"] = gap
        out[period] = row
    return out


def actual_arr_by_period(db: Session, organization_id: uuid.UUID) -> dict[str, dict[str, float | None]]:
    """Actual ARR by month from the waterfall the close wrote.

    The opportunities are added once, when the close builds ``actual_mrr_waterfall``.
    The board, the history, retention, and the forecast handoff read that table.
    Budget and forecast read their own waterfall tables the same way.
    """
    return _aggregate_mrr_by_period(
        _read_statement_table(db, organization_id, "actual_mrr_waterfall")
    )


def _aggregate_mrr_by_period(rows: list[dict[str, Any]]) -> dict[str, dict[str, float | None]]:
    """Sum MRR/ARR movement rows into one bucket per period."""
    totals: dict[str, dict[str, float]] = {}
    for raw in rows:
        period_raw = raw.get("period") or raw.get("posting_period")
        if not period_raw:
            continue
        period = to_period(str(period_raw))
        bucket = totals.setdefault(period, {})
        bucketed = has_bucket_columns(raw)
        for key, aliases in MRR_FIELD_SPECS:
            if key == "arr_cs_bop" and not bucketed:
                continue
            if bucketed and key == "arr_nb":
                aliases = ("new_logo_arr",)
            elif bucketed and key == "arr_react":
                # Every month: Customer Success reactivation plus winback. A new forecast
                # year uses the same line, even when reactivation_arr was stored without the winback.
                cs = _dec(value_any(raw, "customer_success_reactivation_arr"))
                win = _dec(value_any(raw, "winback_arr"))
                val = None if cs is None or win is None else cs + win
                if val is None:
                    val = _dec(value_any(raw, "reactivation_arr", "reactivation_mrr"))
                if val is None:
                    continue
                bucket[key] = bucket.get(key, 0.0) + val
                continue
            elif not bucketed:
                aliases = tuple(a for a in aliases if a not in BUCKET_COLUMNS)
            val = _dec(value_any(raw, *aliases))
            if val is None:
                continue
            bucket[key] = bucket.get(key, 0.0) + val
        if bucketed:
            for key, column in MRR_RETENTION_SPECS:
                val = _dec(value_any(raw, column))
                if val is None:
                    continue
                bucket[key] = bucket.get(key, 0.0) + val
    return totals


def _normalize_mrr_metrics(raw: dict[str, float | None]) -> dict[str, float | None]:
    """Net new, GRR and NRR are always calculated from the loaded movement components.

    GRR = (base - contraction - churn) / base
    NRR = (base + expansion + reactivation - contraction - churn) / base
    The base is the Customer Success beginning ARR when customer buckets are loaded, else beginning ARR.
    A rate is ``None`` when a component it needs is not loaded.
    """
    metrics = dict(raw)
    bop = metrics.get("arr_bop")
    base = metrics.get("arr_cs_bop") if metrics.get("arr_cs_bop") is not None else bop
    eop = metrics.get("arr_eop")
    nb, exp, react = metrics.get("arr_nb"), metrics.get("arr_exp"), metrics.get("arr_react")
    cont = abs(metrics["arr_cont"]) if metrics.get("arr_cont") is not None else None
    churn = abs(metrics["arr_churn"]) if metrics.get("arr_churn") is not None else None

    if None not in (nb, exp, react, cont, churn):
        metrics["arr_nn"] = nb + exp + react - cont - churn
    elif bop is not None and eop is not None:
        metrics["arr_nn"] = eop - bop
    else:
        metrics["arr_nn"] = None

    # Customer Success columns, when loaded, are the retention movements. The waterfall
    # lines include winback and the first-year movements, which stay out of GRR and NRR.
    if metrics.get("arr_cs_bop") is not None:
        ret_exp = metrics.get("arr_cs_exp")
        ret_react = metrics.get("arr_cs_react")
        ret_cont = abs(metrics["arr_cs_cont"]) if metrics.get("arr_cs_cont") is not None else None
        ret_churn = abs(metrics["arr_cs_churn"]) if metrics.get("arr_cs_churn") is not None else None
    else:
        ret_exp, ret_react, ret_cont, ret_churn = exp, react, cont, churn

    metrics["grr"] = None
    metrics["nrr"] = None
    if base and base > 0 and ret_cont is not None and ret_churn is not None:
        metrics["grr"] = (base - ret_cont - ret_churn) / base
        if ret_exp is not None and ret_react is not None:
            metrics["nrr"] = (base + ret_exp + ret_react - ret_cont - ret_churn) / base
    return metrics


def _merge_mrr_into_row(row: dict[str, float | None], mrr: dict[str, float | None]) -> None:
    for key in (
        "arr_bop",
        "arr_eop",
        "arr_nb",
        "arr_exp",
        "arr_churn",
        "arr_cont",
        "arr_react",
        "arr_nn",
        "nrr",
        "grr",
    ):
        if mrr.get(key) is not None:
            row[key] = mrr[key]


def _wf_row_from_mrr(metrics: dict[str, float | None]) -> dict[str, float | None]:
    cont = metrics.get("arr_cont") or 0.0
    churn = metrics.get("arr_churn") or 0.0
    return {
        "Beginning": metrics.get("arr_bop"),
        "New Business": metrics.get("arr_nb"),
        "Expansion": metrics.get("arr_exp"),
        "Contraction": -abs(cont),
        "Churn": -abs(churn),
        "Reactivation": metrics.get("arr_react"),
        "Ending": metrics.get("arr_eop"),
    }


def roll_forecast_arr(
    actual_mrr: dict[str, dict[str, float | None]],
    forecast_mrr: dict[str, dict[str, float | None]],
    *,
    as_of: str,
    periods: list[str],
) -> dict[str, dict[str, float | None]]:
    """Forecast months after ``as_of``, opening on the prior month's ending: the close's actual ending, then
    each rolled month's ending. A month keeps its own movements and its own change from beginning to ending.

    The stored forecast is not changed. A row whose movements do not reach its ending still does not (the
    waterfall and cash continuity C7 show it); a month whose change is not loaded ends unknown, and the next
    month has no opening.
    """
    out: dict[str, dict[str, float | None]] = {}
    prior_end = _normalize_mrr_metrics(actual_mrr.get(as_of, {})).get("arr_eop")
    for period in periods:
        if period <= as_of:
            continue
        metrics = _normalize_mrr_metrics(forecast_mrr.get(period, {}))
        bop, eop = metrics.get("arr_bop"), metrics.get("arr_eop")
        change = eop - bop if bop is not None and eop is not None else None
        metrics["planned_arr_bop"] = metrics.get("arr_bop")
        metrics["planned_arr_eop"] = metrics.get("arr_eop")
        metrics["arr_bop"] = prior_end
        metrics["arr_eop"] = prior_end + change if prior_end is not None and change is not None else None
        out[period] = metrics
        prior_end = metrics["arr_eop"]
    return out


def build_arr_waterfall_table(
    db: Session,
    organization_id: uuid.UUID,
    *,
    as_of: str,
    start_period: str,
    end_period: str,
) -> dict[str, list[float | None]]:
    """Board ARR table. Actual months are the waterfall the close wrote. Later months
    are the forecast waterfall rolled from that close. ``Budget_<row>`` rows are the
    budget waterfall.
    """
    periods = period_range(start_period, end_period)
    actual_mrr = actual_arr_by_period(db, organization_id)
    forecast_mrr = _aggregate_mrr_by_period(
        _read_statement_table(db, organization_id, "forecast_mrr_waterfall")
    )
    budget_mrr = _aggregate_mrr_by_period(
        _read_statement_table(db, organization_id, "budget_mrr_waterfall")
    )

    rolled = roll_forecast_arr(actual_mrr, forecast_mrr, as_of=as_of, periods=periods)
    table: dict[str, list[float | None]] = {key: [] for key in ARR_WATERFALL_ROW_KEYS}
    for period in periods:
        metrics = _normalize_mrr_metrics(actual_mrr.get(period, {})) if period <= as_of else rolled[period]
        wf_row = _wf_row_from_mrr(metrics)
        for key in ARR_WATERFALL_ROW_KEYS:
            table[key].append(wf_row.get(key))
    if budget_mrr:
        for key in ARR_WATERFALL_ROW_KEYS:
            table[BUDGET_WF_PREFIX + key.replace(" ", "_")] = []
        for period in periods:
            loaded = budget_mrr.get(period)
            wf_row = _wf_row_from_mrr(_normalize_mrr_metrics(loaded)) if loaded else {}
            for key in ARR_WATERFALL_ROW_KEYS:
                table[BUDGET_WF_PREFIX + key.replace(" ", "_")].append(wf_row.get(key))
    if any(actual_mrr.get(period, {}).get("arr_unmapped") for period in periods if period <= as_of):
        table["Unmapped"] = [
            actual_mrr.get(period, {}).get("arr_unmapped") if period <= as_of else None for period in periods
        ]
    if any(actual_mrr.get(period, {}).get("arr_tie_gap") for period in periods if period <= as_of):
        table["Tie gap"] = [
            actual_mrr.get(period, {}).get("arr_tie_gap") if period <= as_of else None for period in periods
        ]
    return table


def build_baseline_engine(
    db: Session,
    organization_id: uuid.UUID,
    *,
    as_of: str,
    start_period: str,
    end_period: str,
) -> dict[str, Any]:
    """Forecast-engine result shape for open months from warehouse forecast_* tables."""
    is_data = gl_income_statement_by_period(db, organization_id, "forecast")
    forecast_bs_rows, forecast_cfs_rows = _gl_statement_rows(db, organization_id, "forecast")
    bs_data = _period_dict_from_field_specs(forecast_bs_rows, BS_FIELD_SPECS)
    loaded = set(is_data) | set(bs_data)
    actual_periods = set(gl_income_statement_by_period(db, organization_id, "actual"))
    actual_periods |= set(actual_arr_by_period(db, organization_id))
    # Keep a loaded forecast month that has no actual, even when the close has moved onto it.
    fc_periods = plan_months_kept(
        period_range(start_period, end_period),
        as_of=as_of,
        plan_periods=loaded,
        actual_periods=actual_periods,
    )
    if not fc_periods:
        return {}

    for period, row in bs_data.items():
        _normalize_bs_display(row)
    actual_bs = _period_dict_from_field_specs(_gl_statement_rows(db, organization_id, "actual")[0], BS_FIELD_SPECS)
    for period, row in actual_bs.items():
        _normalize_bs_display(row)
    mrr_data = _aggregate_mrr_by_period(
        _read_statement_table(db, organization_id, "forecast_mrr_waterfall")
    )
    loaded_cfs = _period_dict_from_field_specs(forecast_cfs_rows, CFS_FIELD_SPECS)
    for row in loaded_cfs.values():
        _enrich_cfs_row(row)
    actual_mrr = actual_arr_by_period(db, organization_id)
    rolled_arr = roll_forecast_arr(actual_mrr, mrr_data, as_of=as_of, periods=sorted(fc_periods))

    results: dict[str, Any] = {}
    for period in fc_periods:
        is_row = dict(is_data.get(period, {}))
        _enrich_is(is_row)
        bs_row = bs_data.get(period, {})
        cfs_row = loaded_cfs.get(period) or build_cfs_from_statements(
            [period],
            {period: is_row},
            {period: bs_row},
            cross_scenario_bs=actual_bs,
            closed_through=as_of,
        ).get(period, {})
        mrr = rolled_arr.get(period) or _normalize_mrr_metrics(mrr_data.get(period, {}))

        arr = {
            "arr_bop": mrr.get("arr_bop"),
            "arr_nb": mrr.get("arr_nb"),
            "arr_exp": mrr.get("arr_exp"),
            "arr_react": mrr.get("arr_react"),
            "arr_cont": mrr.get("arr_cont"),
            "arr_nr_churn": mrr.get("arr_churn"),
            "ren_churn": 0.0,
            "arr_churn": mrr.get("arr_churn"),
            "arr_nn": mrr.get("arr_nn"),
            "arr_eop": mrr.get("arr_eop"),
            "grr": mrr.get("grr"),
            "nrr": mrr.get("nrr"),
            "is_actual": False,
        }
        opex = (is_row.get("sm") or 0.0) + (is_row.get("rd") or 0.0) + (is_row.get("ga") or 0.0)
        if is_row.get("total_opex") is None and opex:
            is_row["total_opex"] = opex

        cfs = {
            "beg_cash": cfs_row.get("beginning_cash"),
            "ni": cfs_row.get("net_income"),
            "da": cfs_row.get("da"),
            "sbc": cfs_row.get("sbc"),
            "chg_ar": cfs_row.get("chg_ar"),
            "chg_dr": cfs_row.get("chg_dr"),
            "chg_ap": cfs_row.get("chg_ap"),
            "chg_pre": cfs_row.get("chg_prepaids"),
            "chg_dc": cfs_row.get("chg_deferred_commissions"),
            "cfo": cfs_row.get("cfo"),
            "capex": cfs_row.get("capex"),
            "cfi": cfs_row.get("cfi"),
            "cff": cfs_row.get("cff") or 0.0,
            "net_change": cfs_row.get("net_change"),
            "end_cash": cfs_row.get("ending_cash"),
            "cash_tie_variance": cfs_row.get("cash_tie_variance"),
            "ar": bs_row.get("ar"),
            "ap": bs_row.get("ap"),
            "end_dr": bs_row.get("dr"),
            "is_actual": False,
        }
        bs = {
            "cash": bs_row.get("cash"),
            "ar": bs_row.get("ar"),
            "ap": bs_row.get("ap"),
            "dr": bs_row.get("dr"),
            "deferred_rev": bs_row.get("deferred_rev"),
            "prepaids": bs_row.get("prepaids"),
            "deferred_commissions_current": bs_row.get("deferred_commissions_current"),
            "deferred_commissions_noncurrent": bs_row.get("deferred_commissions_noncurrent"),
            "ppe": bs_row.get("ppe"),
            "other_assets": bs_row.get("other_assets"),
            "other_liabilities": bs_row.get("other_liabilities"),
            "debt": bs_row.get("debt"),
            "total_assets": bs_row.get("total_assets"),
            "total_liabilities": bs_row.get("total_liabilities"),
            "total_le": bs_row.get("total_le"),
            "equity": bs_row.get("equity"),
            "is_actual": False,
        }
        results[period] = {"p": period, "arr": arr, "is": is_row, "cfs": cfs, "bs": bs}
    return results


def build_cash_bridge_data(
    db: Session,
    organization_id: uuid.UUID,
    *,
    start_period: str,
    end_period: str,
) -> dict[str, dict[str, dict[str, float | None]]]:
    """Direct cash bridge rows by scenario and period (from *_cash_flow_bridge tables)."""
    scenarios: dict[str, dict[str, dict[str, float | None]]] = {}
    field_specs: tuple[tuple[str, tuple[str, ...]], ...] = (
        ("beginning_cash", ("beginning_cash",)),
        ("ending_cash", ("ending_cash",)),
        ("collections", ("cash_collections", "collections", "cash_collections_from_invoices")),
        ("payroll", ("payroll_cash_out",)),
        ("commission", ("commission_cash_out",)),
        ("vendor", ("vendor_cash_out_n30",)),
        ("tax", ("tax_cash_out",)),
        ("interest", ("interest_cash_out",)),
        ("other_operating", ("other_operating_cash_out",)),
        ("capex", ("capex",)),
        ("financing", ("financing_to_maintain_cash_floor", "financing")),
        ("cash_floor", ("cash_floor",)),
    )
    allowed = set(period_range(start_period, end_period))
    # Prior-year collections sit on the same bridge. Actual keeps them so a year-to-date
    # comparison can sum both windows. Budget and forecast stay on the fiscal year.
    actual_allowed = set(period_range(f"{int(start_period[:4]) - 1}-01", end_period))
    for scenario, prefix in (("Actual", "actual"), ("Forecast", "forecast"), ("Budget", "budget")):
        period_ok = actual_allowed if scenario == "Actual" else allowed
        rows = _read_statement_table(db, organization_id, f"{prefix}_cash_flow_bridge")
        by_period: dict[str, dict[str, float | None]] = {}
        for raw in rows:
            period_raw = raw.get("period") or raw.get("posting_period")
            if not period_raw:
                continue
            period = to_period(str(period_raw))
            if period not in period_ok:
                continue
            bucket: dict[str, float | None] = {}
            for dst, aliases in field_specs:
                val = _loaded_collections(raw) if dst == "collections" else _row_field_value(raw, *aliases)
                if val is not None:
                    bucket[dst] = val
            if bucket:
                by_period[period] = bucket
        if by_period:
            scenarios[scenario] = by_period
    _read_actual_commission_cash_from_gl(db, organization_id, scenarios)
    _align_bridge_balances_to_statement(db, organization_id, scenarios, allowed)
    return scenarios


def _actual_walk_sum(row: dict[str, float | None]) -> float:
    """Closed-month sources and uses, before unexplained cash."""
    return (
        float(row.get("beginning_cash") or 0)
        + float(row.get("collections") or 0)
        - float(row.get("payroll") or 0)
        - float(row.get("commission") or 0)
        - float(row.get("vendor") or 0)
        - float(row.get("tax") or 0)
        - float(row.get("interest") or 0)
        - float(row.get("other_operating") or 0)
        - float(row.get("capex") or 0)
        + float(row.get("financing") or 0)
    )


def _read_actual_commission_cash_from_gl(
    db: Session,
    organization_id: uuid.UUID,
    scenarios: dict[str, dict[str, dict[str, float | None]]],
) -> None:
    """Closed-month commissions cash is the GL cash line. A missing line is $0.

    The other walk lines stay as stored. After the commission line is the GL
    amount, unexplained cash is ending cash minus that walk. It is not folded
    into other operating.
    """
    actual = scenarios.get("Actual")
    if not actual:
        return
    from app.services.warehouse.compile_schedules import _gl_commission_cash_paid

    for period, row in actual.items():
        paid = _gl_commission_cash_paid(db, organization_id, period)
        row["commission"] = 0.0 if paid is None else float(paid)
        if row.get("beginning_cash") is None or row.get("ending_cash") is None:
            continue
        residual = round(float(row["ending_cash"]) - _actual_walk_sum(row), 2)
        row["unexplained"] = residual
        row["bridge_check"] = residual


def _align_bridge_balances_to_statement(
    db: Session,
    organization_id: uuid.UUID,
    scenarios: dict[str, dict[str, dict[str, float | None]]],
    allowed: set[str],
) -> None:
    """Force bridge beginning/ending cash onto the CFS spine for Budget and Forecast.

    Bridge line items (collections, payroll, …) stay as the only source of that detail.
    Balances must not contradict the cash flow statement / balance sheet. Prefer CFS;
    fall back to BS cash for ending when a CFS row is absent.
    """
    for scenario, prefix in (("Budget", "budget"), ("Forecast", "forecast")):
        bucket = scenarios.get(scenario)
        if not bucket:
            continue
        bs_rows, cfs_rows = _gl_statement_rows(db, organization_id, prefix)
        cfs_by = {
            to_period(str(raw.get("period") or raw.get("posting_period"))): raw
            for raw in cfs_rows
            if raw.get("period") or raw.get("posting_period")
        }
        bs_by = {
            to_period(str(raw.get("period") or raw.get("posting_period"))): raw
            for raw in bs_rows
            if raw.get("period") or raw.get("posting_period")
        }
        for period, row in bucket.items():
            if period not in allowed:
                continue
            cfs = cfs_by.get(period) or {}
            bs = bs_by.get(period) or {}
            beg = _row_field_value(cfs, "beginning_cash")
            end = _row_field_value(cfs, "ending_cash")
            if end is None:
                end = _row_field_value(bs, "cash")
            if beg is not None:
                row["beginning_cash"] = beg
            if end is not None:
                row["ending_cash"] = end


def _align_budget_balances_to_statement(
    db: Session,
    organization_id: uuid.UUID,
    scenarios: dict[str, dict[str, dict[str, float | None]]],
    allowed: set[str],
) -> None:
    """Backward-compatible alias — prefer `_align_bridge_balances_to_statement`. """
    _align_bridge_balances_to_statement(db, organization_id, scenarios, allowed)


def build_unified_outlook_payload(
    db: Session,
    organization_id: uuid.UUID,
    *,
    as_of: str,
    start_period: str,
    end_period: str,
) -> dict[str, Any]:
    """Shared actual + forecast baseline blocks for board and forecast engine."""
    ts_data = build_ts_data(
        db,
        organization_id,
        as_of=as_of,
        start_period=start_period,
        end_period=end_period,
    )
    src = build_forecast_engine_src(db, organization_id, as_of=as_of)
    from app.services.predictive_planning.mc_inputs import outlook_mc_priors
    from app.services.predictive_planning.prior_history import build_prior_history
    from app.services.readiness.plan_risk_policy import plan_risk_policy
    from app.services.reporting.cash_continuity import (
        cash_continuity_payload,
        validate_cash_continuity,
    )

    continuity = validate_cash_continuity(
        db,
        organization_id,
        as_of=as_of,
        start_period=start_period,
        end_period=end_period,
    )
    bridge_residual = None
    if any(c.code == "C4" and c.scenario == "Actual" and c.period == as_of for c in continuity.failures):
        from app.services.warehouse.cash_bridge_residual import bridge_residual_breakdown

        bridge_residual = bridge_residual_breakdown(db, organization_id, as_of)
    arr_wf = build_arr_waterfall_table(
        db,
        organization_id,
        as_of=as_of,
        start_period=start_period,
        end_period=end_period,
    )
    sources = _outlook_material_sources(
        ts_data=ts_data,
        arr_waterfall=arr_wf,
        as_of=as_of,
        organization_id=organization_id,
    )
    actual_funnel = _scenario_funnel(db, organization_id, "Actual", start_period, as_of)
    forecast_loaded = _scenario_funnel(
        db, organization_id, "Forecast", start_period, end_period,
    )
    forecast_funnel = {
        period: row
        for period, row in forecast_loaded.items()
        if period > as_of or period not in actual_funnel
    }
    return {
        "TS_DATA": ts_data,
        "SRC": src,
        "ARR_WATERFALL": arr_wf,
        "baseline_engine": build_baseline_engine(
            db,
            organization_id,
            as_of=as_of,
            start_period=start_period,
            end_period=end_period,
        ),
        "CASH_BRIDGE": build_cash_bridge_data(
            db,
            organization_id,
            start_period=start_period,
            end_period=end_period,
        ),
        "CASH_CONTINUITY": cash_continuity_payload(continuity, bridge_residual=bridge_residual),
        "HISTORY": build_history_block(db, organization_id, start_period=start_period),
        "FUNNEL": {
            "Actual": actual_funnel,
            "Forecast": forecast_funnel,
        },
        "COMMISSION": build_commission_book(db, organization_id),
        "COMMISSION_EXPENSE": build_commission_expense(db, organization_id),
        "RETENTION": build_retention_block(
            db, organization_id, as_of=as_of, start_period=start_period, end_period=end_period
        ),
        "RISK_POLICY": plan_risk_policy(db, organization_id),
        "MC_PRIORS": outlook_mc_priors(build_prior_history(db, organization_id, as_of=as_of)),
        "_sources": sources,
    }


RETENTION_TABLES: tuple[tuple[str, str], ...] = (
    ("Actual", "actual_mrr_waterfall"),
    ("Budget", "budget_mrr_waterfall"),
    ("Forecast", "forecast_mrr_waterfall"),
)


def build_retention_block(
    db: Session,
    organization_id: uuid.UUID,
    *,
    as_of: str,
    start_period: str,
    end_period: str,
) -> dict[str, dict[str, dict[str, float | None]]]:
    """Monthly NRR and GRR. Actual, Forecast, and Budget each use their own waterfall.

    Actual runs through ``as_of``, Forecast after it, Budget the whole range. A month whose
    movements are not loaded is absent.
    """
    out: dict[str, dict[str, dict[str, float | None]]] = {}
    for scenario, table in RETENTION_TABLES:
        by_period = _aggregate_mrr_by_period(_read_statement_table(db, organization_id, table))
        rows: dict[str, dict[str, float | None]] = {}
        for period in period_range(start_period, end_period):
            if (scenario == "Actual" and period > as_of) or (scenario == "Forecast" and period <= as_of):
                continue
            if period not in by_period:
                continue
            metrics = _normalize_mrr_metrics(by_period[period])
            rows[period] = {"nrr": metrics.get("nrr"), "grr": metrics.get("grr")}
        out[scenario] = rows
    return out


HISTORY_YEARS = 2
_HISTORY_ARR_KEYS = ("arr_bop", "arr_nb", "arr_exp", "arr_react", "arr_cont", "arr_churn", "arr_nn", "arr_eop", "grr", "nrr")


def marketing_department_cost(gl_opex: dict[str, dict[str, float]] | None) -> dict[str, float]:
    """Marketing department total by month. Keys are ``line|department|account``. Other departments stay out."""
    out: dict[str, float] = {}
    for period, row in (gl_opex or {}).items():
        total = 0.0
        found = False
        for key, amount in (row or {}).items():
            parts = str(key).split("|")
            if len(parts) >= 2 and parts[1].strip().lower() == "marketing":
                total += float(amount or 0)
                found = True
        if found:
            out[str(period)] = total
    return out


def build_history_block(
    db: Session,
    organization_id: uuid.UUID,
    *,
    start_period: str,
) -> dict[str, Any]:
    """Loaded actuals for the fiscal years before ``start_period`` (year-over-year views).

    Statements and GL program spend from the GL, ARR from the actual MRR waterfall (rates
    calculated from its movements), MQLs from the actual marketing pipeline and heads from the
    roster. A month with nothing loaded is left out so the page can flag it.
    """
    from app.services.reporting.board_workforce import history_heads

    start = to_period(start_period)
    first = f"{int(start[:4]) - HISTORY_YEARS:04d}{start[4:]}"
    last = prior_period(start)
    periods = period_range(first, last)
    actual = build_ts_data(
        db,
        organization_id,
        as_of=last,
        start_period=first,
        end_period=last,
        only=("Actual",),
    ).get("Actual") or {}

    mrr = actual_arr_by_period(db, organization_id)
    arr: dict[str, dict[str, float | None]] = {}
    for period in periods:
        if period not in mrr:
            continue
        metrics = _normalize_mrr_metrics(mrr[period])
        if metrics.get("arr_eop") is not None:
            arr[period] = {k: metrics.get(k) for k in _HISTORY_ARR_KEYS}

    return {
        "start_period": first,
        "end_period": last,
        "periods": periods,
        "is": actual.get("is") or {},
        "bs": actual.get("bs") or {},
        "cfs": actual.get("cfs") or {},
        "gl_programs": actual.get("gl_programs") or {},
        "gl_rollup": actual.get("gl_rollup") or {},
        "marketing_cost": marketing_department_cost(actual.get("gl_opex")),
        "arr": arr,
        "funnel": _scenario_funnel(db, organization_id, "Actual", first, last),
        "heads": history_heads(db, organization_id, periods),
    }


_FUNNEL_FIELDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("mqls", ("mqls",)),
    ("opportunities_created", ("opportunities_created",)),
    ("pipeline_arr_created", ("pipeline_arr_created",)),
    ("closed_won_arr", ("closed_won_arr", "expected_closed_won_arr")),
)


def _scenario_funnel(
    db: Session,
    organization_id: uuid.UUID,
    scenario: str,
    first: str,
    last: str,
    *,
    after: str | None = None,
) -> dict[str, dict[str, float]]:
    """Marketing funnel totals by month from the scenario's marketing pipeline table.

    Only fields present in the loaded rows are returned; nothing is filled in.
    """
    from app.services.dashboard.query_utils import fetch_scenario_rows

    out: dict[str, dict[str, float]] = {}
    for _scenario, period, _table, raw in fetch_scenario_rows(
        db,
        organization_id,
        scenario=scenario,
        suffix="marketing_pipeline",
        start_period=first,
        end_period=last,
        as_of_period=after or last,
    ):
        if after and period <= after:
            continue
        for dst, aliases in _FUNNEL_FIELDS:
            if all(raw.get(k) in (None, "") for k in aliases):
                continue
            bucket = out.setdefault(period, {})
            bucket[dst] = bucket.get(dst, 0.0) + float(value_any(raw, *aliases))
    return out


def _outlook_material_sources(
    *,
    ts_data: dict[str, Any],
    arr_waterfall: dict[str, Any] | None,
    as_of: str,
    organization_id: uuid.UUID,
) -> dict[str, Any]:
    """Attach `_sources` for Phase 2 cite-to-calc KPIs (exec / ARR / cash / P&L)."""
    from datetime import datetime, timezone

    from app.services.commentary.claim_verify import attach_sources_to_values

    actual = (ts_data or {}).get("Actual") or {}
    is_rows = actual.get("is") or {}
    bs_rows = actual.get("bs") or {}
    cfs_rows = actual.get("cfs") or {}
    period = as_of
    is_row = is_rows.get(period) or {}
    bs_row = bs_rows.get(period) or {}
    cfs_row = cfs_rows.get(period) or {}

    values: dict[str, Any] = {}
    for key, row, field in (
        (f"income_statement.revenue.{period}", is_row, "revenue"),
        (f"income_statement.ebitda.{period}", is_row, "ebitda"),
        (f"income_statement.gross_profit.{period}", is_row, "gross_profit"),
        (f"balance_sheet.cash.{period}", bs_row, "cash"),
        (f"cash_flow_statement.ending_cash.{period}", cfs_row, "ending_cash"),
    ):
        if isinstance(row, dict) and row.get(field) is not None:
            values[key] = row.get(field)
            values[field] = row.get(field)

    wf = arr_waterfall or {}
    ending = wf.get("Ending") or wf.get("ending")
    if isinstance(ending, list) and ending:
        values[f"arr_waterfall.ending_arr.{period}"] = ending[-1]
        values["ending_arr"] = ending[-1]
    # Net new = sum of movement components when present
    nn_parts = []
    for part in ("New Business", "Expansion", "Reactivation", "Contraction", "Churn"):
        series = wf.get(part)
        if isinstance(series, list) and series:
            nn_parts.append(series[-1])
    if nn_parts:
        nn = sum(float(x or 0) for x in nn_parts)
        values[f"arr_waterfall.net_new.{period}"] = nn
        values["net_new"] = nn
        values["net_new_arr"] = nn

    series_kinds = {str(k): "actual" for k in values}
    return attach_sources_to_values(
        values,
        period_label=period,
        org_id=str(organization_id),
        loaded_at=datetime.now(timezone.utc).isoformat(),
        is_final=False,
        series_kinds=series_kinds,
    )


def _enrich_is(row: dict[str, float | None]) -> None:
    """Display-only IS enrichments. Amounts come from the GL income statement."""
    rev = row.get("revenue")
    gp = row.get("gross_profit")
    if rev and gp is not None:
        row.setdefault("gm_pct", gp / rev)
    opex = (row.get("sm") or 0) + (row.get("rd") or 0) + (row.get("ga") or 0)
    if row.get("total_opex") is None and opex:
        row["total_opex"] = opex
    da = row.get("da") or 0.0
    interest = row.get("interest") or 0.0
    ebitda = row.get("ebitda")
    if row.get("op_income") is None and ebitda is not None:
        row["op_income"] = ebitda - da
    if row.get("pretax") is None and row.get("op_income") is not None:
        row["pretax"] = row["op_income"] - interest
    if row.get("tax") is None:
        pretax = row.get("pretax")
        net_income = row.get("net_income")
        if pretax is not None and net_income is not None:
            row["tax"] = pretax - net_income
        else:
            row["tax"] = 0.0


def _prior_period(period: str) -> str | None:
    year = int(period[:4])
    month = int(period[5:7])
    if month == 1:
        return f"{year - 1}-12"
    return f"{year}-{month - 1:02d}"


def _resolve_prior_bs(
    period: str,
    bs_data: dict[str, dict[str, float | None]],
    *,
    cross_scenario_bs: dict[str, dict[str, float | None]] | None = None,
    closed_through: str | None = None,
) -> dict[str, float | None] | None:
    """The balance sheet a month opens on. With ``closed_through``, a closed prior month is the
    ``cross_scenario_bs`` (Actual) month, as for a Forecast month opened on the close."""
    prior_period = _prior_period(period)
    if prior_period is None:
        return None
    if closed_through and prior_period <= closed_through and cross_scenario_bs and prior_period in cross_scenario_bs:
        return cross_scenario_bs[prior_period]
    if prior_period in bs_data:
        return bs_data[prior_period]
    if cross_scenario_bs and prior_period in cross_scenario_bs:
        return cross_scenario_bs[prior_period]
    return None


def _calculate_cfs_row(
    is_row: dict[str, float | None],
    bs_row: dict[str, float | None],
    prior_bs: dict[str, float | None] | None,
) -> dict[str, float | None]:
    """Indirect-method cash flow derived from income statement + balance sheet movement."""
    ni = is_row.get("net_income")
    da = is_row.get("da")
    sbc = is_row.get("sbc") or 0.0

    cfs: dict[str, float | None] = {
        "net_income": ni,
        "da": da,
        "sbc": sbc,
    }

    if prior_bs is not None:
        prior_ar, ar = prior_bs.get("ar"), bs_row.get("ar")
        if prior_ar is not None and ar is not None:
            cfs["chg_ar"] = prior_ar - ar

        prior_ap, ap = prior_bs.get("ap"), bs_row.get("ap")
        if prior_ap is not None and ap is not None:
            cfs["chg_ap"] = ap - prior_ap

        prior_dr, dr = prior_bs.get("dr"), bs_row.get("dr")
        if prior_dr is not None and dr is not None:
            cfs["chg_dr"] = dr - prior_dr

        prior_pre, pre = prior_bs.get("prepaids"), bs_row.get("prepaids")
        if prior_pre is not None and pre is not None:
            cfs["chg_prepaids"] = prior_pre - pre

        dc_keys = ("deferred_commissions_current", "deferred_commissions_noncurrent")
        if any(prior_bs.get(k) is not None or bs_row.get(k) is not None for k in dc_keys):
            cfs["chg_deferred_commissions"] = sum(prior_bs.get(k) or 0.0 for k in dc_keys) - sum(
                bs_row.get(k) or 0.0 for k in dc_keys
            )

        prior_ppe, ppe = prior_bs.get("ppe"), bs_row.get("ppe")
        if prior_ppe is not None and ppe is not None and da is not None:
            cfs["capex"] = prior_ppe - ppe - da
            cfs["cfi"] = cfs["capex"]

        prior_debt, debt = prior_bs.get("debt"), bs_row.get("debt")
        if prior_debt is not None and debt is not None:
            cfs["cff"] = debt - prior_debt

        prior_cash, cash = prior_bs.get("cash"), bs_row.get("cash")
        if prior_cash is not None:
            cfs["beginning_cash"] = prior_cash
        if cash is not None:
            cfs["ending_cash"] = cash
        if prior_cash is not None and cash is not None:
            cfs["net_change"] = cash - prior_cash

    if ni is not None:
        cfs["cfo"] = ni + (da or 0.0) + sbc + sum(
            cfs.get(key) or 0.0
            for key in ("chg_ar", "chg_ap", "chg_dr", "chg_prepaids", "chg_deferred_commissions")
        )

    if cfs.get("cfo") is not None:
        computed_net = cfs["cfo"] + (cfs.get("cfi") or 0.0) + (cfs.get("cff") or 0.0)
        cfs["net_change_computed"] = computed_net
        if cfs.get("net_change") is not None:
            cfs["cash_tie_variance"] = cfs["net_change"] - computed_net

    return cfs


def _enrich_cfs_row(row: dict[str, float | None]) -> None:
    """Board-facing aliases and tie-out fields for a loaded warehouse CFS row."""
    if row.get("cff") is None and row.get("debt") is not None:
        row["cff"] = row["debt"]
    if row.get("debt") is None and row.get("cff") is not None:
        row["debt"] = row["cff"]

    cfo = row.get("cfo")
    if cfo is not None:
        cfi = row.get("cfi") or 0.0
        cff = row.get("cff") or 0.0
        row["net_change_computed"] = cfo + cfi + cff
        nc = row.get("net_change")
        if nc is not None:
            row["cash_tie_variance"] = nc - row["net_change_computed"]


def _load_cfs_by_period(
    db: Session,
    organization_id: uuid.UUID,
    prefix: str,
) -> dict[str, dict[str, float | None]]:
    rows = _period_dict_from_field_specs(_gl_statement_rows(db, organization_id, prefix)[1], CFS_FIELD_SPECS)
    for row in rows.values():
        _enrich_cfs_row(row)
    return rows


def build_cfs_from_statements(
    periods: list[str],
    is_data: dict[str, dict[str, float | None]],
    bs_data: dict[str, dict[str, float | None]],
    *,
    cross_scenario_bs: dict[str, dict[str, float | None]] | None = None,
    closed_through: str | None = None,
) -> dict[str, dict[str, float | None]]:
    """Build cash flow rows from IS + BS when no loaded CFS row exists for a period."""
    out: dict[str, dict[str, float | None]] = {}
    for period in periods:
        is_row = is_data.get(period, {})
        bs_row = bs_data.get(period, {})
        if not is_row and not bs_row:
            continue
        prior_bs = _resolve_prior_bs(period, bs_data, cross_scenario_bs=cross_scenario_bs, closed_through=closed_through)
        out[period] = _calculate_cfs_row(is_row, bs_row, prior_bs)
    return out


def build_cfs_for_scenario(
    db: Session,
    organization_id: uuid.UUID,
    prefix: str,
    periods: list[str],
    is_data: dict[str, dict[str, float | None]],
    bs_data: dict[str, dict[str, float | None]],
    *,
    cross_scenario_bs: dict[str, dict[str, float | None]] | None = None,
    closed_through: str | None = None,
) -> dict[str, dict[str, float | None]]:
    """Prefer loaded *_cash_flow_statement rows; fall back to IS+BS derivation."""
    loaded = _load_cfs_by_period(db, organization_id, prefix)
    computed = build_cfs_from_statements(
        periods,
        is_data,
        bs_data,
        cross_scenario_bs=cross_scenario_bs,
        closed_through=closed_through,
    )
    out: dict[str, dict[str, float | None]] = {}
    for period in periods:
        if loaded.get(period):
            out[period] = loaded[period]
        else:
            out[period] = computed.get(period, {})
    return out


def _normalize_bs_display(row: dict[str, float | None]) -> None:
    """Board-facing aliases only — no derived balance sheet amounts."""
    if row.get("prepaids") is None and row.get("prepaids_and_other_current_assets") is not None:
        row["prepaids"] = row["prepaids_and_other_current_assets"]
    if row.get("prepaids_and_other_current_assets") is None and row.get("prepaids") is not None:
        row["prepaids_and_other_current_assets"] = row["prepaids"]
    if row.get("ppe") is None and row.get("property_and_equipment_net") is not None:
        row["ppe"] = row["property_and_equipment_net"]
    if row.get("property_and_equipment_net") is None and row.get("ppe") is not None:
        row["property_and_equipment_net"] = row["ppe"]
    if row.get("deferred_rev") is None and row.get("dr") is not None:
        row["deferred_rev"] = row["dr"]
    if row.get("total_le") is None:
        total_liab = row.get("total_liabilities")
        equity = row.get("equity")
        if total_liab is not None and equity is not None:
            row["total_le"] = total_liab + equity


def build_ts_data(
    db: Session,
    organization_id: uuid.UUID,
    *,
    as_of: str,
    start_period: str,
    end_period: str,
    only: tuple[str, ...] = ("Actual", "Forecast", "Budget"),
) -> dict[str, Any]:
    """Board Platform 3-Statement tab shape (TS_DATA)."""
    scenarios: dict[str, Any] = {}
    usage = build_vendor_usage_payload(db, organization_id)
    activity = load_activity_rows(db, organization_id)
    commentary_feeds = load_commentary_feeds(db, organization_id)
    commissions = load_commission_inputs(db, organization_id)
    actual_bs_data = _period_dict_from_field_specs(_gl_statement_rows(db, organization_id, "actual")[0], BS_FIELD_SPECS)
    for row in actual_bs_data.values():
        _normalize_bs_display(row)

    for scenario, prefix in (("Actual", "actual"), ("Forecast", "forecast"), ("Budget", "budget")):
        if scenario not in only:
            continue
        bs_rows = _gl_statement_rows(db, organization_id, prefix)[0]

        pl_rows = fetch_gl_pl_rows(db, organization_id, GL_VERSION_BY_SCENARIO[prefix])
        is_data = build_income_statement_rows(pl_rows)
        for period, row in is_data.items():
            _enrich_is(row)
        opex_detail = build_opex_detail_rows(pl_rows)
        cogs_detail = build_cogs_detail_rows(pl_rows)
        account_numbers = build_account_number_rows(pl_rows)
        expense_types = build_expense_type_rows(pl_rows)
        programs = build_marketing_program_rows(pl_rows)
        rollup = trees_by_period(pl_rows, department_aliases=OPEX_LINE_BY_DEPARTMENT)
        scenario_usage = (usage.get("scenarios") or {}).get(scenario) or {}
        scenario_activity = activity.get(scenario) or {}
        scenario_commissions = commissions.get(scenario) or {}
        bridges = compensation_bridges_by_period(db, organization_id, list(rollup)) if scenario == "Actual" else {}
        scenario_feeds = commentary_feeds.get(scenario) or {}
        for period, tree in rollup.items():
            attach_usage_measures(tree, scenario_usage.get(period) or [])
            attach_account_activity(
                tree,
                implementation_rows=rows_for_period(scenario_activity.get("implementation") or [], period),
                recurring_rows=rows_for_period(scenario_activity.get("recurring") or [], period),
            )
            attach_compensation_bridge(tree, bridges.get(period) or [])
            attach_commission_payouts(
                tree,
                payout_rows=rows_for_period(scenario_commissions.get("payouts") or [], period),
                roster_rows=scenario_commissions.get("roster") or [],
            )
            period_feeds = feeds_for_period(scenario_feeds, period)
            attach_commentary_feeds(
                tree,
                payroll_rows=period_feeds["payroll"],
                prior_payroll_rows=period_feeds["prior_payroll"],
                recognition_rows=period_feeds["recognition"],
                prior_recognition_rows=period_feeds["prior_recognition"],
                prepaid_rows=period_feeds["prepaid"],
            )

        bs_data = _period_dict_from_field_specs(bs_rows, BS_FIELD_SPECS)
        for period, row in bs_data.items():
            _normalize_bs_display(row)

        periods = sorted(
            {
                p
                for p in period_range(start_period, end_period)
                if p in is_data or p in bs_data
            }
        )
        if not periods:
            continue

        cross_bs = actual_bs_data if scenario in ("Forecast", "Budget") else None
        cfs_data = build_cfs_for_scenario(
            db,
            organization_id,
            prefix,
            periods,
            is_data,
            bs_data,
            cross_scenario_bs=cross_bs,
            closed_through=as_of if scenario == "Forecast" else None,
        )

        scenarios[scenario] = {
            "periods": periods,
            "is": {p: is_data.get(p, {}) for p in periods},
            "bs": {p: bs_data.get(p, {}) for p in periods},
            "cfs": {p: cfs_data.get(p, {}) for p in periods},
            "gl_opex": {p: opex_detail.get(p, {}) for p in periods},
            "gl_cogs": {p: cogs_detail.get(p, {}) for p in periods},
            "gl_account_numbers": {p: account_numbers.get(p, {}) for p in periods},
            "gl_expense_types": {p: expense_types.get(p, {}) for p in periods},
            "gl_programs": {p: programs.get(p, {}) for p in periods},
            "gl_rollup": {
                p: rollup.get(p) or {"period": p, "controls": {}, "lines": [], "totals": {}}
                for p in periods
            },
        }
    return scenarios


def build_forecast_engine_src(
    db: Session,
    organization_id: uuid.UUID,
    *,
    as_of: str,
) -> dict[str, Any]:
    """SRC for the Forecast Engine: actuals, plus CRM deals (opp_pipeline) and the pipeline book when loaded."""
    actuals: dict[str, dict[str, float | None]] = {}
    bs_rows = _gl_statement_rows(db, organization_id, "actual")[0]
    mrr_by_period = actual_arr_by_period(db, organization_id)

    is_by_period = gl_income_statement_by_period(db, organization_id, "actual")
    for period, is_row in is_by_period.items():
        _enrich_is(is_row)
    bs_by_period = _period_dict_from_field_specs(bs_rows, BS_FIELD_SPECS)
    for period, bs_row in bs_by_period.items():
        _normalize_bs_display(bs_row)
    cfs_by_period = build_cfs_for_scenario(
        db,
        organization_id,
        "actual",
        sorted(is_by_period.keys()),
        is_by_period,
        bs_by_period,
    )
    for period in sorted(set(is_by_period) | set(bs_by_period) | set(cfs_by_period) | set(mrr_by_period)):
        if period > as_of:
            continue
        row: dict[str, float | None] = {}
        row.update(is_by_period.get(period, {}))
        row.update(bs_by_period.get(period, {}))
        row.update(cfs_by_period.get(period, {}))
        _merge_mrr_into_row(row, _normalize_mrr_metrics(mrr_by_period.get(period, {})))
        if row:
            actuals[period] = row
    src: dict[str, Any] = {"actuals": actuals}
    opp_pipeline = build_opp_pipeline(db, organization_id, as_of=as_of)
    if opp_pipeline:
        src["opp_pipeline"] = opp_pipeline
        src["gtm"] = {"avg_acv": closed_new_business_acv(opp_pipeline, as_of=as_of)}
    pipeline_book = build_pipeline_book(db, organization_id, as_of=as_of)
    if pipeline_book:
        src["pipeline_book"] = pipeline_book
    implementation_fees = build_implementation_fees(db, organization_id)
    if implementation_fees:
        src["implementation_fees"] = implementation_fees
    return src


OUTLOOK_API_BUILD = "light-v2"


def build_outlook_api_payload(
    db: Session,
    organization_id: uuid.UUID,
    *,
    as_of_period: str | None = None,
    compile: bool = False,
) -> dict[str, Any]:
    """Outlook payload for board + forecast — no export/reporting bundle.

    Schedule compile is opt-in (``compile=True`` / Table Update). Refresh and
    cache rebuilds read already-written warehouse tables so first paint stays fast.
    """
    from app.models.organization import Organization
    from app.services.budget_version_service import budget_compare_choices, get_active_budget_version
    from app.services.forecast_version_service import (
        forecast_compare_choices,
        get_active_forecast_version,
        reporting_forecast_version_id,
    )
    from app.services.reporting.board_modules_payload import build_board_modules_payload

    org = db.get(Organization, organization_id)
    if org is None:
        raise ValueError("Organization not found")
    ensure_org_reporting_defaults(db, org)
    as_of, start_period, end_period, close_periods, org_close = review_reporting_window(
        db, org, as_of_period=as_of_period
    )
    compiled: dict[str, Any] = {"bookings": None, "deferred": None, "wrote": False}
    if compile:
        from app.services.close_context.freeze_blob_service import enqueue_close_hydrate
        from app.services.warehouse.compile_schedules import compile_close_month

        compiled = compile_close_month(db, organization_id, as_of)
        # Table Update: hydrate freeze + MD&A artifacts in the background.
        enqueue_close_hydrate(db, organization_id, as_of_period=as_of)

    active = get_active_forecast_version(db, org)
    budget = get_active_budget_version(db, org)
    outlook = build_unified_outlook_payload(
        db,
        organization_id,
        as_of=as_of,
        start_period=start_period,
        end_period=end_period,
    )

    board_modules = build_board_modules_payload(
        db,
        organization_id,
        as_of_period=as_of,
        start_period=start_period,
        end_period=end_period,
    )
    from app.services.reporting.statement_commentary import build_statement_commentary

    workforce = board_modules.get("WORKFORCE") if isinstance(board_modules.get("WORKFORCE"), dict) else {}
    try:
        commentary = build_statement_commentary(
            close=as_of,
            ts=outlook.get("TS_DATA"),
            history=outlook.get("HISTORY"),
            labor_bridges=workforce.get("labor_bridges"),
        )
    except Exception:
        logging.getLogger(__name__).exception("statement commentary skipped for %s", as_of)
        commentary = None
    if commentary:
        try:
            from app.services.commentary.comparison_sources import attach_comparison_sources

            attach_comparison_sources(
                commentary,
                ts=outlook.get("TS_DATA"),
                history=outlook.get("HISTORY"),
                workforce=workforce,
                waterfalls={
                    "Actual": actual_arr_by_period(db, organization_id),
                    "Budget": _aggregate_mrr_by_period(
                        _read_statement_table(db, organization_id, "budget_mrr_waterfall")
                    ),
                    "Forecast": _aggregate_mrr_by_period(
                        _read_statement_table(db, organization_id, "forecast_mrr_waterfall")
                    ),
                },
                db=db,
                organization_id=organization_id,
            )
        except Exception:
            logging.getLogger(__name__).exception("comparison sources skipped for %s", as_of)

    ts = outlook.get("TS_DATA") if isinstance(outlook.get("TS_DATA"), dict) else {}
    open_periods = [p for p in (close_periods or []) if p > as_of] or [
        p for p in period_range(as_of, end_period) if p > as_of
    ]
    forecast_periods = set((ts.get("Forecast") or {}).get("periods") or [])
    budget_periods = set((ts.get("Budget") or {}).get("periods") or [])
    planning_gaps = {
        "forecast_missing_open_months": [p for p in open_periods if p not in forecast_periods],
        "budget_missing_review_months": [
            p for p in period_range(start_period, end_period) if p not in budget_periods
        ],
        "active_forecast_version": bool(active),
    }

    from app.services.warehouse.close_insight_packs import load_insight_packs_by_period
    from app.services.warehouse.compile_customer_grain import history_status_by_period
    from app.services.warehouse.compile_flux_events import flux_status_by_period
    from app.services.warehouse.compile_schedules import (
        bookings_status_by_period,
        deferred_status_by_period,
    )

    actual_periods = list((ts.get("Actual") or {}).get("periods") or []) or period_range(start_period, as_of)
    close_insights = load_insight_packs_by_period(db, organization_id, actual_periods)
    if compiled.get("insights") and as_of not in close_insights:
        close_insights[as_of] = compiled["insights"]
    customer_arr_history = history_status_by_period(db, organization_id, actual_periods)
    close_flux_events = flux_status_by_period(db, organization_id, actual_periods)
    # Soft refresh must surface last compiled schedule status (same as grain/flux).
    bookings_by_period = bookings_status_by_period(db, organization_id, actual_periods)
    deferred_by_period = deferred_status_by_period(db, organization_id, actual_periods)
    if compiled.get("bookings") is not None:
        bookings_by_period[as_of] = float(compiled["bookings"])
    if compiled.get("deferred"):
        deferred_by_period[as_of] = compiled["deferred"]

    return {
        "meta": {
            "organization_id": str(organization_id),
            "organization_name": org.name,
            "close_month": as_of,
            "org_close_month": org_close,
            "close_periods": close_periods,
            "start_period": start_period,
            "end_period": end_period,
            "fiscal_year_end_month": int(org.fiscal_year_end_month or 12),
            "active_forecast_version_id": str(active.id) if active else None,
            "active_forecast_version_name": active.version_name if active else None,
            "reporting_forecast_version_id": reporting_forecast_version_id(db, org),
            "active_budget_version_id": str(budget.id) if budget else None,
            "active_budget_version_name": budget.version_name if budget else None,
            "forecast_compare": forecast_compare_choices(db, org),
            "budget_compare": budget_compare_choices(db, org),
            "outlook_build": OUTLOOK_API_BUILD,
            "planning_gaps": planning_gaps,
        },
        **outlook,
        **board_modules,
        "COMMENTARY": commentary,
        "BOOKINGS": bookings_by_period,
        "DEFERRED_REVENUE": deferred_by_period,
        "CLOSE_INSIGHTS": close_insights,
        "CUSTOMER_ARR_HISTORY": customer_arr_history,
        "CLOSE_FLUX_EVENTS": close_flux_events,
    }


def build_shared_reporting_payload(
    db: Session,
    organization_id: uuid.UUID,
    *,
    block_on_validation: bool = True,
    include_reporting_bundle: bool = True,
    as_of_period: str | None = None,
) -> dict[str, Any]:
    from app.models.organization import Organization
    from app.services.reporting.export.schemas import ExportValidationSummary

    org = db.get(Organization, organization_id)
    if org is None:
        raise ValueError("Organization not found")
    ensure_org_reporting_defaults(db, org)
    as_of, start_period, end_period, close_periods, org_close = review_reporting_window(
        db, org, as_of_period=as_of_period
    )

    bundle = None
    if include_reporting_bundle or block_on_validation:
        token = bind_as_of_period(as_of)
        try:
            bundle = collect_reporting_bundle(
                db,
                organization_id,
                scenario="Combined",
                start_period=start_period,
                end_period=end_period,
                as_of_period=as_of,
            )
        finally:
            reset_as_of_period(token)

        if block_on_validation:
            raise_if_validation_blocked(bundle.validation, action="Reporting payload")

    from app.services.budget_version_service import budget_compare_choices, get_active_budget_version
    from app.services.forecast_version_service import (
        forecast_compare_choices,
        get_active_forecast_version,
        reporting_forecast_version_id,
    )

    active = get_active_forecast_version(db, org)
    budget = get_active_budget_version(db, org)
    outlook = build_unified_outlook_payload(
        db,
        organization_id,
        as_of=as_of,
        start_period=start_period,
        end_period=end_period,
    )

    return {
        "meta": {
            "organization_id": str(organization_id),
            "organization_name": org.name,
            "close_month": as_of,
            "org_close_month": org_close,
            "close_periods": close_periods,
            "start_period": start_period,
            "end_period": end_period,
            "fiscal_year_end_month": int(org.fiscal_year_end_month or 12),
            "active_forecast_version_id": str(active.id) if active else None,
            "active_forecast_version_name": active.version_name if active else None,
            "reporting_forecast_version_id": reporting_forecast_version_id(db, org),
            "active_budget_version_id": str(budget.id) if budget else None,
            "active_budget_version_name": budget.version_name if budget else None,
            "forecast_compare": forecast_compare_choices(db, org),
            "budget_compare": budget_compare_choices(db, org),
        },
        **outlook,
        "validation": (
            bundle.validation.model_dump(mode="json")
            if bundle is not None
            else ExportValidationSummary(status="pass").model_dump(mode="json")
        ),
    }


# ---------------------------------------------------------------------------
# Production FE ↔ Board single-source guard (TS_DATA.Actual vs SRC.actuals)
# ---------------------------------------------------------------------------
# Board Platform hydrates TS_DATA; Forecast Engine hydrates SRC.actuals. Both
# come from build_unified_outlook_payload → same warehouse tables. This guard
# fails if the two shapes diverge for the same org/period on that shared path.
# Demo HTML seeds are intentionally out of scope — do not reseed demos.

# (field, TS statement bucket, SRC key) — aliases already normalized in builders.
TS_SRC_ACTUALS_ALIGN_FIELDS: tuple[tuple[str, str, str], ...] = (
    ("revenue", "is", "revenue"),
    ("cogs", "is", "cogs"),
    ("gross_profit", "is", "gross_profit"),
    ("sm", "is", "sm"),
    ("rd", "is", "rd"),
    ("ga", "is", "ga"),
    ("ebitda", "is", "ebitda"),
    ("da", "is", "da"),
    ("net_income", "is", "net_income"),
    ("cash", "bs", "cash"),
    ("ar", "bs", "ar"),
    ("ap", "bs", "ap"),
    ("deferred_rev", "bs", "deferred_rev"),
    ("beginning_cash", "cfs", "beginning_cash"),
    ("ending_cash", "cfs", "ending_cash"),
    ("cfo", "cfs", "cfo"),
    ("net_change", "cfs", "net_change"),
)

# Product closed-actuals bar — same as claim_verify TOL_ACTUALS.
OUTLOOK_TS_SRC_MONEY_TOLERANCE = Decimal("1.00")


def _as_decimal(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return value if isinstance(value, Decimal) else Decimal(str(value))
    except Exception:
        return None


def diff_outlook_ts_src_actuals(
    ts_data: dict[str, Any] | None,
    src: dict[str, Any] | None,
    *,
    as_of: str | None = None,
    money_tolerance: Decimal = OUTLOOK_TS_SRC_MONEY_TOLERANCE,
) -> list[dict[str, Any]]:
    """Compare Board TS_DATA.Actual vs FE SRC.actuals for shared production fields.

    Returns a list of divergence records (empty = aligned within tolerance).
    """
    if money_tolerance > OUTLOOK_TS_SRC_MONEY_TOLERANCE:
        raise ValueError(
            f"money_tolerance cannot exceed {OUTLOOK_TS_SRC_MONEY_TOLERANCE} (product $1 bar)"
        )
    actual = (ts_data or {}).get("Actual") or {}
    src_actuals = (src or {}).get("actuals") or {}
    if not isinstance(actual, dict) or not isinstance(src_actuals, dict):
        return [
            {
                "period": as_of,
                "field": "_shape",
                "ts": None,
                "src": None,
                "delta": None,
                "reason": "missing_ts_or_src_shape",
            }
        ]

    periods = sorted(
        p
        for p in set(src_actuals.keys())
        | set((actual.get("is") or {}).keys())
        | set((actual.get("bs") or {}).keys())
        | set((actual.get("cfs") or {}).keys())
        if isinstance(p, str) and (as_of is None or p <= as_of)
    )
    diffs: list[dict[str, Any]] = []
    for period in periods:
        src_row = src_actuals.get(period) or {}
        if not isinstance(src_row, dict):
            continue
        for field, stmt, src_key in TS_SRC_ACTUALS_ALIGN_FIELDS:
            ts_bucket = actual.get(stmt) or {}
            ts_row = ts_bucket.get(period) if isinstance(ts_bucket, dict) else None
            ts_val = _as_decimal((ts_row or {}).get(field) if isinstance(ts_row, dict) else None)
            src_val = _as_decimal(src_row.get(src_key))
            # deferred_rev / dr alias on SRC
            if src_val is None and src_key == "deferred_rev":
                src_val = _as_decimal(src_row.get("dr"))
            if ts_val is None and src_val is None:
                continue
            if ts_val is None or src_val is None:
                diffs.append(
                    {
                        "period": period,
                        "field": field,
                        "ts": str(ts_val) if ts_val is not None else None,
                        "src": str(src_val) if src_val is not None else None,
                        "delta": None,
                        "reason": "one_side_missing",
                    }
                )
                continue
            delta = abs(ts_val - src_val)
            if delta > money_tolerance:
                diffs.append(
                    {
                        "period": period,
                        "field": field,
                        "ts": str(ts_val),
                        "src": str(src_val),
                        "delta": str(delta),
                        "reason": "significant_miss",
                    }
                )
    return diffs


def assert_outlook_ts_src_actuals_aligned(
    payload: dict[str, Any],
    *,
    as_of: str | None = None,
    money_tolerance: Decimal = OUTLOOK_TS_SRC_MONEY_TOLERANCE,
) -> None:
    """Raise ValueError if unified outlook TS_DATA vs SRC.actuals diverge > $1."""
    close = as_of or str((payload.get("meta") or {}).get("close_month") or "") or None
    diffs = diff_outlook_ts_src_actuals(
        payload.get("TS_DATA"),
        payload.get("SRC"),
        as_of=close,
        money_tolerance=money_tolerance,
    )
    if diffs:
        sample = "; ".join(
            f"{d['period']}.{d['field']} Δ={d.get('delta') or d.get('reason')}"
            for d in diffs[:8]
        )
        raise ValueError(
            f"Production outlook TS_DATA.Actual vs SRC.actuals diverge "
            f"({len(diffs)} field(s) beyond ${money_tolerance}): {sample}"
        )
