"""Forecast version lifecycle routes."""

from __future__ import annotations

import re
import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.forecast_version import ForecastDraftCreate, ForecastPromoteResponse, ForecastVersionOut
from app.services.forecast_export_book import (
    live_source_dates,
    load_forecast_export_book,
    load_newest_pipeline,
    pipeline_views,
)
from app.services.forecast_version_gl import forecast_gl_book
from app.services.forecast_version_service import (
    approve_forecast_version,
    delete_forecast_version,
    get_forecast_version,
    is_loaded,
    is_locked,
    list_forecast_versions,
    lock_forecast_version,
    promote_forecast_version,
    save_forecast_draft,
    stored_forecast_tables,
    unlock_forecast_version,
)

forecast_versions_router = APIRouter(prefix="/forecast/versions", tags=["forecast-versions"])


@forecast_versions_router.get("", response_model=list[ForecastVersionOut])
def get_forecast_versions(
    organization_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> list[ForecastVersionOut]:
    versions = list_forecast_versions(db, organization_id)
    return [ForecastVersionOut.model_validate(v) for v in versions]


@forecast_versions_router.get("/export-book")
def get_forecast_export_book(
    organization_id: uuid.UUID,
    as_of: str,
    db: Session = Depends(get_db),
) -> dict:
    """Open months of the loaded forecast book, at the columns those tables have now."""
    if not re.fullmatch(r"\d{4}-\d{2}", as_of or ""):
        raise HTTPException(status_code=400, detail="as_of must be YYYY-MM")
    tables = load_forecast_export_book(db, organization_id, as_of)
    return {"as_of": as_of, "tables": tables}


@forecast_versions_router.get("/gl-book")
def get_forecast_gl_book(
    organization_id: uuid.UUID,
    as_of: str,
    db: Session = Depends(get_db),
) -> dict:
    """Live Forecast GL rows after the close, including revenue, depreciation, interest, tax, and every balance sheet and cash account. A selected copy does not replace this book."""
    if not re.fullmatch(r"\d{4}-\d{2}", as_of or ""):
        raise HTTPException(status_code=400, detail="as_of must be YYYY-MM")
    return {"as_of": as_of, **forecast_gl_book(db, organization_id, as_of)}


@forecast_versions_router.post("/draft", response_model=ForecastVersionOut)
def create_or_update_forecast_draft(
    organization_id: uuid.UUID,
    body: ForecastDraftCreate,
    db: Session = Depends(get_db),
) -> ForecastVersionOut:
    version = save_forecast_draft(
        db,
        organization_id,
        version_name=body.version_name,
        as_of_period=body.as_of_period,
        horizon=body.horizon,
        levers=body.levers,
        req_active=body.req_active,
        results=body.results,
        tables=body.tables,
        version_id=body.version_id,
    )
    return ForecastVersionOut.model_validate(version)


@forecast_versions_router.get("/newest-pipeline")
def get_newest_pipeline(
    organization_id: uuid.UUID,
    as_of: str,
    db: Session = Depends(get_db),
) -> dict:
    """The opportunities an open forecast works from: the newest import, for months after the close."""
    if not re.fullmatch(r"\d{4}-\d{2}", as_of or ""):
        raise HTTPException(status_code=400, detail="as_of must be YYYY-MM")
    return {
        "as_of": as_of,
        "sources": live_source_dates(db, organization_id),
        **load_newest_pipeline(db, organization_id, as_of),
    }


@forecast_versions_router.get("/{version_id}/export")
def export_version(
    organization_id: uuid.UUID,
    version_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> dict:
    """The tables stored on a saved version, so they can be downloaded or loaded again."""
    version = get_forecast_version(db, organization_id, version_id)
    tables = stored_forecast_tables(version)
    return {
        "id": str(version.id),
        "version_name": version.version_name,
        "status": version.status if is_loaded(version) or not is_locked(version) else "locked",
        "as_of_period": version.as_of_period,
        "horizon": version.horizon,
        "levers": version.levers,
        "req_active": version.req_active,
        "tables": tables,
        "pipeline": pipeline_views(tables, version.as_of_period or ""),
    }


@forecast_versions_router.delete("/{version_id}")
def delete_version(
    organization_id: uuid.UUID,
    version_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> dict[str, str]:
    """Remove a saved forecast and its warehouse copy. The forecast in use is refused."""
    name = delete_forecast_version(db, organization_id, version_id)
    return {"deleted": name}


@forecast_versions_router.post("/{version_id}/lock", response_model=ForecastVersionOut)
def lock_version(
    organization_id: uuid.UUID,
    version_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> ForecastVersionOut:
    return ForecastVersionOut.model_validate(lock_forecast_version(db, organization_id, version_id))


@forecast_versions_router.post("/{version_id}/unlock", response_model=ForecastVersionOut)
def unlock_version(
    organization_id: uuid.UUID,
    version_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> ForecastVersionOut:
    return ForecastVersionOut.model_validate(unlock_forecast_version(db, organization_id, version_id))


@forecast_versions_router.post("/{version_id}/approve", response_model=ForecastVersionOut)
def approve_version(
    organization_id: uuid.UUID,
    version_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> ForecastVersionOut:
    version = approve_forecast_version(db, organization_id, version_id)
    return ForecastVersionOut.model_validate(version)


@forecast_versions_router.post("/{version_id}/promote", response_model=ForecastPromoteResponse)
def promote_version(
    organization_id: uuid.UUID,
    version_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> ForecastPromoteResponse:
    version = promote_forecast_version(db, organization_id, version_id)
    return ForecastPromoteResponse(version=ForecastVersionOut.model_validate(version))
