"""Orchestration for reporting exports."""

from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from app.services.reporting.export.data_collector import collect_reporting_bundle
from app.services.reporting.export.excel_workbook import build_workbook_bytes
from app.services.reporting.export.schemas import ExportValidationSummary, ReportingBundle

CLOSE_PACKAGE_SHEETS = [
    "Executive Summary",
    "KPI Scorecard",
    "Income Statement",
    "Balance Sheet",
    "Cash Flow Statement",
    "Cash Flow Bridge",
    "MRR ARR Waterfall",
    "Pipeline Waterfall",
    "Opportunity Drilldown",
    "Marketing Performance",
    "Revenue Forecast",
    "Bookings Forecast",
    "Deferred Revenue Waterfall",
    "Headcount & Hiring",
    "GL Detail by Department",
    "Department Spend - P&L",
    "Variance Commentary",
    "Data Sources & Gaps",
    "Validation Checks",
]

MANAGEMENT_REVIEW_SHEETS = [
    "Executive Summary",
    "KPI Scorecard",
    "Income Statement",
    "MRR ARR Waterfall",
    "Pipeline Waterfall",
    "Cash Flow Bridge",
    "Marketing Performance",
    "Variance Commentary",
    "Data Sources & Gaps",
    "Validation Checks",
]

VARIANCE_SHEETS = ["Variance Commentary", "Validation Checks"]


def collect_bundle(
    db: Session,
    organization_id: uuid.UUID,
    *,
    include_ai_commentary: bool = False,
    include_validation: bool = True,
    **params,
) -> ReportingBundle:
    as_of = params.pop("as_of_period", None)
    return collect_reporting_bundle(
        db,
        organization_id,
        scenario=params["scenario"],
        start_period=params["start_period"],
        end_period=params["end_period"],
        as_of_period=as_of,
        include_ai_commentary=include_ai_commentary,
        include_validation=include_validation,
        waterfall_type=params.get("waterfall_type"),
        marketing_channel=params.get("marketing_channel"),
        region=params.get("region"),
        segment=params.get("segment"),
        owner=params.get("owner"),
    )


def run_export_validation(
    db: Session,
    organization_id: uuid.UUID,
    **params,
) -> ExportValidationSummary:
    """Board trust + export pre-check.

    Pins to the close (as-of) month and skips opportunity drilldowns so the trust
    strip finishes inside Railway's request window. Full-year GL collect is not
    required for the customer-facing checklist.
    """
    from app.services.reporting.export.data_collector import collect_trust_validation_bundle
    from app.services.reporting.period_utils import to_period

    scenario = str(params.get("scenario") or "Combined")
    as_of_period = to_period(str(params.get("as_of_period") or params["end_period"]))
    filters = {
        k: params[k]
        for k in ("waterfall_type", "marketing_channel", "region", "segment", "owner")
        if params.get(k) not in (None, "")
    }
    bundle = collect_trust_validation_bundle(
        db,
        organization_id,
        scenario=scenario,
        as_of_period=as_of_period,
        **filters,
    )
    return bundle.validation


def build_excel_close_package(bundle: ReportingBundle) -> bytes:
    return build_workbook_bytes(bundle, sheet_names=CLOSE_PACKAGE_SHEETS)


def build_excel_management_review(bundle: ReportingBundle) -> bytes:
    return build_workbook_bytes(bundle, sheet_names=MANAGEMENT_REVIEW_SHEETS)


def build_excel_variance_commentary(bundle: ReportingBundle) -> bytes:
    return build_workbook_bytes(bundle, sheet_names=VARIANCE_SHEETS)


def build_pptx_board_presentation(
    bundle: ReportingBundle,
    *,
    include_commentary: bool = True,
    include_validation_appendix: bool = True,
    use_ai_commentary: bool = False,
    scenario_mode: str | None = None,
    package_mode: str = "full_board",
) -> tuple[bytes, str]:
    from app.services.reporting.export.board_export_service import build_board_pptx_bytes

    return build_board_pptx_bytes(
        bundle,
        include_commentary=include_commentary,
        include_validation_appendix=include_validation_appendix,
        use_ai_commentary=use_ai_commentary,
        scenario_mode=scenario_mode,
        package_mode=package_mode,  # type: ignore[arg-type]
    )


def build_pptx_mda_deck(
    bundle: ReportingBundle,
    *,
    include_commentary: bool = True,
    include_validation_appendix: bool = True,
    use_ai_commentary: bool = False,
    scenario_mode: str | None = None,
    package_mode: str = "full_board",
    ts_data: dict | None = None,
    cash_bridge_data: dict | None = None,
    freeze_context_text: str | None = None,
    freeze_context_as_of: str | None = None,
    freeze_status: str | None = None,
    freeze_stale: bool = False,
    fail_closed: bool = True,
    finalized: bool = False,
    labor_walk: dict | None = None,
) -> tuple[bytes, str]:
    from app.services.reporting.export.board_export_service import build_mda_deck_pptx_bytes

    return build_mda_deck_pptx_bytes(
        bundle,
        include_commentary=include_commentary,
        include_validation_appendix=include_validation_appendix,
        use_ai_commentary=use_ai_commentary,
        scenario_mode=scenario_mode,
        package_mode=package_mode,  # type: ignore[arg-type]
        ts_data=ts_data,
        cash_bridge_data=cash_bridge_data,
        freeze_context_text=freeze_context_text,
        freeze_context_as_of=freeze_context_as_of,
        freeze_status=freeze_status,
        freeze_stale=freeze_stale,
        fail_closed=fail_closed,
        finalized=finalized,
        labor_walk=labor_walk,
    )
