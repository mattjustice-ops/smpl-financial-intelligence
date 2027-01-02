"""Tabs sandbox import. Reads Tabs. Does not post back."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.services.reporting.outlook_cache import forget_outlook
from app.services.tabs.client import TabsError
from app.services.tabs.sandbox_import import import_tabs_dataset, remove_sandbox_load

tabs_router = APIRouter(prefix="/integrations/tabs", tags=["tabs"])


class TabsImportRequest(BaseModel):
    dataset: str = Field(..., max_length=64)
    as_of_period: str = Field(..., min_length=7, max_length=7)


class TabsRemoveRequest(BaseModel):
    dataset: str | None = Field(default=None, max_length=64)
    as_of_period: str = Field(..., min_length=7, max_length=7)
    scope: str = Field(default="name", max_length=16)


@tabs_router.post("/import")
def tabs_import(body: TabsImportRequest, db: Session = Depends(get_db)) -> dict:
    try:
        loaded = import_tabs_dataset(db, dataset=body.dataset, as_of_period=body.as_of_period)
        forget_outlook()
        return loaded
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except TabsError as exc:
        raise HTTPException(status_code=502, detail=f"Tabs could not be read ({exc.status}).") from exc


@tabs_router.post("/remove")
def tabs_remove(body: TabsRemoveRequest, db: Session = Depends(get_db)) -> dict:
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
