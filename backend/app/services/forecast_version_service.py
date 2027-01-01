"""Forecast version lifecycle — drafts, promote-to-final, active registry."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps.request_context import get_request_user_id
from app.models.forecast_version import ForecastVersion
from app.models.organization import Organization
from app.services.auth.service import AuthService
from app.services.demo_csv.loader import (
    PROMOTABLE_FORECAST_TABLES,
    RETIRED_CASH_TABLES,
    promote_forecast_tables,
    remove_forecast_copy,
)
from app.services.forecast_waterfall_movements import normalize_forecast_waterfall_tables
from app.services.forecast_version_gl import version_detail_problems, write_version_gl_detail
from app.services.reporting.engine_ledger import ledger_version_names, post_engine_ledger
from app.services.organizations import get_organization_or_404
from app.services.reporting.org_reporting_settings import resolve_org_reporting_window


PROMOTER_ROLES = frozenset({"admin", "owner"})


def require_org_promoter(db: Session, organization_id: uuid.UUID) -> tuple[Organization, uuid.UUID]:
    user_id = get_request_user_id()
    if user_id is None:
        raise HTTPException(status_code=401, detail="Authentication required to modify forecast versions.")
    auth = AuthService(db)
    member_org = auth.get_member(user_id=user_id, organization_id=organization_id)
    if member_org is None:
        raise HTTPException(status_code=403, detail="You do not have access to this organization.")
    member, org = member_org
    if member.role not in PROMOTER_ROLES:
        raise HTTPException(status_code=403, detail="Only organization admins can save or promote forecast versions.")
    return org, user_id


def list_forecast_versions(db: Session, organization_id: uuid.UUID) -> list[ForecastVersion]:
    get_organization_or_404(db, organization_id, module="forecast_engine")
    return list(
        db.scalars(
            select(ForecastVersion)
            .where(ForecastVersion.organization_id == organization_id)
            .order_by(
                ForecastVersion.approved_at.desc().nulls_last(),
                ForecastVersion.updated_at.desc(),
            )
        ).all()
    )


def get_forecast_version(db: Session, organization_id: uuid.UUID, version_id: uuid.UUID) -> ForecastVersion:
    get_organization_or_404(db, organization_id, module="forecast_engine")
    version = db.get(ForecastVersion, version_id)
    if version is None or version.organization_id != organization_id:
        raise HTTPException(status_code=404, detail="Forecast version not found.")
    return version


ORIGINAL_FORECAST_NAME = "Original forecast"
LOCKED_STATUS = "locked"


def is_locked(version: ForecastVersion) -> bool:
    """Only an unlocked draft can be changed. An approved or loaded version is always locked."""
    return version.status != "draft" or version.approved_at is not None


def is_loaded(version: ForecastVersion) -> bool:
    return version.promoted_at is not None or version.status == "final"


def get_active_forecast_version(db: Session, org: Organization) -> ForecastVersion | None:
    """Return the forecast reporting is using. A later load does not become that book."""
    if org.active_forecast_version_id is None:
        return None
    version = db.get(ForecastVersion, org.active_forecast_version_id)
    if version is not None and version.organization_id == org.id:
        return version
    return None


def latest_loaded_forecast_version(db: Session, org: Organization) -> ForecastVersion | None:
    """The latest approved forecast Load wrote onto its own ledger. None when none is loaded."""
    present = ledger_version_names(db, org.id)
    rows = db.scalars(
        select(ForecastVersion)
        .where(
            ForecastVersion.organization_id == org.id,
            ForecastVersion.promoted_at.is_not(None),
        )
        .order_by(ForecastVersion.promoted_at.desc())
    ).all()
    for row in rows:
        if f"Forecast:{row.id}" in present:
            return row
    return None


def reporting_forecast_version_id(db: Session, org: Organization) -> str | None:
    """Forecast ledger reporting reads. An engine copy, never the unstamped Forecast book."""
    active = get_active_forecast_version(db, org)
    if active is not None:
        return str(active.id)
    loaded = latest_loaded_forecast_version(db, org)
    return str(loaded.id) if loaded is not None else None


def forecast_compare_choices(db: Session, org: Organization) -> list[dict[str, Any]]:
    """Versions reporting can open: approved versions loaded into the warehouse, then the original forecast.

    A draft, a locked version, and an approved version that is not loaded show only in the Forecast Engine.

    The original forecast is the unstamped book. It covers the months before a later version starts, so an earlier
    close can be tied out against it. It is a choice, never the default while a version is loaded.
    """
    active = get_active_forecast_version(db, org)
    reporting_id = reporting_forecast_version_id(db, org)
    present = ledger_version_names(db, org.id)
    choices: list[dict[str, Any]] = []
    rows = db.scalars(
        select(ForecastVersion)
        .where(ForecastVersion.organization_id == org.id)
        .order_by(
            ForecastVersion.approved_at.desc().nulls_last(),
            ForecastVersion.promoted_at.desc().nulls_last(),
        )
    ).all()
    for row in rows:
        in_use = bool(reporting_id and reporting_id == str(row.id))
        approved = row.approved_at is not None
        loaded = f"Forecast:{row.id}" in present and is_loaded(row)
        if in_use or (loaded and (approved or (active and active.id == row.id))):
            choices.append({
                "id": str(row.id),
                "name": row.version_name,
                "in_use": in_use,
                "approved": approved,
            })
    if "Forecast" in present:
        choices.append({"id": "loaded", "name": ORIGINAL_FORECAST_NAME, "in_use": reporting_id is None, "approved": True})
    return choices


def resolve_reporting_forecast_version_id(
    db: Session,
    organization_id: uuid.UUID,
) -> uuid.UUID | None:
    """Forecast version UUID reporting should use. None means the unstamped book in use."""
    org = db.get(Organization, organization_id)
    if org is None:
        return None
    active = get_active_forecast_version(db, org)
    return active.id if active else None


def _require_version_detail(tables: dict[str, list[dict[str, Any]]]) -> None:
    """A version reaches reporting on its own department and account rows, never on statement totals."""
    problems = version_detail_problems(tables)
    if problems:
        shown = " ".join(problems[:5])
        more = f" And {len(problems) - 5} more." if len(problems) > 5 else ""
        raise HTTPException(
            status_code=409,
            detail=f"{shown}{more} Open this version in the Forecast Engine and save it again.",
        )


def save_forecast_draft(
    db: Session,
    organization_id: uuid.UUID,
    *,
    version_name: str,
    as_of_period: str | None = None,
    horizon: str | None = None,
    levers: dict[str, Any] | None = None,
    req_active: dict[str, Any] | None = None,
    results: dict[str, Any] | None = None,
    tables: dict[str, list[dict[str, Any]]] | None = None,
    version_id: uuid.UUID | None = None,
) -> ForecastVersion:
    org, user_id = require_org_promoter(db, organization_id)
    get_organization_or_404(db, organization_id, module="forecast_engine")
    as_of, _, _ = resolve_org_reporting_window(db, org, as_of_period=as_of_period)

    if version_id:
        version = get_forecast_version(db, organization_id, version_id)
        if is_loaded(version):
            raise HTTPException(status_code=409, detail="Cannot edit a forecast version that is loaded into the warehouse.")
        if is_locked(version):
            raise HTTPException(status_code=409, detail="This forecast version is locked. Unlock it before saving changes.")
    else:
        version = ForecastVersion(
            organization_id=organization_id,
            version_name=version_name.strip(),
            status="draft",
            as_of_period=as_of,
            created_by_user_id=user_id,
        )
        db.add(version)

    version.version_name = version_name.strip()
    version.horizon = horizon
    version.as_of_period = as_of
    version.levers = levers
    version.req_active = req_active
    version.results = results
    if tables:
        version.table_manifest = sorted(tables.keys())
        version.results = {**(version.results or {}), "tables": tables}
    db.flush()
    db.commit()
    db.refresh(version)
    return version


def promote_forecast_version(
    db: Session,
    organization_id: uuid.UUID,
    version_id: uuid.UUID,
) -> ForecastVersion:
    require_org_promoter(db, organization_id)
    get_organization_or_404(db, organization_id, module="forecast_engine")
    version = get_forecast_version(db, organization_id, version_id)

    if version.promoted_at is not None or version.status == "final":
        raise HTTPException(status_code=409, detail="This forecast version is already loaded into the warehouse.")
    if version.approved_at is None:
        raise HTTPException(status_code=409, detail="Approve this forecast version before promoting it.")

    tables_payload = _extract_tables_from_version(version)
    if not tables_payload:
        raise HTTPException(
            status_code=400,
            detail="No forecast table data on this version. Save a draft with table rows before promoting.",
        )
    _require_version_detail(tables_payload)

    copy_name = f"Forecast:{version.id}"
    loaded = promote_forecast_tables(
        db,
        organization_id,
        tables=tables_payload,
        forecast_version_id=version.id,
        as_of_period=version.as_of_period,
        row_version=copy_name,
    )
    posted = post_engine_ledger(
        db,
        organization_id,
        copy_name,
        tables_payload,
        income_table="forecast_income_statement",
        balance_table="forecast_balance_sheet",
        cash_flow_table="forecast_cash_flow_statement",
    )
    detailed = write_version_gl_detail(db, organization_id, copy_name, tables_payload)
    if posted or detailed:
        loaded["gl_actuals"] = posted + detailed

    # Keep this copy beside every version already in reporting. Do not change the book in use.
    version.status = "final"
    version.promoted_at = datetime.now(timezone.utc)
    version.table_manifest = sorted(loaded.keys())
    db.add(version)
    db.commit()
    db.refresh(version)
    from app.services.reporting.outlook_cache import forget_outlook

    forget_outlook(organization_id)
    return version


def lock_forecast_version(db: Session, organization_id: uuid.UUID, version_id: uuid.UUID) -> ForecastVersion:
    """Stop changes to a saved version until someone unlocks it."""
    require_org_promoter(db, organization_id)
    version = get_forecast_version(db, organization_id, version_id)
    if version.status == "draft":
        version.status = LOCKED_STATUS
        db.add(version)
        db.commit()
        db.refresh(version)
    return version


def unlock_forecast_version(db: Session, organization_id: uuid.UUID, version_id: uuid.UUID) -> ForecastVersion:
    """Open a locked version for changes. An approval is cleared, so the changed version is approved again."""
    require_org_promoter(db, organization_id)
    version = get_forecast_version(db, organization_id, version_id)
    if is_loaded(version):
        raise HTTPException(
            status_code=409,
            detail="This forecast version is loaded into the warehouse and cannot be unlocked. Create a new version from it.",
        )
    version.status = "draft"
    version.approved_at = None
    db.add(version)
    db.commit()
    db.refresh(version)
    return version


def approve_forecast_version(
    db: Session,
    organization_id: uuid.UUID,
    version_id: uuid.UUID,
) -> ForecastVersion:
    """Approve and lock a saved forecast so it can be loaded. Reporting reads it once it is loaded."""
    require_org_promoter(db, organization_id)
    get_organization_or_404(db, organization_id, module="forecast_engine")
    version = get_forecast_version(db, organization_id, version_id)
    if is_loaded(version):
        raise HTTPException(status_code=409, detail="This forecast version is already loaded into the warehouse.")
    tables_payload = _extract_tables_from_version(version)
    if not tables_payload:
        raise HTTPException(
            status_code=400,
            detail="No forecast table data on this version. Save the draft before approving it.",
        )
    _require_version_detail(tables_payload)
    version.status = LOCKED_STATUS
    version.approved_at = datetime.now(timezone.utc)
    db.add(version)
    db.commit()
    db.refresh(version)
    return version


def delete_forecast_version(
    db: Session,
    organization_id: uuid.UUID,
    version_id: uuid.UUID,
) -> str:
    """Remove a saved forecast and, when it was loaded, its warehouse copy.

    The forecast in use stays, and so does one a closed month was finalized with: that month opens on it.
    """
    from app.services.close_context.close_plans import months_finalized_with
    from app.services.reporting.outlook_cache import forget_outlook

    org, _user_id = require_org_promoter(db, organization_id)
    version = get_forecast_version(db, organization_id, version_id)
    if reporting_forecast_version_id(db, org) == str(version.id):
        raise HTTPException(
            status_code=409,
            detail="This forecast is in use. The warehouse still reads it, so it stays.",
        )
    months = months_finalized_with(db, organization_id, str(version.id))
    if months:
        raise HTTPException(
            status_code=409,
            detail=f"{', '.join(months)} closed on this forecast and still opens on it, so it stays.",
        )
    if is_locked(version) and not is_loaded(version):
        raise HTTPException(status_code=409, detail="This forecast version is locked. Unlock it before deleting it.")
    name = version.version_name
    # An older approval wrote a copy without a load, so the copy is cleared for a draft too.
    remove_forecast_copy(db, organization_id, version.id)
    db.delete(version)
    db.commit()
    forget_outlook(organization_id)
    return name


def stored_forecast_tables(version: ForecastVersion) -> dict[str, list[dict[str, Any]]]:
    """Tables saved on a version, ready to export or load back into the warehouse."""
    results = version.results or {}
    raw_tables = results.get("tables") if isinstance(results, dict) else None
    if not isinstance(raw_tables, dict):
        return {}
    out: dict[str, list[dict[str, Any]]] = {}
    for table_name, rows in raw_tables.items():
        if not isinstance(table_name, str) or not table_name.startswith("forecast_") or table_name in RETIRED_CASH_TABLES:
            continue
        if not isinstance(rows, list):
            continue
        out[table_name] = [row for row in rows if isinstance(row, dict)]
    levers = version.levers if isinstance(getattr(version, "levers", None), dict) else None
    return normalize_forecast_waterfall_tables(out, levers)


def _extract_tables_from_version(version: ForecastVersion) -> dict[str, list[dict[str, str]]]:
    results = version.results or {}
    raw_tables = results.get("tables") if isinstance(results, dict) else None
    if not isinstance(raw_tables, dict):
        return {}
    out: dict[str, list[dict[str, Any]]] = {}
    for table_name, rows in raw_tables.items():
        if table_name not in PROMOTABLE_FORECAST_TABLES or not isinstance(rows, list):
            continue
        out[table_name] = [row for row in rows if isinstance(row, dict)]
    levers = version.levers if isinstance(getattr(version, "levers", None), dict) else None
    normalized = normalize_forecast_waterfall_tables(out, levers)
    extracted: dict[str, list[dict[str, str]]] = {}
    for table_name, rows in normalized.items():
        if table_name not in PROMOTABLE_FORECAST_TABLES:
            continue
        extracted[table_name] = [
            {str(k): "" if v is None else str(v) for k, v in row.items()}
            for row in rows
            if isinstance(row, dict)
        ]
    return extracted
