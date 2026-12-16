"""Rillet sandbox import. Reads Rillet. Does not post back."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.services.reporting.outlook_cache import forget_outlook
from app.services.rillet.client import RilletError
from app.services.rillet.sandbox_import import import_rillet_dataset, remove_sandbox_load

rillet_router = APIRouter(prefix="/integrations/rillet", tags=["rillet"])


class RilletImportRequest(BaseModel):
    dataset: str = Field(..., max_length=64)
    as_of_period: str = Field(..., min_length=7, max_length=7)


class RilletRemoveRequest(BaseModel):
    dataset: str | None = Field(default=None, max_length=64)
    as_of_period: str = Field(..., min_length=7, max_length=7)
    scope: str = Field(default="name", max_length=16)


@rillet_router.post("/import")
def rillet_import(body: RilletImportRequest, db: Session = Depends(get_db)) -> dict:
    try:
        loaded = import_rillet_dataset(db, dataset=body.dataset, as_of_period=body.as_of_period)
        forget_outlook()
        return loaded
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RilletError as exc:
        raise HTTPException(status_code=502, detail=f"Rillet could not be read ({exc.status}).") from exc


@rillet_router.post("/remove")
def rillet_remove(body: RilletRemoveRequest, db: Session = Depends(get_db)) -> dict:
    try:
        removed = remove_sandbox_load(
            db,
            dataset=body.dataset,
            as_of_period=body.as_of_period,
            scope=body.scope,
        )
        forget_outlook()
        return removed
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
