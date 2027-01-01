"""Query helpers for CSV-backed dashboard reporting."""

from __future__ import annotations

import uuid
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.services.reporting.period_utils import scenario_periods, to_period


def decimal_value(value: Any) -> Decimal:
    if value is None or value == "":
        return Decimal("0")
    if isinstance(value, Decimal):
        return value
    if isinstance(value, str):
        cleaned = value.strip().replace("$", "").replace(",", "")
        if not cleaned:
            return Decimal("0")
        if cleaned.startswith("(") and cleaned.endswith(")"):
            cleaned = f"-{cleaned[1:-1]}"
        if cleaned.endswith("%"):
            return Decimal(cleaned[:-1]) / Decimal("100")
        value = cleaned
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return Decimal("0")
    if not parsed.is_finite():
        return Decimal("0")
    return parsed


def value_any(row: dict[str, Any], *keys: str) -> Decimal:
    for key in keys:
        if row.get(key) not in (None, ""):
            return decimal_value(row.get(key))
    return Decimal("0")


def str_any(row: dict[str, Any], *keys: str) -> str | None:
    for key in keys:
        value = row.get(key)
        if value not in (None, ""):
            return str(value)
    return None


def table_exists(db: Session, table_name: str) -> bool:
    from app.services.reporting.read_cache import cached_read

    bind = db.get_bind()
    return cached_read(("table_exists", bind.dialect.name, table_name), lambda: _table_exists(db, table_name))


def _table_exists(db: Session, table_name: str) -> bool:
    bind = db.get_bind()
    if bind.dialect.name == "sqlite":
        return (
            db.execute(
                text("SELECT name FROM sqlite_master WHERE type='table' AND name=:name"),
                {"name": table_name},
            ).scalar()
            is not None
        )
    return db.execute(text("select to_regclass(:name)"), {"name": f"public.{table_name}"}).scalar() is not None


def _table_columns(db: Session, table_name: str) -> set[str]:
    from app.services.reporting.read_cache import cached_read

    bind = db.get_bind()
    return cached_read(("table_columns", bind.dialect.name, table_name), lambda: _table_columns_of(db, table_name))


def _table_columns_of(db: Session, table_name: str) -> set[str]:
    bind = db.get_bind()
    if bind.dialect.name == "sqlite":
        rows = db.execute(text(f'PRAGMA table_info("{table_name}")')).mappings().all()
        return {str(r["name"]) for r in rows}
    rows = db.execute(
        text(
            """
            select column_name
            from information_schema.columns
            where table_schema = 'public' and table_name = :table_name
            """
        ),
        {"table_name": table_name},
    ).scalars()
    return {str(name) for name in rows}


def preferred_table(db: Session, scenario_name: str, suffix: str, fallback: str | None = None) -> str | None:
    versioned = f"{scenario_name.lower()}_{suffix}"
    if table_exists(db, versioned):
        return versioned
    if suffix == "mrr_waterfall" and scenario_name == "Actual" and table_exists(db, "budget_mrr_waterfall"):
        return "budget_mrr_waterfall"
    if fallback and table_exists(db, fallback):
        return fallback
    return None


def _forecast_row_version_clause(params: dict[str, Any]) -> str:
    """Live Forecast rows, plus the approved copy when that version is selected."""
    from app.api.deps.request_context import get_compare_forecast_version

    clause = (
        "(version is null or trim(cast(version as text)) = '' "
        "or lower(trim(cast(version as text))) = 'forecast'"
    )
    chosen = get_compare_forecast_version()
    if chosen and chosen != "loaded":
        params["forecast_copy_version"] = f"forecast:{chosen}".lower()
        clause += " or lower(trim(cast(version as text))) = :forecast_copy_version"
    else:
        clause += " or lower(trim(cast(version as text))) = 'forecast:original'"
    return clause + ")"


def _original_forecast_clause(table_name: str) -> str:
    """Rows of the original forecast. Its own copy once a newer opportunity import is loaded, else the unstamped rows."""
    from app.services.demo_csv.loader import ORIGINAL_STAMP, PIPELINE_IMPORT_TABLES

    plain = "(forecast_version_id is null or trim(cast(forecast_version_id as text)) = '')"
    if table_name not in PIPELINE_IMPORT_TABLES:
        return plain
    own = f"cast(forecast_version_id as text) = '{ORIGINAL_STAMP}'"
    return (
        f'({own} or ({plain} and not exists (select 1 from "{table_name}" _of '
        f"where _of.organization_id = :organization_id and cast(_of.forecast_version_id as text) = '{ORIGINAL_STAMP}')))"
    )


def _forecast_version_predicates(
    db: Session,
    table_name: str,
    organization_id: uuid.UUID,
    columns: set[str],
) -> tuple[list[str], dict[str, Any]]:
    """Build WHERE fragments so reporting never mixes forecast versions."""
    clauses: list[str] = []
    params: dict[str, Any] = {}
    if "forecast_version_id" not in columns:
        return clauses, params

    from app.api.deps.request_context import get_compare_forecast_version

    chosen = get_compare_forecast_version()
    if chosen == "loaded":
        clauses.append(_original_forecast_clause(table_name))
        return clauses, params
    if chosen:
        params["forecast_version_id"] = chosen
        clauses.append("cast(forecast_version_id as text) = :forecast_version_id")
        return clauses, params

    from app.services.forecast_version_service import resolve_reporting_forecast_version_id

    version_id = resolve_reporting_forecast_version_id(db, organization_id)
    if version_id is None:
        # An approved copy is not the book in use. With no loaded final version,
        # reporting stays on the original forecast.
        clauses.append(_original_forecast_clause(table_name))
        return clauses, params
    params["forecast_version_id"] = str(version_id)
    # Prefer rows stamped with the reporting version. Unstamped legacy rows are
    # only used when that version has not been written into the table yet.
    clauses.append(
        f"""(
            cast(forecast_version_id as text) = :forecast_version_id
            or (
                (forecast_version_id is null or cast(forecast_version_id as text) = '')
                and not exists (
                    select 1 from "{table_name}" _fv
                    where _fv.organization_id = :organization_id
                      and cast(_fv.forecast_version_id as text) = :forecast_version_id
                )
            )
        )"""
    )
    return clauses, params


def _budget_version_predicates(
    db: Session,
    columns: set[str],
    organization_id: uuid.UUID,
) -> tuple[list[str], dict[str, Any]]:
    """Read the budget book in use. A comparison selection reads only that version.

    Load keeps every version's rows. The latest load does not become the reporting book.
    """
    if "budget_version_id" not in columns:
        return [], {}
    from app.api.deps.request_context import get_compare_budget_version

    chosen = get_compare_budget_version()
    if chosen == "loaded":
        return ["(budget_version_id is null or trim(cast(budget_version_id as text)) = '')"], {}
    if chosen:
        return ["cast(budget_version_id as text) = :budget_version_id"], {"budget_version_id": chosen}
    if table_exists(db, "organizations"):
        active = db.execute(
            text(
                "select active_budget_version_id from organizations "
                "where cast(id as text) = :organization_id"
            ),
            {"organization_id": str(organization_id)},
        ).scalar()
        if active:
            return ["cast(budget_version_id as text) = :budget_version_id"], {
                "budget_version_id": str(active)
            }
    return ["(budget_version_id is null or trim(cast(budget_version_id as text)) = '')"], {}


def fetch_table_rows(db: Session, table_name: str, organization_id: uuid.UUID) -> list[dict[str, Any]]:
    from app.services.reporting.read_cache import cached_read

    return cached_read(
        ("table_rows", table_name, str(organization_id)),
        lambda: _fetch_table_rows(db, table_name, organization_id),
    )


def _fetch_table_rows(db: Session, table_name: str, organization_id: uuid.UUID) -> list[dict[str, Any]]:
    if not table_exists(db, table_name):
        return []
    params: dict[str, Any] = {"organization_id": str(organization_id)}
    clauses = ["organization_id = :organization_id"]

    if table_name.lower().startswith("forecast_"):
        columns = _table_columns(db, table_name)
        version_clauses, version_params = _forecast_version_predicates(
            db, table_name, organization_id, columns
        )
        clauses.extend(version_clauses)
        params.update(version_params)
        # Actual-labeled rows in forecast_* tables double Combined MRR/ARR math.
        if "version" in columns:
            clauses.append(_forecast_row_version_clause(params))
    elif table_name.lower().startswith("budget_"):
        budget_clauses, budget_params = _budget_version_predicates(
            db, _table_columns(db, table_name), organization_id
        )
        clauses.extend(budget_clauses)
        params.update(budget_params)

    where_sql = " and ".join(clauses)
    rows = db.execute(
        text(f'select * from "{table_name}" where {where_sql}'),
        params,
    ).mappings()
    return [dict(row) for row in rows]


def filter_row(row: dict[str, Any], filters: dict[str, str | None]) -> bool:
    for key, expected in filters.items():
        if expected and str(row.get(key) or "") != expected:
            return False
    return True


def fetch_scenario_rows(
    db: Session,
    organization_id: uuid.UUID,
    *,
    scenario: str,
    suffix: str,
    start_period: str,
    end_period: str,
    fallback: str | None = None,
    period_key: str = "period",
    filters: dict[str, str | None] | None = None,
    marketing_channel: str | None = None,
    region: str | None = None,
    segment: str | None = None,
    owner: str | None = None,
    waterfall_type: str | None = None,
    as_of_period: str | None = None,
) -> list[tuple[str, str, str, dict[str, Any]]]:
    del waterfall_type
    combined_filters = {
        "marketing_channel": marketing_channel,
        "region": region,
        "segment": segment,
        "owner": owner,
    }
    if filters:
        combined_filters.update(filters)
    combined_filters = {k: v for k, v in combined_filters.items() if v}
    wanted = set(scenario_periods(scenario, start_period, end_period, as_of_period=as_of_period))
    out: list[tuple[str, str, str, dict[str, Any]]] = []
    for source_scenario in sorted({item[0] for item in wanted}):
        table_name = preferred_table(db, source_scenario, suffix, fallback=fallback)
        if table_name is None:
            continue
        for row in fetch_table_rows(db, table_name, organization_id):
            if suffix == "opportunities":
                raw_period = (
                    row.get(period_key)
                    or row.get("period")
                    or row.get("close_date")
                    or row.get("actual_close_date")
                    or row.get("forecast_period")
                    or row.get("expected_close_date")
                )
            else:
                raw_period = row.get(period_key) or row.get("forecast_period") or row.get("close_date") or row.get("expected_close_date")
            if not raw_period:
                continue
            try:
                period = to_period(raw_period)
            except (TypeError, ValueError):
                continue
            if (source_scenario, period) not in wanted:
                continue
            if combined_filters and not filter_row(row, combined_filters):
                continue
            out.append((source_scenario, period, table_name, row))
    return out


def commentary_prompts() -> dict[str, str]:
    return {
        "what_changed": "What changed?",
        "variance_drivers": "What drove the variance?",
        "leadership_attention": "What should leadership pay attention to?",
        "movement_drivers": "Which customers/channels drove the movement?",
    }
