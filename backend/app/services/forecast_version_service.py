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
from app.services.demo_csv.loader import PROMOTABLE_FORECAST_TABLES, promote_forecast_tables
from app.services.forecast_waterfall_movements import normalize_forecast_waterfall_tables
from app.services.reporting.engine_ledger import ledger_version_names, post_engine_ledger, snapshot_gl_version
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


def get_active_forecast_version(db: Session, org: Organization) -> ForecastVersion | None:
    """Return the org's active final forecast, else the most recently promoted final."""
    if org.active_forecast_version_id is not None:
        version = db.get(ForecastVersion, org.active_forecast_version_id)
        if (
            version is not None
            and version.organization_id == org.id
            and version.status == "final"
        ):
            return version
    return db.scalars(
        select(ForecastVersion)
        .where(
            ForecastVersion.organization_id == org.id,
            ForecastVersion.status == "final",
        )
        .order_by(
            ForecastVersion.promoted_at.desc().nulls_last(),
            ForecastVersion.created_at.desc(),
        )
        .limit(1)
    ).first()


def forecast_compare_choices(db: Session, org: Organization) -> list[dict[str, Any]]:
    """Versions reporting can open. Approved versions first. The book in use stays on the list."""
    active = get_active_forecast_version(db, org)
    present = ledger_version_names(db, org.id)
    choices: list[dict[str, Any]] = []
    if active is None or "Forecast:loaded" in present:
        choices.append({"id": "loaded", "name": "Forecast", "in_use": active is None, "approved": True})
    rows = db.scalars(
        select(ForecastVersion)
        .where(ForecastVersion.organization_id == org.id)
        .order_by(
            ForecastVersion.approved_at.desc().nulls_last(),
            ForecastVersion.promoted_at.desc().nulls_last(),
        )
    ).all()
    for row in rows:
        in_use = bool(active and active.id == row.id)
        approved = row.approved_at is not None
        readable = in_use or f"Forecast:{row.id}" in present
        if readable and (approved or in_use):
            choices.append({
                "id": str(row.id),
                "name": row.version_name,
                "in_use": in_use,
                "approved": approved,
            })
    if not choices:
        choices.append({"id": "loaded", "name": "Forecast", "in_use": True, "approved": True})
    return choices


def resolve_reporting_forecast_version_id(
    db: Session,
    organization_id: uuid.UUID,
) -> uuid.UUID | None:
    """Forecast version UUID reporting should use (active / most recent final)."""
    org = db.get(Organization, organization_id)
    if org is None:
        return None
    active = get_active_forecast_version(db, org)
    return active.id if active else None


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
        if version.status == "final":
            raise HTTPException(status_code=409, detail="Cannot edit a final forecast version.")
        version.approved_at = None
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
    org, _user_id = require_org_promoter(db, organization_id)
    get_organization_or_404(db, organization_id, module="forecast_engine")
    version = get_forecast_version(db, organization_id, version_id)

    if version.status == "final":
        raise HTTPException(status_code=409, detail="Version is already final.")
    if version.approved_at is None:
        raise HTTPException(status_code=409, detail="Approve this forecast version before promoting it.")

    tables_payload = _extract_tables_from_version(version)
    if not tables_payload:
        raise HTTPException(
            status_code=400,
            detail="No forecast table data on this version. Save a draft with table rows before promoting.",
        )

    for prior in db.scalars(
        select(ForecastVersion).where(
            ForecastVersion.organization_id == organization_id,
            ForecastVersion.status == "final",
        )
    ).all():
        prior.status = "superseded"
        db.add(prior)

    outgoing = org.active_forecast_version_id
    present = ledger_version_names(db, organization_id)
    if outgoing:
        snapshot_gl_version(db, organization_id, source="Forecast", snapshot=f"Forecast:{outgoing}")
    elif "Forecast:loaded" not in present:
        snapshot_gl_version(db, organization_id, source="Forecast", snapshot="Forecast:loaded")

    loaded = promote_forecast_tables(
        db,
        organization_id,
        tables=tables_payload,
        forecast_version_id=version.id,
        as_of_period=version.as_of_period,
    )
    posted = post_engine_ledger(
        db,
        organization_id,
        "Forecast",
        tables_payload,
        income_table="forecast_income_statement",
        balance_table="forecast_balance_sheet",
        cash_flow_table="forecast_cash_flow_statement",
    )
    if posted:
        loaded["gl_actuals"] = posted
        snapshot_gl_version(db, organization_id, source="Forecast", snapshot=f"Forecast:{version.id}")

    # The board runs its own checks when it loads. Rebuilding that package here
    # blocked on marketing warnings and ran past the page's time limit.
    version.status = "final"
    version.promoted_at = datetime.now(timezone.utc)
    version.table_manifest = sorted(loaded.keys())
    db.add(version)

    org.active_forecast_version_id = version.id
    db.add(org)
    db.commit()
    db.refresh(version)
    return version


def approve_forecast_version(
    db: Session,
    organization_id: uuid.UUID,
    version_id: uuid.UUID,
) -> ForecastVersion:
    """Mark a saved forecast approved and write the copy reporting reads. The book in use stays."""
    require_org_promoter(db, organization_id)
    get_organization_or_404(db, organization_id, module="forecast_engine")
    version = get_forecast_version(db, organization_id, version_id)
    tables_payload = _extract_tables_from_version(version)
    if not tables_payload:
        raise HTTPException(
            status_code=400,
            detail="No forecast table data on this version. Save the draft before approving it.",
        )
    promote_forecast_tables(
        db,
        organization_id,
        tables=tables_payload,
        forecast_version_id=version.id,
        as_of_period=version.as_of_period,
        row_version=f"Forecast:{version.id}",
    )
    post_engine_ledger(
        db,
        organization_id,
        f"Forecast:{version.id}",
        tables_payload,
        income_table="forecast_income_statement",
        balance_table="forecast_balance_sheet",
        cash_flow_table="forecast_cash_flow_statement",
    )
    version.approved_at = datetime.now(timezone.utc)
    db.add(version)
    db.commit()
    db.refresh(version)
    from app.services.reporting.outlook_cache import forget_outlook

    forget_outlook(organization_id)
    return version


def delete_forecast_version(
    db: Session,
    organization_id: uuid.UUID,
    version_id: uuid.UUID,
) -> str:
    """Remove a saved forecast copy. The loaded warehouse book is left in place."""
    org, _user_id = require_org_promoter(db, organization_id)
    version = get_forecast_version(db, organization_id, version_id)
    active = get_active_forecast_version(db, org)
    if active is not None and active.id == version.id:
        raise HTTPException(
            status_code=409,
            detail="This forecast is in use. The warehouse still reads it, so it stays until a different forecast is loaded.",
        )
    name = version.version_name
    db.delete(version)
    db.commit()
    return name


def stored_forecast_tables(version: ForecastVersion) -> dict[str, list[dict[str, Any]]]:
    """Tables saved on a version, ready to export or load back into the warehouse."""
    results = version.results or {}
    raw_tables = results.get("tables") if isinstance(results, dict) else None
    if not isinstance(raw_tables, dict):
        return {}
    out: dict[str, list[dict[str, Any]]] = {}
    for table_name, rows in raw_tables.items():
        if not isinstance(table_name, str) or not table_name.startswith("forecast_"):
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
