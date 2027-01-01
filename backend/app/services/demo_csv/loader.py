"""Parse demo CSV bytes and upsert rows (PostgreSQL ON CONFLICT)."""

from __future__ import annotations

import csv
import io
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Optional

from pydantic import BaseModel, ValidationError
from sqlalchemy import func, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import DBAPIError, IntegrityError, SQLAlchemyError
from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.models.workforce import (
    WorkforceCompensationBand,
    WorkforceDepartmentAllocationRule,
    WorkforceEmployee,
    WorkforceHiringRampAssumption,
    WorkforceOpenRequisition,
)
from app.models.demo_finance import (
    Customer,
    DemoCommissionPlan,
    ForecastAssumption,
    ForecastBalanceSheet,
    ForecastBookingsSummary,
    ForecastCashCollections,
    ForecastCashFlowStatement,
    ForecastGlDetail,
    ForecastHeadcountPlan,
    ForecastIncomeStatement,
    ForecastMarketingPipeline,
    ForecastMrrWaterfall,
    ForecastOpportunity,
    ForecastQuotaCapacity,
    ForecastRevenueSchedule,
    ForecastWorkingCapitalMetrics,
    GlActual,
    HeadcountPlan,
    Invoice,
    MrrWaterfall,
    Opportunity,
    Payment,
    SalesQuota,
    Subscription,
    VendorContract,
    WarehouseCsvRow,
)
from app.schemas.demo_csv import ROW_MODELS, _coerce_date, _coerce_decimal, _coerce_period
from app.services.demo_csv.detector import (
    MANAGED_COLUMNS,
    detect_csv_kind,
    header_mismatch_report,
    normalize_headers,
)
from app.services.reporting.period_utils import to_period

VERSION_PREFIXES: dict[str, str] = {
    "actual": "Actual",
    "actuals": "Actual",
    "budget": "Budget",
    "forecast": "Forecast",
}

PHYSICAL_VERSION_PREFIX: dict[str, str] = {
    "Actual": "actual",
    "Budget": "budget",
    "Forecast": "forecast",
}

IDENT_RE = re.compile(r"[^a-z0-9_]+")


def _norm_cell_key(key: str) -> str:
    return key.strip().lstrip("\ufeff")


def parse_csv(content: bytes) -> tuple[list[str], list[dict[str, str]]]:
    """Return normalized header list and raw string rows (keys normalized)."""
    text = content.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        return [], []
    headers = normalize_headers(list(reader.fieldnames))
    rows: list[dict[str, str]] = []
    for raw in reader:
        row: dict[str, str] = {}
        for k, v in raw.items():
            nk = _norm_cell_key(k or "")
            if v is None:
                row[nk] = ""
            elif isinstance(v, str):
                row[nk] = v.strip()
            else:
                row[nk] = str(v)
        rows.append(row)
    return headers, rows


def _blank_to_none(d: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in d.items():
        if isinstance(v, str) and v.strip() == "":
            out[k] = None
        else:
            out[k] = v
    return out


KIND_MODEL: dict[str, type[Any]] = {
    "customers": Customer,
    "subscriptions": Subscription,
    "opportunities": Opportunity,
    "invoices": Invoice,
    "payments": Payment,
    "gl_actuals": GlActual,
    "headcount_plan": HeadcountPlan,
    "vendor_contracts": VendorContract,
    "sales_quotas": SalesQuota,
    "commission_plans": DemoCommissionPlan,
    "mrr_waterfall": MrrWaterfall,
    "forecast_assumptions": ForecastAssumption,
    "forecast_balance_sheet": ForecastBalanceSheet,
    "forecast_bookings_summary": ForecastBookingsSummary,
    "forecast_cash_collections": ForecastCashCollections,
    "forecast_cash_flow_statement": ForecastCashFlowStatement,
    "forecast_headcount_plan": ForecastHeadcountPlan,
    "forecast_income_statement": ForecastIncomeStatement,
    "forecast_marketing_pipeline": ForecastMarketingPipeline,
    "forecast_mrr_waterfall": ForecastMrrWaterfall,
    "forecast_opportunities": ForecastOpportunity,
    "forecast_quota_capacity": ForecastQuotaCapacity,
    "forecast_revenue_schedule": ForecastRevenueSchedule,
    "forecast_working_capital_metrics": ForecastWorkingCapitalMetrics,
    "forecast_gl_detail": ForecastGlDetail,
    "workforce_employees": WorkforceEmployee,
    "workforce_open_requisitions": WorkforceOpenRequisition,
    "workforce_hiring_ramp_assumptions": WorkforceHiringRampAssumption,
    "workforce_compensation_bands": WorkforceCompensationBand,
    "workforce_department_allocation_rules": WorkforceDepartmentAllocationRule,
}


RAW_WAREHOUSE_KINDS: frozenset[str] = frozenset(
    {
        "assumptions",
        "balance_sheet",
        "bookings_actual",
        "bookings_budget",
        "cash_flow_statement",
        "chart_of_accounts",
        "commission_payouts",
        "dataset_summary",
        "data_dictionary",
        "department_cost_centers",
        "department_gl_summary",
        "gl_reconciliation_summary",
        "income_statement",
        "labor_gl_detail_summary",
        "marketing_sqls_actual",
        "marketing_sqls_budget",
        "master_upload_order",
        "mrr_waterfall_actual",
        "mrr_waterfall_budget",
        "opportunity_mix_summary",
        "pipeline_marketing_reconciliation",
        "renewal_commissions",
        "renewal_pipeline",
        "revenue_recognition",
        "sales_reps",
        "upload_order",
        "vendor_payments",
        "version_split_modeling_guidance",
    }
)


def _split_versioned_filename(filename: Optional[str]) -> tuple[Optional[str], Optional[str]]:
    """Return (version, base_stem) for Actual_/Budget_/Forecast_ CSV names."""
    if not filename:
        return None, None
    stem = Path(filename).name.rsplit(".", 1)[0]
    stem_lower = stem.lower().replace("-", "_")
    if "_" in stem:
        prefix, rest = stem.split("_", 1)
        version = VERSION_PREFIXES.get(prefix.lower())
        if version:
            return version, rest.lower()
    from app.services.demo_csv.workforce_csv import normalize_workforce_filename_base

    wf_base = normalize_workforce_filename_base(stem_lower)
    if wf_base:
        return None, wf_base
    if "_" not in stem:
        return None, stem_lower
    return None, stem_lower


def _safe_identifier(value: str) -> str:
    ident = IDENT_RE.sub("_", value.strip().lower()).strip("_")
    if not ident:
        raise ValueError("empty SQL identifier")
    if ident[0].isdigit():
        ident = f"_{ident}"
    return ident[:63]


def _quote_ident(value: str) -> str:
    # Identifiers are sanitized before quoting; double quotes preserve underscores.
    return f'"{_safe_identifier(value)}"'


# Cash is read from the GL. A file for one of these is refused, a saved version's copy of one is
# not loaded, and nothing writes or reads them.
RETIRED_CASH_TABLES = frozenset(
    {
        "actual_cash_flow_bridge",
        "budget_cash_flow_bridge",
        "forecast_cash_flow_bridge",
        "actual_cash_collections",
        "budget_cash_collections",
    }
)
RETIRED_CASH_FILE_MESSAGE = (
    "This file was not loaded. Cash is read from the GL, so a cash bridge or collections file is no longer used. "
    "Load the GL detail for the month instead."
)


def _physical_version_table_name(filename: Optional[str]) -> Optional[str]:
    version, base = _split_versioned_filename(filename)
    if version not in PHYSICAL_VERSION_PREFIX or not base:
        return None
    # GL detail files use typed marts (gl_actuals / forecast_gl_detail), not text landing tables.
    if base == "gl_detail":
        return None
    table = _safe_identifier(f"{PHYSICAL_VERSION_PREFIX[version]}_{base}")
    # Forecast headcount CSV lands in a text warehouse table, not the typed ORM mart.
    if table == "forecast_headcount_plan":
        return "forecast_headcount_plan_upload"
    return table


def _kind_from_filename(filename: Optional[str]) -> Optional[str]:
    from app.services.demo_csv.workforce_csv import WORKFORCE_FILENAME_BASES, workforce_kind_from_filename

    wf_kind = workforce_kind_from_filename(filename)
    if wf_kind:
        return wf_kind

    version, base = _split_versioned_filename(filename)
    if not base:
        return None

    if base in WORKFORCE_FILENAME_BASES:
        return WORKFORCE_FILENAME_BASES[base]

    if version == "Actual" and base in {
        "commission_plans",
        "customers",
        "invoices",
    }:
        return base

    if version in {"Actual", "Budget"} and base == "gl_detail":
        return "gl_actuals"

    if version == "Forecast" and base == "gl_detail":
        return "forecast_gl_detail"

    if version in {"Actual", "Budget"} and base == "headcount_plan":
        return "headcount_plan"

    if version == "Forecast":
        forecast_kind = f"forecast_{base}"
        if forecast_kind in KIND_MODEL:
            return forecast_kind

    if version is not None:
        # Preserve non-canonical versioned files independently in the raw landing table.
        return f"{version.lower()}_{base}"

    return base if base in RAW_WAREHOUSE_KINDS else None


def _kind_for_upload(filename: Optional[str], headers: list[str]) -> Optional[str]:
    kind = _kind_from_filename(filename)
    # A Forecast GL in the same layout as Actual/Budget lands in gl_actuals with them.
    if kind == "forecast_gl_detail" and detect_csv_kind(headers) == "gl_actuals":
        return "gl_actuals"
    return kind


def _version_from_filename(filename: Optional[str]) -> Optional[str]:
    version, _ = _split_versioned_filename(filename)
    return version


def _canonicalize_row(kind: str, row: dict[str, Any]) -> dict[str, Any]:
    """Map expanded warehouse CSV column names onto canonical mart columns."""
    out = dict(row)
    if kind == "customers":
        out.setdefault("start_date", out.get("customer_start_date") or out.get("contract_start_date"))
        out.setdefault("payment_terms", out.get("billing_terms"))
    elif kind == "subscriptions":
        out.setdefault("start_date", out.get("contract_start_date"))
        out.setdefault("end_date", out.get("contract_end_date"))
    elif kind == "opportunities":
        out.setdefault("rep_id", out.get("owner_rep_id"))
    elif kind == "gl_actuals":
        out.setdefault("category", out.get("statement_category"))
    elif kind == "forecast_gl_detail":
        out.setdefault("scenario", out.get("scenario") or out.pop("version", None) or "Forecast")
        out.setdefault("department", out.get("department") or "")
        out.setdefault("sub_department", out.get("sub_department") or "")
        out.setdefault("management_view_include", out.get("management_view_include") or "Yes")
        out.setdefault("accounting_view_include", out.get("accounting_view_include") or "Yes")
        out.setdefault("sbc_flag", out.get("sbc_flag") or "No")
        out.setdefault("one_time_flag", out.get("one_time_flag") or "No")
        out.setdefault("non_cash_flag", out.get("non_cash_flag") or "No")
    elif kind == "commission_plans":
        out.setdefault("clawback_window", out.get("clawback_window_months"))
    elif kind.startswith("workforce_"):
        from app.services.demo_csv.workforce_csv import canonicalize_workforce_row

        return canonicalize_workforce_row(kind, out)
    return out


def _orm_upsert(session: Session, model: type[Any], batch: list[dict[str, Any]], *, chunk_size: int = 500) -> None:
    if not batch:
        return
    table = model.__table__
    pk_cols = [c.name for c in table.primary_key.columns]
    for i in range(0, len(batch), chunk_size):
        chunk = batch[i : i + chunk_size]
        stmt = pg_insert(model).values(chunk)
        excluded = stmt.excluded
        upd: dict[str, Any] = {}
        for col in table.columns:
            if col.name in pk_cols or col.name == "created_at" or col.name == "load_name":
                continue
            upd[col.name] = getattr(excluded, col.name)
        upd["updated_at"] = func.now()
        session.execute(stmt.on_conflict_do_update(index_elements=pk_cols, set_=upd))


def period_text(value: Any) -> str:
    if value is None or value == "":
        return ""
    if isinstance(value, (date, datetime)):
        return value.strftime("%Y-%m")
    text = str(value).strip()
    if len(text) >= 7 and text[4] == "-":
        return text[:7]
    return ""


def gl_payloads_for_close(
    payloads: list[dict[str, Any]],
    *,
    as_of_period: str | None,
    earlier_book: bool,
    version_hint: str | None,
) -> list[dict[str, Any]]:
    """A later close writes its own month. An Actual file does not write another book's rows."""
    rows = payloads
    if (version_hint or "").lower() == "actual":
        rows = [row for row in rows if str(row.get("version") or "Actual").lower() == "actual"]
    if not as_of_period:
        return rows
    return rows_for_named_close(rows, as_of_period=as_of_period, earlier_load=earlier_book)


def rows_for_named_close(
    rows: list[dict[str, Any]],
    *,
    as_of_period: str | None,
    earlier_load: bool,
) -> list[dict[str, Any]]:
    """Keep an earlier month's rows. A later file writes its own month, not over that load."""
    if not as_of_period or not earlier_load:
        return rows
    kept: list[dict[str, Any]] = []
    saw_period = False
    for row in rows:
        found = ""
        for field in ("period", "Period", "forecast_period"):
            if field in row and row.get(field) not in (None, ""):
                found = period_text(row.get(field))
                break
        if not found:
            kept.append(row)
            continue
        saw_period = True
        if found == as_of_period:
            kept.append(row)
    if not saw_period:
        return rows
    return kept


def _row_to_payload(kind: str, row_model: BaseModel, *, version_hint: Optional[str] = None) -> dict[str, Any]:
    data = row_model.model_dump()
    if kind == "gl_actuals":
        data["version"] = data.get("version") or version_hint or "Actual"
        data["category"] = data.get("category") or data.get("statement_category")
        data["department"] = data.get("department") or ""
        data["cost_center"] = data.get("cost_center") or ""
        data["sub_department"] = data.get("sub_department") or ""
        data["vendor_id"] = data.get("vendor_id") or ""
        data["source_file"] = data.get("source_file") or ""
        data["source_record_id"] = data.get("source_record_id") or ""
        data["subsidiary"] = data.get("subsidiary") or ""
        data["source_system"] = data.get("source_system") or "demo"
    if kind == "forecast_gl_detail":
        data["scenario"] = (
            data.get("scenario") or data.get("version") or version_hint or "Forecast"
        )
        data["department"] = data.get("department") or ""
        data["sub_department"] = data.get("sub_department") or ""
        data["management_view_include"] = data.get("management_view_include") or "Yes"
        data["accounting_view_include"] = data.get("accounting_view_include") or "Yes"
        data["sbc_flag"] = data.get("sbc_flag") or "No"
        data["one_time_flag"] = data.get("one_time_flag") or "No"
        data["non_cash_flag"] = data.get("non_cash_flag") or "No"
        data.pop("version", None)
    if kind == "headcount_plan":
        data["version"] = data.get("version") or version_hint or "Actual"
        if data.get("headcount") is None and data.get("headcount_ending") is not None:
            data["headcount"] = data["headcount_ending"]
        data.pop("headcount_ending", None)
        data.pop("headcount_beginning", None)
    if kind == "forecast_headcount_plan":
        data["version"] = data.get("version") or version_hint or "Forecast"
        if data.get("headcount") is None and data.get("headcount_ending") is not None:
            data["headcount"] = data["headcount_ending"]
        data.pop("headcount_ending", None)
        data.pop("headcount_beginning", None)
    if kind == "sales_quotas":
        data["segment"] = data.get("segment") or ""
    if kind.startswith("forecast_") and kind not in ("forecast_assumptions", "forecast_gl_detail"):
        data["version"] = data.get("version") or version_hint or "Forecast"
    if kind.startswith("workforce_"):
        data["version"] = data.get("version") or version_hint or "Forecast"
    return data


@dataclass
class LoadResult:
    csv_kind: Optional[str]
    rows_upserted: int
    validation_errors: list[dict[str, Any]] = field(default_factory=list)
    header_error: Optional[dict[str, Any]] = None
    integrity_error: Optional[str] = None
    warnings: list[dict[str, Any]] = field(default_factory=list)
    workforce_recompute: dict[str, Any] | None = None
    did_upsert: bool = False


def _json_safe_value(v: Any) -> Any:
    if isinstance(v, uuid.UUID):
        return str(v)
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    if isinstance(v, Decimal):
        return str(v)
    return v


def _pk_key_as_dict(pk_cols: list[str], key: tuple[Any, ...]) -> dict[str, Any]:
    return {pk_cols[i]: _json_safe_value(key[i]) for i in range(len(pk_cols))}


def _dedupe_batch_by_pk(
    model: type[Any], batch: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Collapse duplicate primary keys in one upload; last row wins.

    PostgreSQL rejects a single INSERT … ON CONFLICT batch that touches the same
  row twice. Returns (deduped_rows, list of dropped duplicate keys for warnings).
    """
    pk_cols = [c.name for c in model.__table__.primary_key.columns]
    by_key: dict[tuple[Any, ...], dict[str, Any]] = {}
    dropped_keys: list[dict[str, Any]] = []
    for row in batch:
        key = tuple(row.get(c) for c in pk_cols)
        if key in by_key:
            dropped_keys.append(_pk_key_as_dict(pk_cols, key))
        by_key[key] = row
    return list(by_key.values()), dropped_keys


def _other_month_named(session: Session, sql: str, params: dict[str, Any]) -> bool:
    return session.execute(text(sql), params).first() is not None


def _load_raw_warehouse_csv(
    session: Session,
    organization_id: uuid.UUID,
    *,
    csv_kind: str,
    filename: Optional[str],
    rows: list[dict[str, str]],
    as_of_period: Optional[str] = None,
) -> LoadResult:
    earlier = False
    if as_of_period:
        earlier = _other_month_named(
            session,
            "select 1 from warehouse_csv_rows where organization_id = :organization_id "
            "and csv_kind = :csv_kind and source_filename like :pattern "
            "and source_filename not like :suffix limit 1",
            {
                "organization_id": organization_id,
                "csv_kind": csv_kind,
                "pattern": "% · ____-__",
                "suffix": f"% · {as_of_period}",
            },
        )
        session.execute(
            text(
                "delete from warehouse_csv_rows where organization_id = :organization_id "
                "and csv_kind = :csv_kind and not ("
                "source_filename like :pattern and source_filename not like :suffix)"
            ),
            {
                "organization_id": organization_id,
                "csv_kind": csv_kind,
                "pattern": "% · ____-__",
                "suffix": f"% · {as_of_period}",
            },
        )
    else:
        session.execute(
            delete(WarehouseCsvRow).where(
                WarehouseCsvRow.organization_id == organization_id,
                WarehouseCsvRow.csv_kind == csv_kind,
            )
        )
    rows = rows_for_named_close(
        rows,
        as_of_period=as_of_period,
        earlier_load=earlier,
    )
    payloads = [
        {
            "organization_id": organization_id,
            "csv_kind": csv_kind,
            "source_filename": filename,
            "source_row_number": idx,
            "payload": _blank_to_none({k: v for k, v in raw.items() if k not in MANAGED_COLUMNS}),
        }
        for idx, raw in enumerate(rows, start=2)
    ]
    _orm_upsert(session, WarehouseCsvRow, payloads)
    return LoadResult(csv_kind, len(payloads), did_upsert=True)


def _sync_physical_version_table(
    session: Session,
    *,
    table_name: str,
    headers: list[str],
) -> list[str]:
    """Create/update physical actual_* / budget_* landing table columns.

    CSV columns are stored as text so newly separated files can evolve without
    requiring a code migration for every reporting artifact.
    """
    csv_columns = [
        _safe_identifier(h)
        for h in headers
        if h not in MANAGED_COLUMNS and _safe_identifier(h) not in {"source_row_number", "source_filename"}
    ]
    deduped: list[str] = []
    seen: set[str] = set()
    for col in csv_columns:
        if col not in seen:
            seen.add(col)
            deduped.append(col)

    needed = ["organization_id", "source_row_number", "source_filename", "created_at", "updated_at", *deduped]
    for target_col in PHYSICAL_REQUIRED_ALIASES.get(table_name, {}):
        if target_col not in needed:
            needed.append(target_col)
    existing = set(_physical_column_types(session, table_name))
    # ALTER TABLE takes a lock that waits behind any open load. A table that
    # already has these columns is left alone so the file only writes rows.
    if existing and set(needed).issubset(existing):
        return deduped

    q_table = _quote_ident(table_name)
    session.execute(text("set local lock_timeout = '8s'"))
    session.execute(
        text(
            f"""
            create table if not exists {q_table} (
                organization_id uuid not null references organizations(id) on delete cascade,
                source_row_number integer not null,
                source_filename text,
                created_at timestamptz not null default now(),
                updated_at timestamptz not null default now(),
                primary key (organization_id, source_row_number)
            )
            """
        )
    )
    session.execute(text(f"alter table {q_table} add column if not exists source_row_number integer"))
    session.execute(text(f"alter table {q_table} add column if not exists source_filename text"))
    for col in deduped:
        session.execute(text(f"alter table {q_table} add column if not exists {_quote_ident(col)} text"))
    # Canonical alias targets must exist even when this CSV only carries the synonym,
    # otherwise there is nowhere to land the aliased value.
    for target_col in PHYSICAL_REQUIRED_ALIASES.get(table_name, {}):
        session.execute(
            text(f"alter table {q_table} add column if not exists {_quote_ident(target_col)} text")
        )
    return deduped


def _physical_column_types(session: Session, table_name: str) -> dict[str, str]:
    rows = session.execute(
        text(
            """
            select column_name, data_type
            from information_schema.columns
            where table_schema = 'public' and table_name = :table_name
            """
        ),
        {"table_name": _safe_identifier(table_name)},
    ).mappings()
    return {str(row["column_name"]): str(row["data_type"]).lower() for row in rows}


def _physical_required_columns(session: Session, table_name: str) -> set[str]:
    rows = session.execute(
        text(
            """
            select column_name
            from information_schema.columns
            where table_schema = 'public'
              and table_name = :table_name
              and is_nullable = 'NO'
              and column_default is null
            """
        ),
        {"table_name": _safe_identifier(table_name)},
    ).scalars()
    return {str(row) for row in rows}


def _coerce_physical_value(value: Any, data_type: str) -> Any:
    if value is None:
        return None
    if isinstance(value, str) and not value.strip():
        return None
    if data_type in {"numeric", "decimal", "double precision", "real", "integer", "bigint"}:
        return _coerce_decimal(value)
    if data_type in {"date", "timestamp with time zone", "timestamp without time zone"}:
        return _coerce_period(value)
    return value


# Canonical column <- header synonyms, for tables whose CSVs name a field differently.
#
# Physical landing tables add a text column per CSV header, so a renamed header silently
# creates a parallel column that no reader queries while the canonical one stays NULL.
# The pipeline waterfall CSVs shipped "new_pipeline_created" / "slipped_arr", which left
# pipeline_arr_created and slipped_pipeline_arr empty in every actual and forecast row —
# the bridge then read zero created and zero slipped and back-solved a beginning balance.
PHYSICAL_REQUIRED_ALIASES: dict[str, dict[str, tuple[str, ...]]] = {
    "forecast_opportunities": {
        "forecast_period": ("period", "forecast_period"),
    },
    "actual_pipeline_waterfall": {
        "pipeline_arr_created": ("pipeline_arr_created", "new_pipeline_created"),
        "slipped_pipeline_arr": ("slipped_pipeline_arr", "slipped_arr"),
    },
    "forecast_pipeline_waterfall": {
        "pipeline_arr_created": ("pipeline_arr_created", "new_pipeline_created"),
        "slipped_pipeline_arr": ("slipped_pipeline_arr", "slipped_arr"),
    },
    "budget_pipeline_waterfall": {
        "pipeline_arr_created": ("pipeline_arr_created", "new_pipeline_created"),
        "slipped_pipeline_arr": ("slipped_pipeline_arr", "slipped_arr"),
    },
}

PHYSICAL_INSERT_SKIP_COLUMNS = frozenset(
    {"organization_id", "source_row_number", "source_filename", "created_at", "updated_at"}
)


def _physical_extra_insert_columns(columns: list[str], required_columns: set[str]) -> list[str]:
    """Include NOT NULL DB columns (e.g. version) that are absent from the CSV headers."""
    extra: list[str] = []
    for col in sorted(required_columns):
        if col in columns or col in extra or col in PHYSICAL_INSERT_SKIP_COLUMNS:
            continue
        extra.append(col)
    return extra


def _first_raw_value(raw: dict[str, str], *keys: str) -> Any:
    for key in keys:
        value = raw.get(key)
        if value is not None and str(value).strip() != "":
            return value
    return None


def _apply_physical_required_aliases(
    table_name: str,
    row_payload: dict[str, Any],
    raw: dict[str, str],
    *,
    column_types: dict[str, str],
    required_columns: set[str],
    version_hint: Optional[str],
) -> None:
    aliases = PHYSICAL_REQUIRED_ALIASES.get(table_name, {})
    for target, sources in aliases.items():
        target_type = column_types.get(target, "text")
        existing = row_payload.get(target)
        if existing not in (None, ""):
            if target_type == "date":
                row_payload[target] = _coerce_physical_value(existing, target_type)
            continue
        # The target is always bound in the insert, so it must exist as a key even when
        # no synonym carried a value for this row.
        row_payload.setdefault(target, None)
        for source in sources:
            if source in row_payload and row_payload[source] not in (None, ""):
                row_payload[target] = _coerce_physical_value(row_payload[source], target_type)
                break
            raw_value = _first_raw_value(raw, source)
            if raw_value is not None:
                row_payload[target] = _coerce_physical_value(raw_value, target_type)
                break
    if "scenario_name" in required_columns and not row_payload.get("scenario_name"):
        row_payload["scenario_name"] = (
            row_payload.get("scenario_name")
            or _first_raw_value(raw, "scenario_name", "version")
            or version_hint
            or "Forecast"
        )
    if "version" in required_columns and not row_payload.get("version"):
        row_payload["version"] = _first_raw_value(raw, "version") or version_hint or "Forecast"


def _is_skippable_physical_row(row_payload: dict[str, Any], *, required_columns: set[str]) -> bool:
    """Skip blank lines, section headers, and trailing empty rows in versioned CSVs."""
    for col in ("period", "forecast_period"):
        if col in required_columns and row_payload.get(col) in (None, ""):
            return True
    if "version" in required_columns and row_payload.get("version") in (None, ""):
        return True
    return False


def _delete_org_rows(
    session: Session,
    organization_id: uuid.UUID,
    *,
    table_name: str,
    replace_budget_version_id: Optional[str] = None,
    replace_forecast_version_id: Optional[str] = None,
    replace_forecast_copy_version: Optional[str] = None,
    as_of_period: Optional[str] = None,
) -> None:
    """Delete the org's rows; with ``replace_budget_version_id``, only that budget version's rows.

    A close-month load leaves rows already named for a different month.
    Tables with a ``period`` column only replace that month — a July marketing
    pack must not wipe FY24–Jun funnel history.
    Approve and Load into warehouse replace that version's ``Forecast:<id>``
    copy and leave the live Forecast book and every other copy.
    """
    q_table = _quote_ident(table_name)
    if replace_forecast_copy_version is not None:
        session.execute(
            text(
                f"delete from {q_table} where organization_id = :organization_id "
                "and lower(trim(cast(version as text))) = :copy_version"
            ),
            {
                "organization_id": str(organization_id),
                "copy_version": replace_forecast_copy_version.lower(),
            },
        )
        return
    if replace_forecast_version_id is not None:
        session.execute(
            text(
                f"delete from {q_table} where organization_id = :organization_id "
                "and cast(forecast_version_id as text) = :forecast_version_id"
            ),
            {"organization_id": str(organization_id), "forecast_version_id": replace_forecast_version_id},
        )
        return
    if as_of_period and replace_budget_version_id is None:
        column_types = _physical_column_types(session, table_name)
        if "period" in column_types:
            period_type = (column_types.get("period") or "").lower()
            if "date" in period_type or "timestamp" in period_type:
                session.execute(
                    text(
                        f"delete from {q_table} where organization_id = :organization_id "
                        "and to_char(period, 'YYYY-MM') = :as_of_period"
                    ),
                    {"organization_id": organization_id, "as_of_period": as_of_period},
                )
            else:
                session.execute(
                    text(
                        f"delete from {q_table} where organization_id = :organization_id "
                        "and cast(period as text) like :period_prefix"
                    ),
                    {
                        "organization_id": organization_id,
                        "period_prefix": f"{as_of_period}%",
                    },
                )
            return
        session.execute(
            text(
                f"delete from {q_table} where organization_id = :organization_id "
                "and not (source_filename like :pattern and source_filename not like :suffix)"
            ),
            {
                "organization_id": organization_id,
                "pattern": "% · ____-__",
                "suffix": f"% · {as_of_period}",
            },
        )
        return
    if replace_budget_version_id is None:
        session.execute(
            text(f"delete from {q_table} where organization_id = :organization_id"),
            {"organization_id": organization_id},
        )
        return
    session.execute(
        text(
            f"delete from {q_table} where organization_id = :organization_id "
            "and cast(budget_version_id as text) = :budget_version_id"
        ),
        {"organization_id": organization_id, "budget_version_id": replace_budget_version_id},
    )


# The open pipeline as the CRM has it. Each saved forecast keeps its own copy in the same tables.
PIPELINE_IMPORT_TABLES = {"forecast_opportunities": "forecast_period", "forecast_pipeline_waterfall": "period"}

# The original forecast has no version id. Its opportunities are kept under this name once a newer import replaces them.
ORIGINAL_STAMP = "original"


def _keep_original_pipeline(session: Session, organization_id: uuid.UUID, table_name: str, columns: dict[str, str]) -> None:
    """Give the original forecast its own copy of the opportunities before the first new import replaces them.

    Every saved version already has a copy. This runs once: after it, an import only ever changes the live rows.
    """
    from app.services.dashboard.query_utils import table_exists

    if not {"forecast_version_id", "version"}.issubset(columns) or not table_exists(session, "gl_actuals"):
        return
    params = {"organization_id": str(organization_id), "stamp": ORIGINAL_STAMP}
    q_table = _quote_ident(table_name)
    has_forecast = session.execute(
        text("select 1 from gl_actuals where organization_id = :organization_id and version = 'Forecast' limit 1"),
        {"organization_id": params["organization_id"]},
    ).first()
    kept = session.execute(
        text(f"select 1 from {q_table} where organization_id = :organization_id and forecast_version_id = :stamp limit 1"),
        params,
    ).first()
    if has_forecast is None or kept is not None:
        return
    values = {
        "version": f"'Forecast:{ORIGINAL_STAMP}'",
        "forecast_version_id": f"'{ORIGINAL_STAMP}'",
        "source_filename": "'Original forecast'",
        "source_row_number": (
            f"(select coalesce(max(source_row_number), 1) from {q_table} where organization_id = :organization_id)"
            " + row_number() over (order by source_row_number)"
        ),
    }
    names = list(columns)
    session.execute(
        text(
            f"insert into {q_table} ({', '.join(_quote_ident(c) for c in names)}) "
            f"select {', '.join(values.get(c, _quote_ident(c)) for c in names)} from {q_table} "
            "where organization_id = :organization_id "
            "and (forecast_version_id is null or trim(cast(forecast_version_id as text)) = '') "
            "and (version is null or lower(trim(cast(version as text))) in ('', 'forecast'))"
        ),
        {"organization_id": params["organization_id"]},
    )


def _replace_pipeline_import(
    session: Session,
    organization_id: uuid.UUID,
    *,
    table_name: str,
    rows: list[dict[str, Any]],
) -> None:
    """Clear what a new pipeline file replaces: the earlier import from the file's first month on.

    Months before the file stay. A saved forecast's copy stays, unless the file is that copy.
    """
    if not rows:
        return
    months: list[str] = []
    stamps: set[str] = set()
    for raw in rows:
        row = {_safe_identifier(k): v for k, v in raw.items() if k}
        month = period_text(row.get("period") or row.get("forecast_period"))
        if month:
            months.append(month)
        stamp = str(row.get("forecast_version_id") or "").strip()
        if stamp:
            stamps.add(stamp)
    q_table = _quote_ident(table_name)
    org = str(organization_id)
    columns = _physical_column_types(session, table_name)
    live = ""
    if "forecast_version_id" in columns:
        live = " and (forecast_version_id is null or trim(cast(forecast_version_id as text)) = '')"
        for stamp in sorted(stamps):
            session.execute(
                text(
                    f"delete from {q_table} where organization_id = :organization_id "
                    "and cast(forecast_version_id as text) = :stamp"
                ),
                {"organization_id": org, "stamp": stamp},
            )
    if not stamps:
        _keep_original_pipeline(session, organization_id, table_name, columns)
    when = next((c for c in (PIPELINE_IMPORT_TABLES[table_name], "period") if c in columns), None)
    if when is None or not months:
        session.execute(text(f"delete from {q_table} where organization_id = :organization_id{live}"), {"organization_id": org})
        return
    session.execute(
        text(
            f"delete from {q_table} where organization_id = :organization_id{live} "
            f"and ({when} is null or substr(cast({when} as text), 1, 7) >= :first_month)"
        ),
        {"organization_id": org, "first_month": min(months)},
    )


def _load_physical_version_csv(
    session: Session,
    organization_id: uuid.UUID,
    *,
    table_name: str,
    filename: Optional[str],
    headers: list[str],
    rows: list[dict[str, str]],
    replace_budget_version_id: Optional[str] = None,
    replace_forecast_version_id: Optional[str] = None,
    replace_forecast_copy_version: Optional[str] = None,
    as_of_period: Optional[str] = None,
) -> int:
    columns = _sync_physical_version_table(session, table_name=table_name, headers=headers)
    column_types = _physical_column_types(session, table_name)
    required_columns = _physical_required_columns(session, table_name)
    version_hint = _version_from_filename(filename)
    extra_columns = _physical_extra_insert_columns(columns, required_columns)
    for target_col in PHYSICAL_REQUIRED_ALIASES.get(table_name, {}):
        # Nullable targets need this too: the CSV that carries only the synonym would
        # otherwise never write the canonical column, leaving it NULL for every row.
        if target_col not in columns and target_col not in extra_columns:
            extra_columns.append(target_col)
    all_insert_columns = [*columns, *extra_columns]
    q_table = _quote_ident(table_name)
    pipeline_import = (
        table_name in PIPELINE_IMPORT_TABLES
        and replace_forecast_version_id is None
        and replace_forecast_copy_version is None
    )
    earlier = False
    if as_of_period and replace_budget_version_id is None and not pipeline_import:
        earlier = _other_month_named(
            session,
            f"select 1 from {q_table} where organization_id = :organization_id "
            "and source_filename like :pattern and source_filename not like :suffix limit 1",
            {
                "organization_id": organization_id,
                "pattern": "% · ____-__",
                "suffix": f"% · {as_of_period}",
            },
        )
    if pipeline_import:
        _replace_pipeline_import(session, organization_id, table_name=table_name, rows=rows)
    else:
        _delete_org_rows(
            session,
            organization_id,
            table_name=table_name,
            replace_budget_version_id=replace_budget_version_id,
            replace_forecast_version_id=replace_forecast_version_id,
            replace_forecast_copy_version=replace_forecast_copy_version,
            as_of_period=as_of_period,
        )
    if not rows:
        return 0
    rows = rows_for_named_close(rows, as_of_period=as_of_period, earlier_load=earlier)
    if not rows:
        return 0

    quoted_columns = [
        "organization_id",
        "source_row_number",
        "source_filename",
        *[_quote_ident(c) for c in all_insert_columns],
    ]
    value_names = [
        ":organization_id",
        ":source_row_number",
        ":source_filename",
        *[f":{c}" for c in all_insert_columns],
    ]
    insert_sql = text(
        f"""
        insert into {q_table} ({", ".join(quoted_columns)})
        values ({", ".join(value_names)})
        """
    )
    # Rows kept for another month still occupy source_row_number. A new month continues after them.
    next_row = session.execute(
        text(
            f"select coalesce(max(source_row_number), 1) from {q_table} "
            "where organization_id = :organization_id"
        ),
        {"organization_id": organization_id},
    ).scalar()
    start_row = max(int(next_row or 1) + 1, 2)
    payloads: list[dict[str, Any]] = []
    for idx, raw in enumerate(rows, start=start_row):
        row_payload: dict[str, Any] = {
            "organization_id": organization_id,
            "source_row_number": idx,
            "source_filename": filename,
        }
        for header in headers:
            if header in MANAGED_COLUMNS:
                continue
            col = _safe_identifier(header)
            if col in columns:
                row_payload[col] = _coerce_physical_value(raw.get(header), column_types.get(col, "text"))
        _apply_physical_required_aliases(
            table_name,
            row_payload,
            raw,
            column_types=column_types,
            required_columns=required_columns,
            version_hint=version_hint,
        )
        if _is_skippable_physical_row(row_payload, required_columns=required_columns):
            continue
        payloads.append(row_payload)

    for i in range(0, len(payloads), 500):
        session.execute(insert_sql, payloads[i : i + 500])
    if table_name in {"actual_headcount_plan", "budget_headcount_plan", "forecast_headcount_plan_upload"}:
        try:
            from app.services.workforce.legacy_headcount import mirror_physical_headcount_upload

            mirror_physical_headcount_upload(
                session,
                organization_id,
                table_name=table_name,
                version_hint=version_hint,
            )
        except Exception:
            # Physical warehouse rows are authoritative; typed mart mirror is optional.
            pass
    return len(payloads)


def _gl_actuals_has_other_period(
    session: Session,
    organization_id: uuid.UUID,
    as_of_period: str,
    version: str,
) -> bool:
    """The original book has this version for another month, even with no load name."""
    return (
        session.execute(
            text(
                "select 1 from gl_actuals "
                "where organization_id = :organization_id "
                "and lower(version) = lower(:version) "
                "and to_char(period, 'YYYY-MM') <> :period "
                "limit 1"
            ),
            {
                "organization_id": organization_id,
                "version": version,
                "period": as_of_period,
            },
        ).first()
        is not None
    )


def _model_has_other_month(session: Session, model: type[Any], organization_id: uuid.UUID, as_of_period: str) -> bool:
    table = model.__table__
    clauses: list[str] = []
    for column in ("load_name", "source_file", "source_filename"):
        if column in table.c:
            clauses.append(f"{column} like :pattern and {column} not like :suffix")
    if not clauses:
        return False
    return _other_month_named(
        session,
        f'select 1 from "{table.name}" where organization_id = :organization_id and ('
        + " or ".join(clauses)
        + ") limit 1",
        {
            "organization_id": organization_id,
            "pattern": "% · ____-__",
            "suffix": f"% · {as_of_period}",
        },
    )


def load_demo_csv_core(
    session: Session,
    organization_id: uuid.UUID,
    content: bytes,
    *,
    filename: Optional[str] = None,
    as_of_period: Optional[str] = None,
) -> LoadResult:
    """Validate and upsert within the current transaction (no commit)."""
    headers, raw_rows = parse_csv(content)
    if not headers:
        return LoadResult(
            None,
            0,
            [],
            header_error={"message": "empty_or_missing_header_row", "received_headers": headers},
        )

    filename_kind = _kind_for_upload(filename, headers)
    physical_table = _physical_version_table_name(filename)
    if physical_table in RETIRED_CASH_TABLES:
        return LoadResult(None, 0, [], header_error={"message": RETIRED_CASH_FILE_MESSAGE, "received_headers": headers})
    if physical_table is not None:
        try:
            loaded_rows = _load_physical_version_csv(
                session,
                organization_id,
                table_name=physical_table,
                filename=filename,
                headers=headers,
                rows=raw_rows,
                as_of_period=as_of_period,
            )
        except (IntegrityError, DBAPIError, SQLAlchemyError) as e:
            session.rollback()
            orig = getattr(e, "orig", None)
            return LoadResult(
                physical_table,
                0,
                [],
                integrity_error=str(orig) if orig is not None else str(e),
                did_upsert=False,
            )
        # Versioned Actual_/Budget_/Forecast_ files land only in physical warehouse tables.
        return LoadResult(physical_table, loaded_rows, did_upsert=True)

    if filename_kind is not None and filename_kind not in KIND_MODEL:
        return _load_raw_warehouse_csv(
            session,
            organization_id,
            csv_kind=filename_kind,
            filename=filename,
            rows=raw_rows,
            as_of_period=as_of_period,
        )

    kind = filename_kind if filename_kind in KIND_MODEL else detect_csv_kind(headers)
    if kind is None:
        raw_kind = filename_kind
        if raw_kind is not None:
            return _load_raw_warehouse_csv(
                session,
                organization_id,
                csv_kind=raw_kind,
                filename=filename,
                rows=raw_rows,
                as_of_period=as_of_period,
            )
        return LoadResult(
            None,
            0,
            [],
            header_error={
                "message": "headers_do_not_match_any_demo_csv",
                "received_headers": headers,
                "mismatch_by_profile": header_mismatch_report(headers),
                "workforce_upload_supported": True,
                "suggested_workforce_kind": detect_csv_kind(headers),
                "suggested_kind_from_filename": _kind_from_filename(filename),
                "demo_csv_build": "workforce-upload-v2",
                "hint": (
                    "Workforce CSVs (Compensation_Bands, Employees, Open_Requisitions, "
                    "Hiring_Ramp_Assumptions, Department_Allocation_Rules) are supported. "
                    "Restart the API if suggested_workforce_kind is null."
                ),
            },
        )

    row_model_cls = ROW_MODELS[kind]
    model = KIND_MODEL[kind]
    version_hint = _version_from_filename(filename)

    from app.services.demo_csv.workforce_csv import preprocess_workforce_upload

    blank_rows = [_blank_to_none({k: v for k, v in raw.items() if k not in MANAGED_COLUMNS}) for raw in raw_rows]
    if kind.startswith("workforce_"):
        blank_rows = preprocess_workforce_upload(kind, headers, blank_rows, version_hint=version_hint)

    payloads: list[dict[str, Any]] = []
    val_errors: list[dict[str, Any]] = []
    for idx, raw in enumerate(blank_rows, start=2):
        clean = _canonicalize_row(kind, raw) if not kind.startswith("workforce_") else raw
        try:
            validated = row_model_cls.model_validate(clean)
        except ValidationError as e:
            val_errors.append({"row_index": idx, "errors": e.errors()})
            continue
        payload = _row_to_payload(kind, validated, version_hint=version_hint)
        payload["organization_id"] = organization_id
        payloads.append(payload)

    if not payloads:
        return LoadResult(kind, 0, val_errors, did_upsert=False)

    warnings: list[dict[str, Any]] = []
    workforce_recompute: dict[str, Any] | None = None
    payloads, dropped = _dedupe_batch_by_pk(model, payloads)
    if dropped:
        # Unique list of keys that appeared more than once
        seen: set[tuple[str, ...]] = set()
        unique_dropped: list[dict[str, Any]] = []
        for item in dropped:
            t = tuple(sorted(item.items()))
            if t not in seen:
                seen.add(t)
                unique_dropped.append(item)
        warnings.append(
            {
                "message": "duplicate_primary_keys_resolved",
                "primary_key_columns": [c.name for c in model.__table__.primary_key.columns],
                "duplicate_keys": unique_dropped[:25],
                "rows_dropped": len(dropped),
                "hint": (
                    "Multiple rows shared the same primary key (e.g. invoice_id). "
                    "The last row in the file was kept. Fix IDs in your CSV if that is wrong."
                ),
            }
        )

    try:
        if kind in ("gl_actuals", "forecast_gl_detail"):
            from app.services.forecast_gl_detail.service import ensure_gl_warehouse_tables

            created_tables = ensure_gl_warehouse_tables(session)
            if created_tables:
                warnings.append(
                    {
                        "message": "gl_warehouse_tables_created",
                        "tables": created_tables,
                        "hint": (
                            "GL mart tables were missing and were created automatically. "
                            "For a full schema, run: cd backend && python -m alembic upgrade head"
                        ),
                    }
                )

        if as_of_period:
            earlier = _model_has_other_month(session, model, organization_id, as_of_period)
            if kind == "gl_actuals":
                earlier = earlier or _gl_actuals_has_other_period(
                    session,
                    organization_id,
                    as_of_period,
                    version_hint or "Actual",
                )
                payloads = gl_payloads_for_close(
                    payloads,
                    as_of_period=as_of_period,
                    earlier_book=earlier,
                    version_hint=version_hint,
                )
            else:
                payloads = rows_for_named_close(
                    payloads,
                    as_of_period=as_of_period,
                    earlier_load=earlier,
                )
        if kind == "gl_actuals" and as_of_period and not val_errors:
            # The file is the month. An earlier row that is not in the file is not part of it.
            session.execute(
                text(
                    """
                    delete from gl_actuals
                    where organization_id = :organization_id
                      and lower(version) = lower(:version)
                      and to_char(period, 'YYYY-MM') = :as_of_period
                    """
                ),
                {
                    "organization_id": organization_id,
                    "version": version_hint or "Actual",
                    "as_of_period": as_of_period,
                },
            )
        _orm_upsert(session, model, payloads)
        if kind == "forecast_gl_detail":
            from app.services.financial_statements.financial_statement_service import table_exists as gl_table_exists
            from app.services.forecast_gl_detail.service import sync_forecast_gl_detail_to_gl_actuals

            synced = sync_forecast_gl_detail_to_gl_actuals(session, organization_id, payloads)
            if synced:
                warnings.append(
                    {
                        "message": "forecast_gl_synced_to_gl_actuals",
                        "rows_synced": synced,
                    }
                )
            elif not gl_table_exists(session, "gl_actuals"):
                warnings.append(
                    {
                        "message": "forecast_gl_saved_without_gl_actuals_sync",
                        "hint": (
                            "Rows were saved to forecast_gl_detail. gl_actuals sync was skipped "
                            "because the table could not be created — run alembic upgrade head."
                        ),
                    }
                )
        if kind.startswith("workforce_"):
            from app.services.workforce.integration import auto_recompute_after_upload

            workforce_recompute = auto_recompute_after_upload(session, organization_id, kind)
            if workforce_recompute:
                warnings.append(
                    {
                        "message": "workforce_auto_recompute",
                        **workforce_recompute,
                    }
                )
    except (IntegrityError, DBAPIError, SQLAlchemyError) as e:
        session.rollback()
        orig = getattr(e, "orig", None)
        return LoadResult(
            kind,
            0,
            val_errors,
            integrity_error=str(orig) if orig is not None else str(e),
            warnings=warnings,
            did_upsert=False,
        )

    return LoadResult(
        kind,
        len(payloads),
        val_errors,
        warnings=warnings,
        workforce_recompute=workforce_recompute,
        did_upsert=True,
    )


def load_demo_csv(
    session: Session,
    organization_id: uuid.UUID,
    content: bytes,
    *,
    filename: Optional[str] = None,
) -> LoadResult:
    res = load_demo_csv_core(session, organization_id, content, filename=filename)
    if res.did_upsert:
        session.commit()
    return res


def load_entity_records(
    session: Session,
    organization_id: uuid.UUID,
    kind: str,
    records: list[dict[str, Any]],
) -> LoadResult:
    """Import JSON/API records using the same validation + upsert path as CSV upload."""
    if kind not in KIND_MODEL:
        return LoadResult(
            None,
            0,
            [],
            header_error={
                "message": "unsupported_entity_type",
                "entity_type": kind,
                "supported": sorted(KIND_MODEL.keys()),
            },
        )
    if not records:
        return LoadResult(kind, 0, [], did_upsert=False)

    headers: list[str] = []
    for record in records:
        for key in record.keys():
            if key not in headers:
                headers.append(str(key))

    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=headers, extrasaction="ignore")
    writer.writeheader()
    for record in records:
        writer.writerow({key: record.get(key, "") for key in headers})

    return load_demo_csv_core(
        session,
        organization_id,
        buf.getvalue().encode("utf-8"),
        filename=f"{kind}.csv",
    )


PROMOTABLE_FORECAST_TABLES: tuple[str, ...] = (
    "forecast_mrr_waterfall",
    "forecast_income_statement",
    "forecast_cash_flow_statement",
    "forecast_balance_sheet",
    "forecast_bookings_summary",
    "forecast_deferred_revenue_waterfall",
    "forecast_gl_detail",
    "forecast_marketing_pipeline",
    "forecast_opportunities",
    "forecast_headcount_plan",
    "forecast_headcount_plan_upload",
    "forecast_pipeline_waterfall",
    "forecast_open_requisitions",
    "forecast_employees",
)

# The version's accounts live on its own ledger copy (gl_actuals, Forecast:<id>). The
# forecast_gl_detail mart has no version and requires a department on every row, so a
# version is never written there.
FORECAST_TABLES_ON_THE_LEDGER = frozenset({"forecast_gl_detail"})

PROMOTABLE_BUDGET_TABLES: tuple[str, ...] = (
    "budget_mrr_waterfall",
    "budget_income_statement",
    "budget_cash_flow_statement",
    "budget_balance_sheet",
    "budget_bookings_summary",
    "budget_marketing_pipeline",
    "budget_commission_schedule",
    "budget_deferred_commissions_rollforward",
    "budget_headcount_plan",
    "budget_employees",
    "budget_open_requisitions",
    "budget_sales_quotas",
    "budget_gl_detail",
)

# One row per person or per seat, with dates of their own. The rest are one or more rows per month.
BUDGET_TABLES_WITHOUT_PERIOD = frozenset({"budget_employees", "budget_open_requisitions"})

# The budget's accounts live on its own ledger copy (gl_actuals, Budget:<id>), the same as the forecast's.
BUDGET_TABLES_ON_THE_LEDGER = frozenset({"budget_gl_detail"})


def load_physical_table_rows(
    session: Session,
    organization_id: uuid.UUID,
    *,
    table_name: str,
    rows: list[dict[str, str]],
    filename: str | None = None,
    replace_budget_version_id: str | None = None,
    replace_forecast_version_id: str | None = None,
    replace_forecast_copy_version: str | None = None,
) -> int:
    """Replace org-scoped rows (only that budget version's rows when given) in a versioned physical table."""
    if not rows:
        return 0
    headers = list(rows[0].keys())
    synthetic_name = filename or f"Forecast_{table_name.removeprefix('forecast_')}.csv"
    return _load_physical_version_csv(
        session,
        organization_id,
        table_name=table_name,
        filename=synthetic_name,
        headers=headers,
        rows=rows,
        replace_budget_version_id=replace_budget_version_id,
        replace_forecast_version_id=replace_forecast_version_id,
        replace_forecast_copy_version=replace_forecast_copy_version,
    )


def promote_forecast_tables(
    session: Session,
    organization_id: uuid.UUID,
    *,
    tables: dict[str, list[dict[str, str]]],
    forecast_version_id: uuid.UUID,
    as_of_period: str,
    row_version: str | None = None,
) -> dict[str, int]:
    """Write forecast rows into physical warehouse tables.

    Approve and Load into warehouse write the reporting copy as
    ``Forecast:<id>`` so it sits beside every version already in reporting.
    """
    org_key = str(organization_id)
    version_key = str(forecast_version_id)
    stored_version = row_version or f"Forecast:{forecast_version_id}"
    loaded: dict[str, int] = {}
    for table_name, raw_rows in tables.items():
        if table_name not in PROMOTABLE_FORECAST_TABLES or table_name in FORECAST_TABLES_ON_THE_LEDGER:
            continue
        rows: list[dict[str, str]] = []
        for raw in raw_rows:
            row = {str(k): "" if v is None else str(v) for k, v in raw.items()}
            scenario = (row.get("version") or "Forecast").strip()
            # Warehouse forecast_* tables must not keep Actual history — that doubles
            # Combined reporting when MRR aggregators sum all rows in the table.
            if scenario.lower() == "actual":
                continue
            row.setdefault("organization_id", org_key)
            row["forecast_version_id"] = version_key
            row.setdefault("as_of_period", as_of_period)
            row["version"] = stored_version
            rows.append(row)
        if rows:
            loaded[table_name] = load_physical_table_rows(
                session,
                organization_id,
                table_name=table_name,
                rows=rows,
                replace_forecast_copy_version=stored_version,
            )
    return loaded


def remove_forecast_copy(session: Session, organization_id: uuid.UUID, forecast_version_id: uuid.UUID) -> None:
    """Delete one version's warehouse rows: its ledger copy and its rows in the forecast tables.

    Every row carries the version's own id, so the original forecast and the other versions stay.
    """
    params = {
        "organization_id": str(organization_id),
        "version_id": str(forecast_version_id),
        "copy_version": f"forecast:{forecast_version_id}".lower(),
    }
    for table_name in (*PROMOTABLE_FORECAST_TABLES, "gl_actuals"):
        columns = _physical_column_types(session, table_name)
        matches = []
        if "forecast_version_id" in columns:
            matches.append("cast(forecast_version_id as text) = :version_id")
        if "version" in columns:
            matches.append("lower(trim(cast(version as text))) = :copy_version")
        if not matches or "organization_id" not in columns:
            continue
        used = {k: v for k, v in params.items() if k == "organization_id" or any(f":{k}" in m for m in matches)}
        session.execute(
            text(
                f"delete from {_quote_ident(table_name)} "
                f"where cast(organization_id as text) = :organization_id and ({' or '.join(matches)})"
            ),
            used,
        )


def promote_budget_tables(
    session: Session,
    organization_id: uuid.UUID,
    *,
    tables: dict[str, list[dict[str, str]]],
    budget_version_id: uuid.UUID,
    as_of_period: str,
) -> dict[str, int]:
    """Write budget rows into physical warehouse tables (budget_*), stamped with the version.

    Rows from other versions and the loaded Budget are kept so versions can be reviewed and compared.
    Reporting reads the book in use until a version is selected.
    """
    org_key = str(organization_id)
    version_key = str(budget_version_id)
    loaded: dict[str, int] = {}
    for table_name, raw_rows in tables.items():
        if table_name not in PROMOTABLE_BUDGET_TABLES or table_name in BUDGET_TABLES_ON_THE_LEDGER:
            continue
        rows: list[dict[str, str]] = []
        for raw in raw_rows:
            row = {str(k): "" if v is None else str(v) for k, v in raw.items()}
            scenario = (row.get("version") or "Budget").strip()
            if scenario.lower() == "actual":
                continue
            if table_name not in BUDGET_TABLES_WITHOUT_PERIOD:
                try:
                    period = to_period(row.get("period") or "")
                except ValueError as exc:
                    raise ValueError(f"{table_name}: row without a valid period ({row.get('period')!r}).") from exc
                row["period"] = period
            row.setdefault("organization_id", org_key)
            row["budget_version_id"] = version_key
            row.setdefault("as_of_period", as_of_period)
            row["version"] = "Budget"
            rows.append(row)
        if rows:
            stem = table_name.removeprefix("budget_")
            loaded[table_name] = load_physical_table_rows(
                session,
                organization_id,
                table_name=table_name,
                rows=rows,
                filename=f"Budget_{stem}.csv",
                replace_budget_version_id=version_key,
            )
    return loaded


# Files relative to backend/demo_data/ — order matches README (FK-safe).
SEED_FILES_IN_ORDER: list[tuple[str, str]] = [
    ("customers.csv", "customers"),
    ("subscriptions.csv", "subscriptions"),
    ("opportunities.csv", "opportunities"),
    ("invoices.csv", "invoices"),
    ("payments.csv", "payments"),
    ("gl_actuals.csv", "gl_actuals"),
    ("headcount_plan.csv", "headcount_plan"),
    ("workforce_compensation_bands.csv", "workforce_compensation_bands"),
    ("workforce_hiring_ramp_assumptions.csv", "workforce_hiring_ramp_assumptions"),
    ("workforce_department_allocation_rules.csv", "workforce_department_allocation_rules"),
    ("workforce_employees.csv", "workforce_employees"),
    ("workforce_open_requisitions.csv", "workforce_open_requisitions"),
    ("vendor_contracts.csv", "vendor_contracts"),
    ("sales_quotas.csv", "sales_quotas"),
    ("commission_plans.csv", "commission_plans"),
    ("mrr_waterfall.csv", "mrr_waterfall"),
]

WORKFORCE_SEED_FILES: list[tuple[str, str]] = [
    ("workforce_compensation_bands.csv", "workforce_compensation_bands"),
    ("workforce_hiring_ramp_assumptions.csv", "workforce_hiring_ramp_assumptions"),
    ("workforce_department_allocation_rules.csv", "workforce_department_allocation_rules"),
    ("workforce_employees.csv", "workforce_employees"),
    ("workforce_open_requisitions.csv", "workforce_open_requisitions"),
]


@dataclass
class SeedFileResult:
    filename: str
    expected_kind: str
    outcome: LoadResult


def seed_demo_csv_folder(session: Session, organization_id: uuid.UUID, folder: Path) -> list[SeedFileResult]:
    """Load every demo CSV in FK order inside a single DB transaction."""
    results: list[SeedFileResult] = []
    try:
        for fname, expected in SEED_FILES_IN_ORDER:
            path = folder / fname
            if not path.is_file():
                raise FileNotFoundError(f"Missing seed file: {path}")
            content = path.read_bytes()
            _assert_seed_profile(parse_csv(content)[0], fname, expected)
            res = load_demo_csv_core(session, organization_id, content, filename=fname)
            if res.header_error or res.integrity_error:
                msg = res.header_error or {"integrity": res.integrity_error}
                raise ValueError(f"{fname}: load failed: {msg}")
            results.append(SeedFileResult(fname, expected, res))
        session.commit()
    except Exception:
        session.rollback()
        raise
    return results


def _assert_seed_profile(headers: list[str], filename: str, expected: str) -> None:
    from app.services.demo_csv.workforce_csv import workforce_kind_from_filename

    detected = detect_csv_kind(headers) or workforce_kind_from_filename(filename)
    if detected != expected:
        raise ValueError(
            f"{filename}: expected demo profile {expected!r}, detected {detected!r}. "
            f"Headers: {headers}"
        )


def seed_workforce_demo_folder(session: Session, organization_id: uuid.UUID, folder: Path) -> list[SeedFileResult]:
    """Load workforce demo CSVs only (no customers/opportunities)."""
    results: list[SeedFileResult] = []
    try:
        for fname, expected in WORKFORCE_SEED_FILES:
            path = folder / fname
            if not path.is_file():
                raise FileNotFoundError(f"Missing seed file: {path}")
            content = path.read_bytes()
            _assert_seed_profile(parse_csv(content)[0], fname, expected)
            res = load_demo_csv_core(session, organization_id, content, filename=fname)
            if res.header_error or res.integrity_error:
                msg = res.header_error or {"integrity": res.integrity_error}
                raise ValueError(f"{fname}: load failed: {msg}")
            results.append(SeedFileResult(fname, expected, res))
        session.commit()
    except Exception:
        session.rollback()
        raise
    return results
