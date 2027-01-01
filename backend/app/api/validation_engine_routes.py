"""Validation Engine API — Monthly Align Allow + GL mapping queue (owner surface)."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.services.organizations import get_organization_or_404
from app.services.validation_engine import (
    assert_import_mapping_clear,
    get_validation_status,
    map_account,
    record_allow,
    revoke_allow,
    save_commentary,
    seed_demo_mapping_queue_if_empty,
    sync_mapping_queue_from_gl_actuals,
    unmap_account,
    upsert_mapping_queue,
)

validation_engine_router = APIRouter(prefix="/validation-engine", tags=["validation-engine"])


class ClosePlans(BaseModel):
    """The forecast and budget picked on the screen. Blank is the version in use."""

    forecast_version_id: str | None = None
    budget_version_id: str | None = None


class AllowRequest(BaseModel):
    allowed_by: str = Field(..., min_length=1, max_length=256)
    notes: str | None = Field(default=None, max_length=2000)
    plans: ClosePlans | None = None


class RevokeRequest(BaseModel):
    revoked_by: str | None = Field(default=None, max_length=256)


class MapAccountRequest(BaseModel):
    account_id: str = Field(..., min_length=1, max_length=128)
    mapped_to: str = Field(..., min_length=1, max_length=64)
    mapped_by: str | None = Field(default=None, max_length=256)


class UnmapAccountRequest(BaseModel):
    account_id: str = Field(..., min_length=1, max_length=128)
    unmapped_by: str | None = Field(default=None, max_length=256)


class UpsertQueueRequest(BaseModel):
    items: list[dict[str, Any]] = Field(default_factory=list)


class CommentaryRequest(BaseModel):
    reviews: dict[str, Any] = Field(default_factory=dict)
    edits: dict[str, str] = Field(default_factory=dict)
    additions: dict[str, str] = Field(default_factory=dict)
    previous: dict[str, str] = Field(default_factory=dict)
    approve: bool = False
    reviewed_by: str | None = Field(default=None, max_length=256)


@validation_engine_router.get("/cash-bridge-residual")
def cash_bridge_residual(
    organization_id: uuid.UUID = Query(...),
    as_of_period: str = Query(..., min_length=7, max_length=7),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Named cash-bridge lines, residual, and how to clear C4 without a plug."""
    get_organization_or_404(db, organization_id)
    from app.services.warehouse.cash_bridge_residual import bridge_residual_breakdown

    return bridge_residual_breakdown(db, organization_id, as_of_period)


@validation_engine_router.get("/status")
def validation_status(
    organization_id: uuid.UUID = Query(...),
    as_of_period: str = Query(..., min_length=7, max_length=7),
    seed_demo_queue: bool = Query(default=False),
    sync_from_gl: bool = Query(
        default=False,
        description=(
            "Merge unclassified gl_actuals into the mapping queue. "
            "Default off so stamp/poll/refresh stay fast; use POST /mapping/sync-from-gl "
            "or sync_from_gl=true when opening Mapping."
        ),
    ),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    get_organization_or_404(db, organization_id)
    if seed_demo_queue:
        try:
            return seed_demo_mapping_queue_if_empty(db, organization_id, as_of_period)
        except ValueError as exc:
            if str(exc) == "no_freeze_pack":
                from app.services.close_context.freeze_blob_service import (
                    get_freeze_rebuild_status,
                )

                return {
                    "organization_id": str(organization_id),
                    "as_of_period": as_of_period,
                    "freeze_status": None,
                    "freeze_built_at": None,
                    "freeze_rebuild": get_freeze_rebuild_status(
                        organization_id, as_of_period, db=db
                    ),
                    "allowed": False,
                    "mapping_queue": [],
                    "mapping_open_count": 0,
                    "mapping_material_open_count": 0,
                    "import_hard_id_blocked": False,
                    "monthly_align": {
                        "ties": "owner_reviews_in_engine",
                        "mapping_clear": True,
                        "allow": False,
                        "ready_for_board": False,
                    },
                    "note": "No freeze pack yet — run freeze before Monthly Align Allow.",
                }
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    if sync_from_gl:
        try:
            return sync_mapping_queue_from_gl_actuals(db, organization_id, as_of_period)
        except ValueError as exc:
            if str(exc) != "no_freeze_pack":
                raise HTTPException(status_code=400, detail=str(exc)) from exc
    return get_validation_status(db, organization_id, as_of_period)


@validation_engine_router.post("/mapping/sync-from-gl")
def validation_mapping_sync_from_gl(
    organization_id: uuid.UUID = Query(...),
    as_of_period: str = Query(..., min_length=7, max_length=7),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Explicit ingest sync: unclassified gl_actuals → mapping queue."""
    get_organization_or_404(db, organization_id)
    try:
        return sync_mapping_queue_from_gl_actuals(db, organization_id, as_of_period)
    except ValueError as exc:
        status = 409 if str(exc) == "no_freeze_pack" else 400
        raise HTTPException(status_code=status, detail=str(exc)) from exc


@validation_engine_router.post("/allow")
def validation_allow(
    body: AllowRequest,
    organization_id: uuid.UUID = Query(...),
    as_of_period: str = Query(..., min_length=7, max_length=7),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    org = get_organization_or_404(db, organization_id)
    try:
        plans = None
        if body.plans is not None:
            from app.services.close_context.close_plans import plans_in_view
            from app.services.reporting.package_plan import parse_compare_version_id

            plans = plans_in_view(
                db,
                org,
                parse_compare_version_id(body.plans.forecast_version_id),
                parse_compare_version_id(body.plans.budget_version_id),
            )
        return record_allow(
            db,
            organization_id,
            as_of_period,
            allowed_by=body.allowed_by,
            notes=body.notes,
            plans=plans,
        )
    except ValueError as exc:
        code = str(exc)
        status = 409 if code in (
            "no_freeze_pack",
            "freeze_not_complete",
            "mapping_queue_open",
            "commentary_review_open",
            "plan_not_loaded",
        ) else 400
        raise HTTPException(status_code=status, detail=code) from exc


@validation_engine_router.post("/revoke-allow")
def validation_revoke_allow(
    body: RevokeRequest,
    organization_id: uuid.UUID = Query(...),
    as_of_period: str = Query(..., min_length=7, max_length=7),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    get_organization_or_404(db, organization_id)
    try:
        return revoke_allow(
            db, organization_id, as_of_period, revoked_by=body.revoked_by
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@validation_engine_router.post("/mapping/upsert")
def validation_mapping_upsert(
    body: UpsertQueueRequest,
    organization_id: uuid.UUID = Query(...),
    as_of_period: str = Query(..., min_length=7, max_length=7),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    get_organization_or_404(db, organization_id)
    try:
        return upsert_mapping_queue(db, organization_id, as_of_period, body.items)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@validation_engine_router.post("/mapping/map")
def validation_mapping_map(
    body: MapAccountRequest,
    organization_id: uuid.UUID = Query(...),
    as_of_period: str = Query(..., min_length=7, max_length=7),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    get_organization_or_404(db, organization_id)
    try:
        return map_account(
            db,
            organization_id,
            as_of_period,
            account_id=body.account_id,
            mapped_to=body.mapped_to,
            mapped_by=body.mapped_by,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@validation_engine_router.post("/mapping/unmap")
def validation_mapping_unmap(
    body: UnmapAccountRequest,
    organization_id: uuid.UUID = Query(...),
    as_of_period: str = Query(..., min_length=7, max_length=7),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    get_organization_or_404(db, organization_id)
    try:
        return unmap_account(
            db,
            organization_id,
            as_of_period,
            account_id=body.account_id,
            unmapped_by=body.unmapped_by,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@validation_engine_router.post("/import-gate/check")
def validation_import_gate_check(
    organization_id: uuid.UUID = Query(...),
    as_of_period: str = Query(..., min_length=7, max_length=7),
    fail_closed: bool = Query(default=True),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Import/close hard-ID probe — material open mapping blocks when fail_closed."""
    get_organization_or_404(db, organization_id)
    try:
        status = assert_import_mapping_clear(
            db, organization_id, as_of_period, fail_closed=fail_closed
        )
        return {"ok": True, **status}
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@validation_engine_router.post("/commentary")
def validation_commentary_save(
    body: CommentaryRequest,
    organization_id: uuid.UUID = Query(...),
    as_of_period: str = Query(..., min_length=7, max_length=7),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    get_organization_or_404(db, organization_id)
    from app.services.reporting.as_of_period import bind_as_of_period, reset_as_of_period

    token = bind_as_of_period(as_of_period)
    try:
        return save_commentary(
            db,
            organization_id,
            as_of_period,
            reviews=body.reviews,
            edits=body.edits,
            additions=body.additions,
            previous=body.previous,
            approve=body.approve,
            reviewed_by=body.reviewed_by,
        )
    except ValueError as exc:
        code = str(exc)
        status = 409 if code == "no_freeze_pack" else 400
        detail = "Every required line has to be reviewed first." if code == "commentary_review_open" else code
        raise HTTPException(status_code=status, detail=detail) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"The review could not be saved. {type(exc).__name__}",
        ) from exc
    finally:
        reset_as_of_period(token)


@validation_engine_router.post("/freeze")
def validation_refreeze(
    organization_id: uuid.UUID = Query(...),
    as_of_period: str = Query(..., min_length=7, max_length=7),
    force: bool = Query(
        False,
        description="Rebuild even when a fresh COMPLETE pack already exists.",
    ),
    db: Session = Depends(get_db),
) -> JSONResponse:
    """Stamp a fresh pack, or enqueue hydrate and poll GET /status for freeze_rebuild.

    After load/compile the pack is usually already hydrating. Update dataset stamps
    when COMPLETE+fresh. A kickoff clears a running flag left by a dead worker and
    starts a new pack (202). A pack that is still building is left alone; stop it
    with POST /freeze/stop, then start again when the books are loaded.
    """
    from app.services.close_context.freeze_blob_service import enqueue_freeze_rebuild
    from app.services.reporting.org_reporting_settings import review_reporting_window

    org = get_organization_or_404(db, organization_id)
    chosen, start_period, end_period, _, _ = review_reporting_window(
        db, org, as_of_period=as_of_period
    )
    current = get_validation_status(db, organization_id, chosen)
    if current.get("allowed"):
        raise HTTPException(
            status_code=409,
            detail="This month is finalized. Unclose it before updating the dataset.",
        )
    try:
        rebuild = enqueue_freeze_rebuild(
            organization_id,
            as_of_period=chosen,
            start_period=start_period,
            end_period=end_period,
            force=force,
            db=db,
            supersede_stuck=True,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail=f"The dataset could not be updated. {type(exc).__name__}",
        ) from exc
    payload = get_validation_status(db, organization_id, chosen)
    # Stamped fresh pack — no background wait.
    if rebuild.get("stamped") and rebuild.get("status") == "idle":
        return JSONResponse(status_code=200, content=payload)
    return JSONResponse(status_code=202, content=payload)


@validation_engine_router.post("/freeze/stop")
def validation_freeze_stop(
    organization_id: uuid.UUID = Query(...),
    as_of_period: str = Query(..., min_length=7, max_length=7),
    db: Session = Depends(get_db),
) -> JSONResponse:
    """Stop the pack that is building. The last finished pack stays."""
    from app.services.close_context.freeze_blob_service import stop_freeze_rebuild
    from app.services.reporting.org_reporting_settings import review_reporting_window

    org = get_organization_or_404(db, organization_id)
    chosen, _, _, _, _ = review_reporting_window(db, org, as_of_period=as_of_period)
    try:
        stop_freeze_rebuild(organization_id, as_of_period=chosen, db=db)
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail=f"The dataset could not be stopped. {type(exc).__name__}",
        ) from exc
    payload = get_validation_status(db, organization_id, chosen)
    return JSONResponse(status_code=200, content=payload)


class CommentaryAnalysis(BaseModel):
    comparison: str = ""
    section_id: str = ""
    paragraph: str = ""


class CommentaryWorkbookRequest(BaseModel):
    analyses: list[CommentaryAnalysis] = Field(default_factory=list)


def _commentary_workbook_response(
    db: Session,
    organization_id: uuid.UUID,
    as_of_period: str,
    analyses: list[dict] | None = None,
    forecast_version_id: str | None = None,
    budget_version_id: str | None = None,
) -> Response:
    from app.services.reporting.package_plan import resolve_package_plans, use_package_plans
    from app.services.reporting.three_statement_payload import build_outlook_api_payload
    from app.services.reporting.statement_commentary import commentary_export

    org = get_organization_or_404(db, organization_id)
    plans = resolve_package_plans(db, org, forecast_version_id, budget_version_id)
    with use_package_plans(plans):
        payload = build_outlook_api_payload(db, organization_id)
    package = payload.get("COMMENTARY")
    if not isinstance(package, dict):
        raise HTTPException(status_code=404, detail="commentary_unavailable")
    status = get_validation_status(db, organization_id, as_of_period)
    allow = status.get("validation_allow") if isinstance(status.get("validation_allow"), dict) else {}
    from app.services.company_profile import company_name, load_company_profile

    entity_name = company_name(load_company_profile(db, organization_id)) or org.name
    data, filename = commentary_export(
        package,
        status.get("commentary"),
        allowed=bool(allow.get("allowed")),
        allowed_by=allow.get("allowed_by"),
        allowed_at=allow.get("allowed_at"),
        ts=payload.get("TS_DATA") if isinstance(payload.get("TS_DATA"), dict) else None,
        entity_name=str(entity_name),
        analyses=analyses,
        forecast_plan=plans.forecast_name,
        budget_plan=plans.budget_name,
        plan_file=plans.file_token(),
    )
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@validation_engine_router.get("/commentary.xlsx")
def validation_commentary_workbook(
    organization_id: uuid.UUID = Query(...),
    as_of_period: str = Query(..., min_length=7, max_length=7),
    forecast_version_id: str | None = Query(None),
    budget_version_id: str | None = Query(None),
    db: Session = Depends(get_db),
) -> Response:
    """Snapshot of the statement commentary. Blank sections stay blank."""
    return _commentary_workbook_response(
        db,
        organization_id,
        as_of_period,
        forecast_version_id=forecast_version_id,
        budget_version_id=budget_version_id,
    )


@validation_engine_router.post("/commentary.xlsx")
def validation_commentary_workbook_with_analysis(
    body: CommentaryWorkbookRequest,
    organization_id: uuid.UUID = Query(...),
    as_of_period: str = Query(..., min_length=7, max_length=7),
    forecast_version_id: str | None = Query(None),
    budget_version_id: str | None = Query(None),
    db: Session = Depends(get_db),
) -> Response:
    """The same workbook, with accepted analysis paragraphs written on their sections."""
    return _commentary_workbook_response(
        db,
        organization_id,
        as_of_period,
        [item.model_dump() for item in body.analyses],
        forecast_version_id=forecast_version_id,
        budget_version_id=budget_version_id,
    )
