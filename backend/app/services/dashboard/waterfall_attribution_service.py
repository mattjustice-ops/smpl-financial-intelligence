"""Normalized attribution views for expandable waterfalls."""

from __future__ import annotations

import uuid
from decimal import Decimal

from sqlalchemy.orm import Session

from app.services.dashboard.query_utils import fetch_scenario_rows, scenario_periods, str_any, value_any
from app.services.dashboard.schemas import WaterfallAttributionRow
from app.services.mrr.bucket_columns import (
    CLOSED_WON_NEW_BUSINESS,
    CUSTOMER_SUCCESS_BEGINNING,
    CUSTOMER_SUCCESS_BEGINNING_COLUMN,
    CUSTOMER_SUCCESS_LINES,
    NEW_BUSINESS_LINES,
    NEW_BUSINESS_TOTAL_COLUMN,
    has_bucket_columns,
)
from app.services.reporting.pipeline_deals import BOOK_FIELDS, BOOKING_TYPES


def _bucket_metrics(raw: dict) -> dict[str, Decimal]:
    """New Business = its sub-lines; expansion, contraction, churn and reactivation are Customer Success only."""
    metrics = {
        "beginning": value_any(raw, "beginning_arr"),
        "new_business": value_any(raw, NEW_BUSINESS_TOTAL_COLUMN),
    }
    for waterfall_type, column, sign, _label in NEW_BUSINESS_LINES:
        metrics[waterfall_type] = sign * abs(value_any(raw, column))
    for waterfall_type, column, sign in CUSTOMER_SUCCESS_LINES:
        metrics[waterfall_type] = sign * abs(value_any(raw, column))
    metrics["ending"] = value_any(raw, "ending_arr")
    metrics[CUSTOMER_SUCCESS_BEGINNING] = value_any(raw, CUSTOMER_SUCCESS_BEGINNING_COLUMN)
    metrics[CLOSED_WON_NEW_BUSINESS] = value_any(raw, "new_business_arr")
    return metrics


def arr_waterfall_attribution_view(db: Session, organization_id: uuid.UUID, **params) -> list[WaterfallAttributionRow]:
    rows: list[WaterfallAttributionRow] = []
    for scenario, period, table_name, raw in fetch_scenario_rows(db, organization_id, suffix="mrr_waterfall", fallback="mrr_waterfall", **params):
        if has_bucket_columns(raw):
            metrics = _bucket_metrics(raw)
        else:
            metrics = _movement_metrics(raw)
        for waterfall_type, amount in metrics.items():
            if amount == 0 and waterfall_type not in {"beginning", "ending", CUSTOMER_SUCCESS_BEGINNING, CLOSED_WON_NEW_BUSINESS}:
                continue
            rows.append(
                WaterfallAttributionRow(
                    organization_id=str(organization_id),
                    scenario=scenario,
                    period=period,
                    waterfall_type=waterfall_type,
                    customer_id=str_any(raw, "customer_id"),
                    customer_name=str_any(raw, "customer_name"),
                    segment=str_any(raw, "segment"),
                    arr_impact=amount,
                    mrr_impact=amount / Decimal("12"),
                    amount=amount,
                    source_table=table_name,
                    raw={k: str(v) for k, v in raw.items() if v is not None},
                )
            )
    return rows


def _movement_metrics(raw: dict) -> dict[str, Decimal]:
    """Files without customer buckets: the movement columns, on all customers."""
    return {
        "beginning": value_any(raw, "beginning_arr", "beginning_mrr") * (Decimal("12") if raw.get("beginning_arr") in (None, "") else Decimal("1")),
        "new_business": value_any(raw, "new_business_arr", "new_mrr") * (Decimal("12") if raw.get("new_business_arr") in (None, "") else Decimal("1")),
        "expansion": value_any(raw, "expansion_arr", "expansion_mrr") * (Decimal("12") if raw.get("expansion_arr") in (None, "") else Decimal("1")),
        "contraction": -abs(value_any(raw, "contraction_arr", "contraction_mrr") * (Decimal("12") if raw.get("contraction_arr") in (None, "") else Decimal("1"))),
        "churn": -abs(value_any(raw, "churn_arr", "churn_mrr") * (Decimal("12") if raw.get("churn_arr") in (None, "") else Decimal("1"))),
        "reactivation": value_any(raw, "reactivation_arr", "reactivation_mrr") * (Decimal("12") if raw.get("reactivation_arr") in (None, "") else Decimal("1")),
        "ending": value_any(raw, "ending_arr", "ending_mrr") * (Decimal("12") if raw.get("ending_arr") in (None, "") else Decimal("1")),
    }


def pipeline_waterfall_attribution_view(db: Session, organization_id: uuid.UUID, **params) -> list[WaterfallAttributionRow]:
    rows: list[WaterfallAttributionRow] = []
    explicit_keys: set[tuple[str, str, str | None]] = set()
    explicit_periods: set[tuple[str, str]] = set()
    for scenario, period, table_name, raw in fetch_scenario_rows(db, organization_id, suffix="pipeline_waterfall", fallback=None, **params):
        opportunity_type = str_any(raw, "opportunity_type")
        if opportunity_type is not None and opportunity_type not in BOOKING_TYPES:
            continue
        channel = str_any(raw, "marketing_channel")
        explicit_keys.add((scenario, period, channel))
        explicit_periods.add((scenario, period))
        metrics = {
            "beginning_pipeline": value_any(raw, *BOOK_FIELDS["begin"]),
            "pipeline_created": value_any(raw, *BOOK_FIELDS["created"]),
            "closed_won": -abs(value_any(raw, "closed_won_arr", "expected_closed_won_arr")),
            "closed_lost": -abs(value_any(raw, *BOOK_FIELDS["lost"])),
            "slipped_pipeline": -abs(value_any(raw, *BOOK_FIELDS["slipped"])),
            "ending_pipeline": value_any(raw, *BOOK_FIELDS["end"]),
        }
        for waterfall_type, amount in metrics.items():
            rows.append(
                WaterfallAttributionRow(
                    organization_id=str(organization_id),
                    scenario=scenario,
                    period=period,
                    waterfall_type=waterfall_type,
                    marketing_channel=channel,
                    amount=amount,
                    arr_impact=amount,
                    source_table=table_name,
                    raw={k: str(v) for k, v in raw.items() if v is not None},
                )
            )

    fallback_rows = sorted(
        fetch_scenario_rows(db, organization_id, suffix="marketing_pipeline", **params),
        key=lambda item: (item[0], str_any(item[3], "marketing_channel") or "", item[1]),
    )
    for scenario, period, table_name, raw in fallback_rows:
        channel = str_any(raw, "marketing_channel")
        if (scenario, period) in explicit_periods:
            continue
        if (scenario, period, channel) in explicit_keys:
            continue
        pipeline_created = value_any(raw, "pipeline_arr_created")
        closed_won = value_any(raw, "closed_won_arr", "expected_closed_won_arr")
        closed_lost = value_any(raw, "closed_lost_arr")
        slipped = value_any(raw, "slipped_pipeline_arr")
        beginning = value_any(raw, "beginning_pipeline_arr")
        ending = value_any(raw, "ending_pipeline_arr")
        for waterfall_type, amount in {
            "beginning_pipeline": beginning,
            "pipeline_created": pipeline_created,
            "closed_won": -abs(closed_won),
            "closed_lost": -abs(closed_lost),
            "slipped_pipeline": -abs(slipped),
            "ending_pipeline": ending,
        }.items():
            rows.append(
                WaterfallAttributionRow(
                    organization_id=str(organization_id),
                    scenario=scenario,
                    period=period,
                    waterfall_type=waterfall_type,
                    marketing_channel=channel,
                    amount=amount,
                    arr_impact=amount,
                    source_table=table_name,
                    raw={k: str(v) for k, v in raw.items() if v is not None},
                )
            )
    return rows


def deferred_revenue_attribution_view(db: Session, organization_id: uuid.UUID, **params) -> list[WaterfallAttributionRow]:
    rows: list[WaterfallAttributionRow] = []
    deferred_rows = fetch_scenario_rows(db, organization_id, suffix="deferred_revenue_waterfall", **params)
    for scenario, period, table_name, raw in deferred_rows:
        revenue_recognized = value_any(raw, "revenue_recognized")
        deferred_revenue_recognized = value_any(raw, "deferred_revenue_recognized", "revenue_recognized")
        for waterfall_type, amount in {
            "beginning_deferred_revenue": value_any(raw, "beginning_deferred_revenue"),
            "new_billings": value_any(raw, "new_billings", "billings"),
            "revenue_recognized": -abs(revenue_recognized),
            "deferred_revenue_recognized": deferred_revenue_recognized,
            "ending_deferred_revenue": value_any(raw, "ending_deferred_revenue"),
        }.items():
            rows.append(
                WaterfallAttributionRow(
                    organization_id=str(organization_id),
                    scenario=scenario,
                    period=period,
                    waterfall_type=waterfall_type,
                    customer_id=str_any(raw, "customer_id"),
                    customer_name=str_any(raw, "customer_name"),
                    amount=amount,
                    revenue_impact=amount if waterfall_type == "deferred_revenue_recognized" else Decimal("0"),
                    source_table=table_name,
                    raw={k: str(v) for k, v in raw.items() if v is not None},
                )
            )

    # GAAP revenue-by-source rows are applied on summarized waterfall rows via
    # gaap_revenue_forecast_service (MRR carry-forward for forecast months).
    return rows


# Waterfall row name for each GL walk line, and its sign as cash.
CASH_WALK_TYPES: tuple[tuple[str, str, int], ...] = (
    ("beginning_cash", "beginning_cash", 1),
    ("cash_collections", "collections", 1),
    ("payroll_cash_out", "payroll", -1),
    ("commission_cash_out", "commission", -1),
    ("vendor_cash_out", "vendor", -1),
    ("tax_cash_out", "tax", -1),
    ("interest_cash_out", "interest", -1),
    ("other_operating_cash_out", "other_operating", -1),
    ("capex", "capex", -1),
    ("financing", "financing", 1),
    ("ending_cash", "ending_cash", 1),
)


def cash_flow_attribution_view(db: Session, organization_id: uuid.UUID, **params) -> list[WaterfallAttributionRow]:
    """The GL cash walk as waterfall rows. A walk line is cash out when positive, so a tax benefit adds cash."""
    from app.services.reporting.cash_walk_gl import gl_cash_walk

    wanted = set(
        scenario_periods(
            params["scenario"],
            params["start_period"],
            params["end_period"],
            as_of_period=params.get("as_of_period"),
        )
    )
    rows: list[WaterfallAttributionRow] = []
    for scenario in sorted({item[0] for item in wanted}):
        for period, walk in gl_cash_walk(db, organization_id, scenario).items():
            if (scenario, period) not in wanted:
                continue
            for waterfall_type, line, sign in CASH_WALK_TYPES:
                amount = sign * Decimal(str(walk[line]))
                rows.append(
                    WaterfallAttributionRow(
                        organization_id=str(organization_id),
                        scenario=scenario,
                        period=period,
                        waterfall_type=waterfall_type,
                        amount=amount,
                        cash_impact=amount,
                        source_table="gl_actuals",
                        raw={k: str(v) for k, v in walk.items()},
                    )
                )
    return rows
