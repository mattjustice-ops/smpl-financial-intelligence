"""Open-month forecast rows at the grain already loaded in the warehouse.

A new forecast version recalculates statements, cash, headcount, people, open reqs,
the marketing pipeline MQLs on the GTM screen, and the department and account GL.
Every other forecast table is exported as it stands, for months after the close.
Months the loaded book does not cover stay empty. Nothing is copied forward.
"""

from __future__ import annotations

import re
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.services.demo_csv.loader import PIPELINE_IMPORT_TABLES, RETIRED_CASH_TABLES
from app.services.forecast_version_service import resolve_reporting_forecast_version_id

_NAME = re.compile(r"^forecast_[a-z0-9_]+$")
_COLUMN = re.compile(r"^[a-z][a-z0-9_]*$")

# Recalculated by the engine. Copying the previous forecast would ignore the new close.
ENGINE_OWNED = frozenset(
    {
        "forecast_mrr_waterfall",
        "forecast_income_statement",
        "forecast_cash_flow_statement",
        "forecast_balance_sheet",
        "forecast_bookings_summary",
        "forecast_headcount_plan_upload",
        "forecast_open_requisitions",
        "forecast_employees",
        "forecast_marketing_pipeline",
        "forecast_gl_detail",
    }
)

# The engine also emits these, but thinner than the loaded book. The book wins.
CARRY_OVER_ENGINE = frozenset(
    {
        "forecast_opportunities",
        "forecast_pipeline_waterfall",
    }
)

_SKIP_EXACT = frozenset(
    {
        "forecast_versions",
        "forecast_file_manifest",
        "forecast_data_dictionary",
        "forecast_dataset_summary",
    }
)

_OMIT_COLUMNS = frozenset({"created_at", "updated_at"})


def is_export_table(name: str) -> bool:
    if not _NAME.match(name or ""):
        return False
    if name in ENGINE_OWNED or name in _SKIP_EXACT or name in RETIRED_CASH_TABLES:
        return False
    if "validation" in name:
        return False
    return True


def period_column(columns: set[str]) -> str | None:
    if "forecast_period" in columns:
        return "forecast_period"
    if "period" in columns:
        return "period"
    return None


def month_key(value: Any) -> str | None:
    if value is None:
        return None
    text_value = str(value).strip()
    if len(text_value) < 7 or text_value[4] != "-":
        return None
    return text_value[:7]


def row_is_open(value: Any, as_of: str) -> bool:
    month = month_key(value)
    return bool(month and month > as_of)


def _stamp(row: dict[str, Any]) -> str:
    return str(row.get("forecast_version_id") or "").strip()


def one_version_rows(rows: list[dict[str, Any]], version_id: str | None) -> list[dict[str, Any]]:
    """Rows of the forecast in use. The original upload counts only when that version has none here.

    Loading a version writes its own stamped copy beside the original upload. Reading
    both would double the pipeline on every new save.
    """
    if not rows or "forecast_version_id" not in rows[0]:
        return rows
    own = [row for row in rows if version_id and _stamp(row) == version_id]
    return own or [row for row in rows if not _stamp(row)]


def newest_import_rows(rows: list[dict[str, Any]], version_id: str | None) -> list[dict[str, Any]]:
    """The pipeline an open forecast works from: the newest import. The forecast in use only when nothing is imported."""
    if not rows or "forecast_version_id" not in rows[0]:
        return rows
    live = [r for r in rows if not _stamp(r) and str(r.get("version") or "").strip().lower() in ("", "forecast")]
    return live or one_version_rows(rows, version_id)


def _day(value: Any) -> str:
    return str(_cell(value) or "")[:10]


def with_snapshot_dates(rows: list[dict[str, Any]], uploaded: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Opportunities with the date their CRM snapshot was taken.

    The file's own ``snapshot_date`` wins. Without one it is the day the file was imported. A version
    saved before this field existed takes the day of the import it was copied from, and stays blank
    when that import has since been replaced.
    """
    imported = {
        (row.get("opportunity_id"), month_key(row.get("forecast_period") or row.get("period"))): row
        for row in uploaded
        if not _stamp(row)
    }
    out = []
    for row in rows:
        taken = _day(row.get("snapshot_date"))
        if not taken:
            source = imported.get((row.get("opportunity_id"), month_key(row.get("forecast_period") or row.get("period"))))
            if source is not None:
                day = _day(source.get("snapshot_date")) or _day(source.get("created_at"))
                taken = day if day <= _day(row.get("created_at")) else ""
        out.append({**{k: v for k, v in row.items() if k not in _OMIT_COLUMNS}, "snapshot_date": taken or None})
    return out


def _cell(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, uuid.UUID):
        return str(value)
    return value


def load_forecast_export_book(
    db: Session,
    organization_id: uuid.UUID,
    as_of: str,
) -> dict[str, list[dict[str, Any]]]:
    """Forecast tables for months after ``as_of``, one list of rows per table.

    A table with no period column is included whole (chart, customers, reps).
    A monthly table contributes only months after the close.
    """
    names = db.execute(
        text(
            """
            select table_name
            from information_schema.tables
            where table_schema = 'public' and table_name like 'forecast_%'
            order by table_name
            """
        )
    ).scalars().all()
    org = str(organization_id)
    in_use = resolve_reporting_forecast_version_id(db, organization_id)
    version_id = str(in_use) if in_use else None
    book: dict[str, list[dict[str, Any]]] = {}
    for name in names:
        if not is_export_table(str(name)):
            continue
        columns = [
            str(col)
            for col in db.execute(
                text(
                    """
                    select column_name
                    from information_schema.columns
                    where table_schema = 'public' and table_name = :name
                    order by ordinal_position
                    """
                ),
                {"name": name},
            ).scalars().all()
            if _COLUMN.match(str(col))
        ]
        if "organization_id" not in columns:
            continue
        deals = name == "forecast_opportunities"
        keep = [col for col in columns if col not in _OMIT_COLUMNS or (deals and col == "created_at")]
        when = period_column(set(keep))
        selected = ", ".join(f'"{col}"' for col in keep)
        rows = db.execute(
            text(f'select {selected} from "{name}" where organization_id = :org'),
            {"org": org},
        ).mappings().all()
        out: list[dict[str, Any]] = []
        for raw in rows:
            item = {col: _cell(raw[col]) for col in keep}
            if when is not None and not row_is_open(item.get(when), as_of):
                continue
            out.append(item)
        pick = newest_import_rows if name in PIPELINE_IMPORT_TABLES else one_version_rows
        out = with_snapshot_dates(pick(out, version_id), out) if deals else pick(out, version_id)
        if out:
            book[str(name)] = out
    return book


def pipeline_views(tables: dict[str, Any], as_of: str) -> dict[str, Any]:
    """The deals and the pipeline book by open month, from one forecast's own rows."""
    from app.services.reporting.pipeline_deals import pipeline_book_from_rows, pipeline_from_rows

    return {
        "opp_pipeline": pipeline_from_rows([], tables.get("forecast_opportunities") or [], as_of=as_of),
        "pipeline_book": pipeline_book_from_rows([], tables.get("forecast_pipeline_waterfall") or [], as_of=as_of),
    }


LIVE_SOURCES = (
    ("Opportunities", "forecast_opportunities"),
    ("Marketing", "forecast_marketing_pipeline"),
    ("Renewals", "forecast_renewal_pipeline"),
    ("Open requisitions", "forecast_open_requisitions"),
)


def live_source_dates(db: Session, organization_id: uuid.UUID) -> list[dict[str, str | None]]:
    """How old the forward-looking imports are. The file's snapshot date, or the day it was imported."""
    from app.services.dashboard.query_utils import _table_columns, table_exists

    out = []
    for label, name in LIVE_SOURCES:
        taken = None
        if table_exists(db, name):
            columns = set(_table_columns(db, name))
            dates = [f"cast({c} as text)" for c in ("snapshot_date", "created_at") if c in columns]
            if dates:
                own = " and forecast_version_id is null" if "forecast_version_id" in columns else ""
                value = f"coalesce({', '.join(dates)})" if len(dates) > 1 else dates[0]
                taken = db.execute(
                    text(f'select max({value}) from "{name}" where organization_id = :org{own}'), {"org": str(organization_id)}
                ).scalar()
        out.append({"label": label, "date": str(taken)[:10] if taken else None})
    return out


def load_newest_pipeline(db: Session, organization_id: uuid.UUID, as_of: str) -> dict[str, Any]:
    """The newest pipeline import for months after ``as_of``, and the day it was taken. Empty when none is loaded."""
    from app.services.dashboard.query_utils import table_exists

    tables: dict[str, list[dict[str, Any]]] = {}
    for name in PIPELINE_IMPORT_TABLES:
        if not table_exists(db, name):
            continue
        rows = db.execute(
            text(f'select * from "{name}" where organization_id = :org'), {"org": str(organization_id)}
        ).mappings().all()
        items = [{k: _cell(v) for k, v in row.items()} for row in rows]
        when = period_column(set(items[0])) if items else None
        tables[name] = [r for r in newest_import_rows(items, None) if when and row_is_open(r.get(when), as_of)]
    dated = with_snapshot_dates(tables.get("forecast_opportunities") or [], tables.get("forecast_opportunities") or [])
    days = [r["snapshot_date"] for r in dated if r["snapshot_date"]]
    return {"snapshot_date": max(days) if days else None, **pipeline_views(tables, as_of)}
