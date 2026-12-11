"""Collect reporting bundle from existing dashboard and statement services."""

from __future__ import annotations

import calendar
import logging
import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.services.commentary.llm_factory import build_commentary_llm_client
from app.services.company_profile import load_company_profile
from app.services.commentary.service import generate_commentary
from app.services.dashboard.executive_service import executive_flow
from app.services.dashboard.pipeline_opportunity_drilldown_service import pipeline_drilldown
from app.services.dashboard.query_utils import decimal_value, fetch_table_rows, table_exists, value_any
from app.services.financial_statements.financial_statement_service import SummaryResponse, summary
from app.services.organizations import get_organization_or_404
from app.services.dashboard.opportunity_attribution_service import opportunity_attribution
from app.services.reporting.export.commentary_engine import generate_mda_commentary
from app.services.reporting.export.commentary_metrics import build_commentary_fields_for_export
from app.services.reporting.export.multi_scenario import (
    assess_data_gaps,
    collect_comparison_financial_statements,
    collect_comparison_waterfalls,
    collect_marketing_channel_comparison,
    collect_marketing_comparison,
)
from app.services.reporting.export.schemas import (
    CommentaryField,
    ExportValidationSummary,
    GlDetailRow,
    HeadcountRow,
    ReportingBundle,
)
from app.services.reporting.export.validation_precheck import run_export_validation_bundle
from app.services.reporting.as_of_period import infer_as_of_period
from app.services.reporting.period_utils import to_period

logger = logging.getLogger(__name__)


def _resolve_close_period(
    db: Session,
    organization_id: uuid.UUID,
    as_of_period: str | None,
    end_period: str,
) -> str:
    """Close month, never later than the last month that has Actual rows.

    Callers routinely pass the reporting window's end (December) as the as-of
    month. Unclamped, every Actual-vs-Budget variance for the still-open months
    compares budget against a zero actual and reports a 100% miss.
    """
    requested = to_period(as_of_period or end_period)
    try:
        closed = infer_as_of_period(db, organization_id)
    except Exception:
        logger.exception("Close-month inference failed for %s; using %s", organization_id, requested)
        return requested
    if not closed:
        return requested
    if closed < requested:
        logger.info(
            "Clamping as-of %s to last closed actual month %s for %s",
            requested,
            closed,
            organization_id,
        )
        return closed
    return requested


def _statement_date_range(start_period: str, end_period: str) -> tuple[date, date]:
    start = date(int(start_period[:4]), int(start_period[5:7]), 1)
    y, m = int(end_period[:4]), int(end_period[5:7])
    last = calendar.monthrange(y, m)[1]
    end = date(y, m, last)
    return start, end


def _period_label(as_of_period: str) -> str:
    p = to_period(as_of_period)
    dt = date(int(p[:4]), int(p[5:7]), 1)
    return dt.strftime("%B %Y")


def _load_gl_detail(db: Session, organization_id: uuid.UUID, start: str, end: str) -> list[GlDetailRow]:
    if not table_exists(db, "gl_actuals"):
        return []
    rows: list[GlDetailRow] = []
    for raw in fetch_table_rows(db, "gl_actuals", organization_id):
        period_raw = raw.get("period") or raw.get("posting_period")
        if not period_raw:
            continue
        period = to_period(str(period_raw))
        if period < start or period > end:
            continue
        rows.append(
            GlDetailRow(
                scenario=str(raw.get("version") or raw.get("scenario") or "Actual"),
                period=period,
                department=str(raw.get("department") or raw.get("dept") or "") or None,
                account=str(raw.get("account") or raw.get("account_name") or "") or None,
                account_group=str(raw.get("account_group") or raw.get("account_type") or "") or None,
                expense_type=str(raw.get("expense_type") or raw.get("category") or "") or None,
                amount=value_any(
                    raw,
                    "amount",
                    "balance",
                    "debit",
                    "credit",
                    "net_amount",
                ),
                source_table="gl_actuals",
            )
        )
    return rows


def _has_heads(rows: list[HeadcountRow], scenario: str) -> bool:
    return any((row.headcount or 0) > 0 and row.scenario == scenario for row in rows)


def _roster_headcount_rows(
    db: Session,
    organization_id: uuid.UUID,
    start: str,
    end: str,
    scenario: str,
) -> list[HeadcountRow]:
    """Count the same employee roster the board uses when the summary tables are empty."""
    from app.services.reporting.period_utils import period_range, period_to_date
    from app.services.workforce.roster import load_roster, on_roster

    employees, source = load_roster(db, organization_id, scenario)
    if not any(employee.counted for employee in employees):
        return []
    rows: list[HeadcountRow] = []
    for period in period_range(start, end):
        month = period_to_date(period)
        counts: dict[str, int] = {}
        for employee in employees:
            if not on_roster(employee, month):
                continue
            department = employee.department or ""
            counts[department] = counts.get(department, 0) + 1
        for department, count in counts.items():
            rows.append(
                HeadcountRow(
                    scenario=scenario,
                    period=period,
                    department=department or None,
                    headcount=Decimal(count),
                    source_table=source,
                )
            )
    return rows


def _headcount_row(raw: dict, *, scenario: str, period: str, source: str) -> HeadcountRow:
    def optional(*keys: str):
        for key in keys:
            if raw.get(key) not in (None, ""):
                return decimal_value(raw.get(key))
        return None

    return HeadcountRow(
        scenario=scenario,
        period=period,
        department=str(raw.get("department") or "") or None,
        headcount=optional("headcount"),
        open_roles=optional("open_roles"),
        hiring_plan=optional("hiring_plan"),
        heads_open=optional("heads_open", "headcount_beginning", "beginning_headcount"),
        hires=optional("hires", "new_hires", "planned_hires"),
        departures=optional("departures", "attrition"),
        salaries=optional("salaries", "base_payroll_monthly"),
        taxes_benefits=optional("taxes_benefits", "benefits_load_monthly"),
        variable_pay=optional("variable_pay"),
        stock_comp=optional("stock_comp", "equity_sbc_monthly"),
        source_table=source,
    )


def _load_headcount(db: Session, organization_id: uuid.UUID, start: str, end: str) -> list[HeadcountRow]:
    from app.services.workforce.integration import load_headcount_from_workforce_summary

    wf_rows = load_headcount_from_workforce_summary(db, organization_id, start, end)
    if wf_rows:
        loaded = [
            _headcount_row(
                row,
                scenario=str(row["scenario"]),
                period=str(row["period"]),
                source=str(row.get("source_table") or "workforce_period_summary"),
            )
            for row in wf_rows
        ]
    else:
        loaded = []

    if wf_rows:
        out = loaded
    else:
        out = []
        for table, default_scenario in (
            ("headcount_plan", "Actual"),
            ("forecast_headcount_plan", "Forecast"),
        ):
            if not table_exists(db, table):
                continue
            for raw in fetch_table_rows(db, table, organization_id):
                period_raw = raw.get("period")
                if not period_raw:
                    continue
                period = to_period(str(period_raw))
                if period < start or period > end:
                    continue
                bonus = decimal_value(raw.get("bonus_monthly")) if raw.get("bonus_monthly") not in (None, "") else Decimal("0")
                commission = decimal_value(raw.get("commission_monthly")) if raw.get("commission_monthly") not in (None, "") else Decimal("0")
                if raw.get("variable_pay") in (None, "") and (bonus or commission):
                    raw = {**raw, "variable_pay": bonus + commission}
                out.append(
                    _headcount_row(
                        raw,
                        scenario=str(raw.get("version") or raw.get("scenario") or default_scenario),
                        period=period,
                        source=table,
                    )
                )
    for scenario in ("Actual", "Forecast"):
        if not _has_heads(out, scenario):
            out.extend(_roster_headcount_rows(db, organization_id, start, end, scenario))
    return _actual_headcount_from_register(db, organization_id, start, end, out)


def _actual_headcount_from_register(
    db: Session,
    organization_id: uuid.UUID,
    start: str,
    end: str,
    rows: list[HeadcountRow],
) -> list[HeadcountRow]:
    """Actual months are the payroll register. Budget and forecast rows stay on their own sources."""
    from app.services.workforce.register_headcount import fetch_register_rows, person_counts_by_month

    loaded = fetch_register_rows(db, organization_id)
    if not loaded:
        return rows
    counted = person_counts_by_month(loaded)
    if not counted:
        return rows
    kept = [row for row in rows if str(row.scenario) in {"Budget", "Forecast"}]
    for period, departments in counted.items():
        if period < start or period > end:
            continue
        for department, people in departments.items():
            kept.append(
                HeadcountRow(
                    scenario="Actual",
                    period=period,
                    department=department,
                    headcount=Decimal(people),
                    source_table="actual_payroll_register",
                )
            )
    return kept


def collect_reporting_bundle(
    db: Session,
    organization_id: uuid.UUID,
    *,
    scenario: str,
    start_period: str,
    end_period: str,
    as_of_period: str | None = None,
    include_ai_commentary: bool = False,
    include_validation: bool = True,
    **dashboard_filters,
) -> ReportingBundle:
    org = get_organization_or_404(db, organization_id)
    start = to_period(start_period)
    end = to_period(end_period)
    as_of = _resolve_close_period(db, organization_id, as_of_period, end)

    params = {
        "scenario": scenario,
        "start_period": start,
        "end_period": end,
        **dashboard_filters,
        "as_of_period": as_of,
    }
    executive = executive_flow(db, organization_id, **params)

    comparison_waterfalls = collect_comparison_waterfalls(
        db,
        organization_id,
        start_period=start,
        end_period=end,
        **dashboard_filters,
    )
    comparison_financial = collect_comparison_financial_statements(
        db,
        organization_id,
        start_period=start,
        end_period=end,
    )
    marketing_comparison = collect_marketing_comparison(
        db,
        organization_id,
        start_period=start,
        end_period=end,
        marketing_channel=dashboard_filters.get("marketing_channel"),
    )
    marketing_channel_comparison = collect_marketing_channel_comparison(
        db,
        organization_id,
        start_period=start,
        end_period=end,
        marketing_channel=dashboard_filters.get("marketing_channel"),
    )

    fs_start, fs_end = _statement_date_range(start, end)
    financial: SummaryResponse | None = comparison_financial
    if financial is None:
        try:
            financial = summary(
                db,
                organization_id,
                scenario=scenario,
                start_period=fs_start,
                end_period=fs_end,
            )
        except Exception:
            financial = None

    drill_filters = {
        k: v
        for k, v in dashboard_filters.items()
        if k in {"region", "segment", "owner", "marketing_channel"} and v
    }
    drilldown_payload: dict = {}
    for wf_type in ("pipeline_created", "closed_won", "closed_lost", "slipped_pipeline"):
        try:
            drill = pipeline_drilldown(
                db,
                organization_id,
                scenario=scenario,
                period=as_of,
                waterfall_type=wf_type,
                **drill_filters,
            )
            drilldown_payload[wf_type] = drill.model_dump(mode="json")
        except Exception:
            drilldown_payload[wf_type] = {"opportunities": [], "waterfall_type": wf_type}

    gl_detail = _load_gl_detail(db, organization_id, start, end)
    headcount = _load_headcount(db, organization_id, start, end)

    # Attribution for commentary/drilldown: close month only (keeps exports fast).
    attr_filters = {
        k: dashboard_filters[k]
        for k in ("region", "segment", "owner", "marketing_channel")
        if k in dashboard_filters
    }
    opportunity_rows: list = []
    arr_customers: list = []
    try:
        from app.services.dashboard.waterfall_attribution_service import arr_waterfall_attribution_view

        arr_customers = arr_waterfall_attribution_view(
            db,
            organization_id,
            scenario="Actual",
            start_period=as_of,
            end_period=as_of,
        )
    except Exception:
        arr_customers = []
    try:
        opportunity_rows = opportunity_attribution(
            db,
            organization_id,
            scenario=scenario,
            start_period=as_of,
            end_period=as_of,
            closed_only=False,
            **attr_filters,
        )
    except Exception:
        opportunity_rows = []

    from app.services.reporting.working_capital_aging import working_capital_aging

    working_capital, working_capital_checks = working_capital_aging(db, organization_id, as_of)

    data_gaps = assess_data_gaps(
        comparison_waterfalls=comparison_waterfalls,
        financial=financial,
        marketing=marketing_comparison,
        gl_count=len(gl_detail),
        headcount_count=len(headcount),
        as_of_period=as_of,
    )

    commentary = None
    commentary_fields = build_commentary_fields_for_export(
        as_of,
        comparison_waterfalls,
        financial,
        marketing_comparison,
        gl_detail,
    )

    partial_bundle = ReportingBundle(
        organization_id=str(organization_id),
        organization_name=getattr(org, "name", None),
        company_profile=load_company_profile(db, organization_id),
        scenario=scenario,
        start_period=start,
        end_period=end,
        as_of_period=as_of,
        period_label=_period_label(as_of),
        executive_flow=executive,
        financial_statements=financial,
        comparison_waterfalls=comparison_waterfalls,
        comparison_financial_statements=comparison_financial,
        marketing_comparison=marketing_comparison,
        marketing_channel_comparison=marketing_channel_comparison,
        gl_detail=gl_detail,
        headcount=headcount,
        pipeline_drilldown=drilldown_payload,
        opportunity_attribution=opportunity_rows,
        arr_customers=arr_customers,
        data_gaps=data_gaps,
        working_capital=working_capital,
        working_capital_checks=working_capital_checks,
        commentary_fields=commentary_fields,
    )
    mda_commentary = generate_mda_commentary(partial_bundle, use_ai=include_ai_commentary)

    if include_ai_commentary:
        try:
            from app.services.reporting.export.board_inputs_mapper import build_commentary_inputs

            inputs = build_commentary_inputs(
                organization_name=org.name,
                as_of_period=as_of,
                bundle_data=executive,
                financial=financial,
                comparison_waterfalls=comparison_waterfalls,
                working_capital=working_capital,
            )
            client = build_commentary_llm_client()
            commentary = generate_commentary(inputs, client)
            commentary_fields[0] = CommentaryField(
                section="Executive Summary",
                period=as_of,
                what_changed=commentary.executive_summary.narrative[:500],
                leadership_attention="; ".join(
                    r.description for r in commentary.risks_and_opportunities[:3]
                ),
                source="ai",
            )
        except Exception:
            logger.exception(
                "AI executive-summary commentary failed for %s (%s); "
                "export falls back to metric templates",
                getattr(org, "name", None),
                as_of,
            )
            commentary = None

    bundle = ReportingBundle(
        organization_id=str(organization_id),
        organization_name=getattr(org, "name", None),
        company_profile=load_company_profile(db, organization_id),
        scenario=scenario,
        start_period=start,
        end_period=end,
        as_of_period=as_of,
        period_label=_period_label(as_of),
        executive_flow=executive,
        financial_statements=financial,
        comparison_waterfalls=comparison_waterfalls,
        comparison_financial_statements=comparison_financial,
        marketing_comparison=marketing_comparison,
        marketing_channel_comparison=marketing_channel_comparison,
        gl_detail=gl_detail,
        headcount=headcount,
        pipeline_drilldown=drilldown_payload,
        opportunity_attribution=opportunity_rows,
        arr_customers=arr_customers,
        mda_commentary=mda_commentary,
        data_gaps=data_gaps,
        working_capital=working_capital,
        working_capital_checks=working_capital_checks,
        commentary=commentary,
        commentary_fields=commentary_fields,
    )
    if include_validation:
        bundle.validation = run_export_validation_bundle(bundle)
    return bundle


def collect_trust_validation_bundle(
    db: Session,
    organization_id: uuid.UUID,
    *,
    scenario: str,
    as_of_period: str,
    **dashboard_filters,
) -> ReportingBundle:
    """Single-month trust-strip validation — no opportunity drilldowns, no year-long scan.

    Reuses waterfall rows for cross-source checks so we do not double-fetch.
    """
    from app.services.dashboard.query_utils import commentary_prompts
    from app.services.dashboard.schemas import ExecutiveFlowResponse
    from app.services.dashboard.waterfall_service import waterfall_response
    from app.services.marketing.service import performance_summary

    org = get_organization_or_404(db, organization_id)
    as_of = to_period(as_of_period)
    params = {
        "scenario": scenario,
        "start_period": as_of,
        "end_period": as_of,
        "as_of_period": as_of,
        **{
            k: v
            for k, v in dashboard_filters.items()
            if v not in (None, "") and k not in ("start_period", "end_period", "as_of_period", "scenario")
        },
    }
    marketing = performance_summary(db, organization_id, **params)
    waterfalls = {
        name: waterfall_response(db, organization_id, waterfall_name=name, **params)
        for name in ("pipeline", "arr", "deferred_revenue", "cash_flow")
    }
    validation = [*marketing.validation]
    for waterfall in waterfalls.values():
        validation.extend(waterfall.validation)

    executive = ExecutiveFlowResponse(
        organization_id=str(organization_id),
        scenario=scenario,
        start_period=as_of,
        end_period=as_of,
        as_of_period=as_of,
        marketing_summary=marketing.model_dump(mode="json"),
        waterfalls=waterfalls,
        opportunities={},
        validation=validation,
        commentary_prompts=commentary_prompts(),
    )
    comparison_waterfalls = {name: list(wf.rows) for name, wf in waterfalls.items()}
    comparison_financial = collect_comparison_financial_statements(
        db,
        organization_id,
        start_period=as_of,
        end_period=as_of,
    )
    bundle = ReportingBundle(
        organization_id=str(organization_id),
        organization_name=getattr(org, "name", None),
        company_profile=load_company_profile(db, organization_id),
        scenario=scenario,
        start_period=as_of,
        end_period=as_of,
        as_of_period=as_of,
        period_label=_period_label(as_of),
        executive_flow=executive,
        financial_statements=comparison_financial,
        comparison_waterfalls=comparison_waterfalls,
        comparison_financial_statements=comparison_financial,
        headcount=_load_headcount(db, organization_id, as_of, as_of),
    )
    bundle.validation = run_export_validation_bundle(bundle)
    return bundle


def collect_board_platform_bundle(
    db: Session,
    organization_id: uuid.UUID,
    *,
    scenario: str,
    start_period: str,
    end_period: str,
    as_of_period: str | None = None,
    include_validation: bool = False,
    **dashboard_filters,
) -> ReportingBundle:
    """Lightweight bundle for Board Platform — skips GL, headcount, drilldown, and AI export work."""
    org = get_organization_or_404(db, organization_id)
    start = to_period(start_period)
    end = to_period(end_period)
    as_of = _resolve_close_period(db, organization_id, as_of_period, end)

    params = {
        "scenario": scenario,
        "start_period": start,
        "end_period": end,
        **dashboard_filters,
        "as_of_period": as_of,
    }
    executive = executive_flow(db, organization_id, **params)
    comparison_waterfalls = collect_comparison_waterfalls(
        db,
        organization_id,
        start_period=start,
        end_period=end,
        **dashboard_filters,
    )
    comparison_financial = collect_comparison_financial_statements(
        db,
        organization_id,
        start_period=start,
        end_period=end,
    )

    bundle = ReportingBundle(
        organization_id=str(organization_id),
        organization_name=getattr(org, "name", None),
        company_profile=load_company_profile(db, organization_id),
        scenario=scenario,
        start_period=start,
        end_period=end,
        as_of_period=as_of,
        period_label=_period_label(as_of),
        executive_flow=executive,
        financial_statements=comparison_financial,
        comparison_waterfalls=comparison_waterfalls,
        comparison_financial_statements=comparison_financial,
    )
    if include_validation:
        bundle.validation = run_export_validation_bundle(bundle)
    else:
        bundle.validation = ExportValidationSummary(status="pass")
    return bundle


def collect_copilot_bundle(
    db: Session,
    organization_id: uuid.UUID,
    *,
    scenario: str,
    start_period: str,
    end_period: str,
    as_of_period: str | None = None,
    focus_period: str | None = None,
    lightweight: bool = True,
    include_gl_detail: bool = True,
    **dashboard_filters,
) -> ReportingBundle:
    """Interactive Copilot metrics.

    Default lightweight=True skips GL/headcount/drilldown/marketing so live
    fallback stays demo-fast when no freeze pack exists. Heavy extras remain
    available for offline / batch callers with lightweight=False.

    Close-time hydrate uses lightweight=False with include_gl_detail=False so
    MD&A can reuse the pack without a full-org gl_actuals SELECT * on click.
    """
    start = to_period(start_period)
    end = to_period(end_period)
    as_of = _resolve_close_period(db, organization_id, as_of_period, end)
    focus = to_period(focus_period or as_of)

    bundle = collect_board_platform_bundle(
        db,
        organization_id,
        scenario=scenario,
        start_period=start,
        end_period=end,
        as_of_period=as_of,
        include_validation=False,
        **dashboard_filters,
    )
    if lightweight:
        return bundle

    bundle.marketing_comparison = collect_marketing_comparison(
        db,
        organization_id,
        start_period=start,
        end_period=end,
        marketing_channel=dashboard_filters.get("marketing_channel"),
    )
    # Channel grain for MD&A GTM spend chart — totals-only marketing_comparison is
    # not enough; without this the freeze pack exports an empty channel chart.
    bundle.marketing_channel_comparison = collect_marketing_channel_comparison(
        db,
        organization_id,
        start_period=start,
        end_period=end,
        marketing_channel=dashboard_filters.get("marketing_channel"),
    )

    bundle.headcount = _load_headcount(db, organization_id, focus, focus)
    if include_gl_detail:
        bundle.gl_detail = _load_gl_detail(db, organization_id, focus, focus)

    drill_filters = {
        k: v
        for k, v in dashboard_filters.items()
        if k in {"region", "segment", "owner", "marketing_channel"} and v
    }
    drilldown_payload: dict = {}
    try:
        drill = pipeline_drilldown(
            db,
            organization_id,
            scenario=scenario,
            period=as_of,
            waterfall_type="closed_won",
            **drill_filters,
        )
        drilldown_payload["closed_won"] = drill.model_dump(mode="json")
    except Exception:
        drilldown_payload["closed_won"] = {"opportunities": [], "waterfall_type": "closed_won"}
    bundle.pipeline_drilldown = drilldown_payload

    return bundle
