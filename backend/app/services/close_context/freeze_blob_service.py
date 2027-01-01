"""Close-context freeze blob service — build, serve, and mark stale.

Rev 4 rules:
- Serve COMPLETE (or last COMPLETE text when STALE) only — never a partial pack
- Always expose built_at as context as-of for Copilot / Prompt 5
- Pack is sectioned text rich enough for MD&A + Q&A, not headline KPIs alone
"""

from __future__ import annotations

import logging
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session, load_only

from app.models.close_context_blob import CloseContextBlob
from app.services.reporting.period_utils import to_period

logger = logging.getLogger(__name__)

BlobStatus = Literal["COMPLETE", "STALE"]
ContextSource = Literal["freeze", "live"]
FreezeRebuildState = Literal["idle", "queued", "running", "failed"]

_AUTO_FREEZE_DEBOUNCE_SECONDS = 120
# Survives hard refresh / multi-worker: in-memory is authoritative for this
# process; metadata.freeze_rebuild is the shared fallback so status polls keep
# showing Building after a reload. Stale "running" rows older than this are
# treated as dead so a new hydrate can start.
_REBUILD_STALE_SECONDS = 45 * 60
_REBUILD_META_KEY = "freeze_rebuild"
_auto_freeze_lock = threading.Lock()
# org:period → {status, started_at, error}. Success clears the entry (idle).
_auto_freeze_state: dict[str, dict[str, Any]] = {}


def _org_period_key(organization_id: uuid.UUID, as_of_period: str) -> str:
    return f"{organization_id}:{to_period(as_of_period)}"


def _idle_rebuild_status() -> dict[str, Any]:
    return {
        "status": "idle",
        "started_at": None,
        "error": None,
        "stamped": False,
        "joined": False,
        "message": None,
    }


def _public_rebuild_status(
    state: dict[str, Any] | None,
    *,
    joined: bool = False,
) -> dict[str, Any]:
    if not state:
        return _idle_rebuild_status()
    message = state.get("message")
    if joined and state.get("status") in ("queued", "running"):
        message = "Already hydrating — joined the in-progress build."
    return {
        "status": state.get("status") or "idle",
        "started_at": state.get("started_at"),
        "error": state.get("error"),
        "stamped": bool(state.get("stamped")),
        "joined": bool(joined),
        "message": message,
    }


def _rebuild_started_age_seconds(started_at: Any) -> float | None:
    if not started_at:
        return None
    try:
        raw = str(started_at).replace("Z", "+00:00")
        started = datetime.fromisoformat(raw)
        if started.tzinfo is None:
            started = started.replace(tzinfo=timezone.utc)
        return (_utcnow() - started.astimezone(timezone.utc)).total_seconds()
    except Exception:
        return None


def _persisted_rebuild_is_live(state: dict[str, Any] | None) -> bool:
    if not state:
        return False
    status = state.get("status")
    if status not in ("queued", "running", "failed"):
        return False
    if status == "failed":
        return True
    age = _rebuild_started_age_seconds(state.get("started_at"))
    if age is None:
        return True
    return age < _REBUILD_STALE_SECONDS


def _read_persisted_rebuild(
    db: Session,
    organization_id: uuid.UUID,
    as_of_period: str,
) -> dict[str, Any] | None:
    period = to_period(as_of_period)
    row = db.scalars(
        select(CloseContextBlob).where(
            CloseContextBlob.organization_id == organization_id,
            CloseContextBlob.as_of_period == period,
        )
    ).first()
    if row is None or not isinstance(row.metadata_json, dict):
        return None
    raw = row.metadata_json.get(_REBUILD_META_KEY)
    return raw if isinstance(raw, dict) else None


def _rebuild_generation(state: dict[str, Any] | None) -> int | None:
    if not isinstance(state, dict) or state.get("generation") is None:
        return None
    try:
        return int(state["generation"])
    except (TypeError, ValueError):
        return None


def _write_persisted_rebuild(
    db: Session | None,
    organization_id: uuid.UUID,
    as_of_period: str,
    state: dict[str, Any] | None,
    *,
    generation: int | None = None,
) -> None:
    """Best-effort durable rebuild flag for hard-refresh / other workers.

    A newer run's generation wins. An older run cannot clear or replace it.
    """
    if db is None:
        return
    try:
        period = to_period(as_of_period)
        row = db.scalars(
            select(CloseContextBlob)
            .options(load_only(CloseContextBlob.id, CloseContextBlob.metadata_json))
            .where(
                CloseContextBlob.organization_id == organization_id,
                CloseContextBlob.as_of_period == period,
            )
        ).first()
        if row is None:
            return
        meta = dict(row.metadata_json) if isinstance(row.metadata_json, dict) else {}
        incoming = generation if generation is not None else _rebuild_generation(state)
        stored = _rebuild_generation(meta.get(_REBUILD_META_KEY) if isinstance(meta.get(_REBUILD_META_KEY), dict) else None)
        if incoming is not None and stored is not None and stored > incoming:
            return
        if state is None:
            if incoming is not None and stored not in (None, incoming):
                return
            meta.pop(_REBUILD_META_KEY, None)
        else:
            payload: dict[str, Any] = {
                "status": state.get("status") or "idle",
                "started_at": state.get("started_at"),
                "error": state.get("error"),
                "stamped": bool(state.get("stamped")),
                "message": state.get("message"),
            }
            if incoming is not None:
                payload["generation"] = incoming
            if state.get("backend_pid"):
                payload["backend_pid"] = int(state["backend_pid"])
            meta[_REBUILD_META_KEY] = payload
        row.metadata_json = meta
        db.add(row)
        db.commit()
    except Exception:
        logger.exception(
            "Failed to persist freeze_rebuild for org=%s period=%s",
            organization_id,
            as_of_period,
        )
        try:
            db.rollback()
        except Exception:
            pass


def _persist_rebuild_with_fresh_session(
    organization_id: uuid.UUID,
    as_of_period: str,
    state: dict[str, Any] | None,
    *,
    generation: int | None = None,
) -> None:
    from app.db.session import SessionLocal

    db = SessionLocal()
    try:
        _write_persisted_rebuild(
            db,
            organization_id,
            as_of_period,
            state,
            generation=generation,
        )
    finally:
        db.close()


class FreezeRebuildSuperseded(Exception):
    """The user started another freeze pack before this run could store one."""


@dataclass
class FreezeContext:
    organization_id: uuid.UUID
    as_of_period: str
    status: BlobStatus
    context_text: str
    built_at: datetime
    validation_status: str | None = None
    sections: dict[str, Any] | None = None
    source: ContextSource = "freeze"
    stale: bool = False

    @property
    def context_as_of_iso(self) -> str:
        built = self.built_at
        if built.tzinfo is None:
            built = built.replace(tzinfo=timezone.utc)
        return built.astimezone(timezone.utc).isoformat()


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def get_servable_freeze(
    db: Session,
    organization_id: uuid.UUID,
    as_of_period: str,
) -> FreezeContext | None:
    """Return COMPLETE or STALE (last complete text) blob — never partial."""
    period = to_period(as_of_period)
    row = db.scalars(
        select(CloseContextBlob).where(
            CloseContextBlob.organization_id == organization_id,
            CloseContextBlob.as_of_period == period,
            CloseContextBlob.status.in_(("COMPLETE", "STALE")),
            CloseContextBlob.context_text.is_not(None),
        )
    ).first()
    if row is None or not row.context_text:
        return None
    status: BlobStatus = "STALE" if row.status == "STALE" else "COMPLETE"
    return FreezeContext(
        organization_id=organization_id,
        as_of_period=period,
        status=status,
        context_text=row.context_text,
        built_at=row.built_at,
        validation_status=row.validation_status,
        sections=row.sections_json,
        source="freeze",
        stale=status == "STALE",
    )


def mark_blob_stale(
    db: Session,
    organization_id: uuid.UUID,
    as_of_period: str,
) -> CloseContextBlob | None:
    """Mark existing COMPLETE pack STALE when new ingest starts for the period."""
    period = to_period(as_of_period)
    row = db.scalars(
        select(CloseContextBlob).where(
            CloseContextBlob.organization_id == organization_id,
            CloseContextBlob.as_of_period == period,
            CloseContextBlob.status == "COMPLETE",
        )
    ).first()
    if row is None:
        return None
    row.status = "STALE"
    row.updated_at = _utcnow()
    db.commit()
    db.refresh(row)
    return row


def keep_owner_sections(sections: dict[str, Any], prior: dict[str, Any]) -> None:
    """Keep mapping, finalize, its forecast and budget, and commentary wording. Drop line reviews."""
    from app.services.validation_engine import _queue_without_samples

    for key in ("mapping_queue", "mapping_decisions", "mapping_queue_source", "validation_allow", "close_plans"):
        if key in prior and key not in sections:
            sections[key] = (
                _queue_without_samples(prior[key]) if key == "mapping_queue" and isinstance(prior[key], list) else prior[key]
            )
    commentary = prior.get("commentary")
    if isinstance(commentary, dict) and "commentary" not in sections:
        kept = dict(commentary)
        kept["reviews"] = {}
        kept.pop("approval", None)
        sections["commentary"] = kept


def build_and_store_freeze_blob(
    db: Session,
    organization_id: uuid.UUID,
    *,
    as_of_period: str,
    start_period: str,
    end_period: str,
    abandon: Any = None,
) -> FreezeContext:
    """Collect live warehouse context and upsert a COMPLETE freeze pack.

    Failures leave any prior COMPLETE/STALE row untouched (never store a partial).
    """
    from app.services.reporting.export.board_commentary_service import copilot_context_blob
    from app.services.reporting.export.data_collector import collect_copilot_bundle
    from app.services.reporting.three_statement_payload import build_cash_bridge_data, build_ts_data

    period = to_period(as_of_period)
    from app.services.dashboard.cash_flow_gl_drilldown_service import note_freeze_step

    note_freeze_step("Reading this year.")
    # Close-time hydrate: full board/marketing/HC/drilldown for MD&A, but skip
    # org-wide gl_actuals SELECT * (transfer/hydration bottleneck). MD&A clicks
    # reuse the stored snapshot instead of live-collecting.
    bundle = collect_copilot_bundle(
        db,
        organization_id,
        scenario="Combined",
        start_period=start_period,
        end_period=end_period,
        as_of_period=period,
        focus_period=period,
        lightweight=False,
        include_gl_detail=False,
    )
    try:
        from app.services.reporting.export.board_review.from_bundle import attach_prior_year

        note_freeze_step("Reading last year.")
        attach_prior_year(db, organization_id, bundle)
    except Exception:
        logger.debug("Freeze attach_prior_year skipped", exc_info=True)
    cash_bridge_table = build_cash_bridge_data(
        db,
        organization_id,
        start_period=start_period,
        end_period=end_period,
        as_of=period,
    )
    ts_data = build_ts_data(
        db,
        organization_id,
        as_of=period,
        start_period=start_period,
        end_period=end_period,
    )
    note_freeze_step("Writing the close pack.")
    context_text = copilot_context_blob(
        bundle,
        cash_bridge_table=cash_bridge_table,
        ts_data=ts_data,
        focus_period=period,
        max_chars=48000,
    )
    try:
        exec_json = bundle.executive_flow.model_dump(mode="json")
        kpis = exec_json.get("kpis")
        if kpis:
            context_text += "\n\nExecutive KPIs JSON:\n" + str(kpis)[:3000]
    except Exception:
        pass

    # Persist structured packages alongside prose so Copilot freeze path can
    # verify without re-collecting (commentary/MD&A parity). Packages include
    # `_sources` tags on values (catalog + ENGINE_PATH); not DOM overlay.
    evidence_package: dict[str, Any] | None = None
    attribution_package: dict[str, Any] | None = None
    try:
        from app.services.commentary.attribution_verify import (
            build_attribution_package_from_copilot_structures,
        )
        from app.services.commentary.claim_verify import (
            build_evidence_package_from_copilot_structures,
        )

        evidence_package = build_evidence_package_from_copilot_structures(
            bundle=bundle,
            ts_data=ts_data,
            cash_bridge_table=cash_bridge_table,
            metrics_blob=context_text,
            focus_period=period,
            freeze_id=f"freeze:{organization_id}:{period}",
            period_label=period,
            org_id=str(organization_id),
            loaded_at=datetime.now(timezone.utc).isoformat(),
            is_final=True,
        )
        # JSONB-safe: drop Decimal map (values string map is enough to rebuild).
        evidence_package = {
            k: v for k, v in evidence_package.items() if k != "values_decimal"
        }
        attribution_package = build_attribution_package_from_copilot_structures(
            bundle=bundle,
            cash_bridge_table=cash_bridge_table,
            metrics_blob=context_text,
            focus_period=period,
        )
    except Exception:
        logger.debug("Freeze structured evidence/attribution packages skipped", exc_info=True)

    validation_status = None
    validation_check_ids: list[str] = []
    if bundle.validation is not None:
        validation_status = getattr(bundle.validation, "status", None)
        try:
            checks = getattr(bundle.validation, "checks", None) or []
            validation_check_ids = [
                str(getattr(c, "validation_name", "") or "")
                for c in checks
                if getattr(c, "validation_name", None)
            ]
        except Exception:
            validation_check_ids = []

    sections: dict[str, Any] = {
        "kpis": True,
        "arr": True,
        "cfs": True,
        "gtm": True,
        "pipeline": True,
        "validation": validation_status,
    }
    if evidence_package is not None:
        sections["evidence_package"] = evidence_package
    if attribution_package is not None:
        sections["attribution_package"] = attribution_package
    # Prebuilt MD&A artifacts — export-time stamp, not live warehouse collect.
    try:
        sections["mda_reporting_bundle"] = bundle.model_dump(mode="json")
        sections["mda_ts_data"] = ts_data
        sections["mda_cash_bridge"] = cash_bridge_table
    except Exception:
        logger.debug("Freeze MD&A artifact snapshot skipped", exc_info=True)

    # Keep mapping and commentary wording. The old approval and line reviews
    # belonged to the previous numbers, so a rebuild clears them.
    existing = db.scalars(
        select(CloseContextBlob).where(
            CloseContextBlob.organization_id == organization_id,
            CloseContextBlob.as_of_period == period,
        )
    ).first()
    if existing is not None and isinstance(existing.sections_json, dict):
        keep_owner_sections(sections, existing.sections_json)

    built_at = _utcnow()
    metadata = {
        "start_period": start_period,
        "end_period": end_period,
        "char_count": len(context_text),
        "organization_name": bundle.organization_name,
        "validation_check_ids": validation_check_ids,
        "has_structured_evidence": evidence_package is not None,
        "has_structured_attribution": attribution_package is not None,
    }

    if existing is None:
        row = CloseContextBlob(
            organization_id=organization_id,
            as_of_period=period,
            status="COMPLETE",
            sections_json=sections,
            context_text=context_text,
            validation_status=validation_status,
            metadata_json=metadata,
            built_at=built_at,
        )
        db.add(row)
    else:
        row = existing
        row.status = "COMPLETE"
        row.sections_json = sections
        row.context_text = context_text
        row.validation_status = validation_status
        row.metadata_json = metadata
        row.built_at = built_at
        row.updated_at = built_at

    try:
        from app.services.close_context.close_session_service import mark_freeze_complete

        session = mark_freeze_complete(db, organization_id, period)
        metadata = dict(metadata or {})
        metadata["close_session_id"] = str(session.id)
        row.metadata_json = metadata
    except Exception:
        logger.debug("Close session stamp on freeze skipped", exc_info=True)

    if callable(abandon) and abandon():
        db.rollback()
        raise FreezeRebuildSuperseded()

    db.commit()
    db.refresh(row)

    return FreezeContext(
        organization_id=organization_id,
        as_of_period=period,
        status="COMPLETE",
        context_text=context_text,
        built_at=row.built_at,
        validation_status=validation_status,
        sections=sections,
        source="freeze",
        stale=False,
    )


def should_auto_freeze_for_validation(status: str | None) -> bool:
    """Freeze after a clean pass; skip fail. Warnings still freeze (usable close pack)."""
    return status in ("pass", "warning")


def _recent_complete_exists(
    db: Session,
    organization_id: uuid.UUID,
    as_of_period: str,
    *,
    within_seconds: int = _AUTO_FREEZE_DEBOUNCE_SECONDS,
) -> bool:
    period = to_period(as_of_period)
    row = db.scalars(
        select(CloseContextBlob).where(
            CloseContextBlob.organization_id == organization_id,
            CloseContextBlob.as_of_period == period,
            CloseContextBlob.status == "COMPLETE",
        )
    ).first()
    if row is None or row.built_at is None:
        return False
    built = row.built_at
    if built.tzinfo is None:
        built = built.replace(tzinfo=timezone.utc)
    age = (_utcnow() - built.astimezone(timezone.utc)).total_seconds()
    return age < within_seconds


def _pack_supersedes_rebuild(
    db: Session | None,
    organization_id: uuid.UUID,
    as_of_period: str,
    state: dict[str, Any] | None,
) -> bool:
    """True when a COMPLETE+MDA pack is newer than this rebuild started_at."""
    if db is None or not state:
        return False
    if state.get("status") not in ("queued", "running"):
        return False
    period = to_period(as_of_period)
    row = db.scalars(
        select(CloseContextBlob).where(
            CloseContextBlob.organization_id == organization_id,
            CloseContextBlob.as_of_period == period,
            CloseContextBlob.status == "COMPLETE",
        )
    ).first()
    built = getattr(row, "built_at", None) if row is not None else None
    sections = getattr(row, "sections_json", None) if row is not None else None
    if row is None or built is None or not isinstance(sections, dict):
        return False
    if not isinstance(sections.get("mda_reporting_bundle"), dict):
        return False
    if built.tzinfo is None:
        built = built.replace(tzinfo=timezone.utc)
    started_at = state.get("started_at")
    if not started_at:
        return True
    try:
        raw = str(started_at).replace("Z", "+00:00")
        started = datetime.fromisoformat(raw)
        if started.tzinfo is None:
            started = started.replace(tzinfo=timezone.utc)
    except Exception:
        return True
    return built.astimezone(timezone.utc) >= started.astimezone(timezone.utc)


def get_freeze_rebuild_status(
    organization_id: uuid.UUID,
    as_of_period: str,
    db: Session | None = None,
) -> dict[str, Any]:
    """Rebuild status for Close Engine polling (idle when no job).

    Prefers process-local state; falls back to blob metadata so a hard refresh
    (or another worker) still shows Building while hydrate runs.
    """
    key = _org_period_key(organization_id, as_of_period)
    with _auto_freeze_lock:
        state = dict(_auto_freeze_state.get(key) or {}) or None
    if state:
        age = _rebuild_started_age_seconds(state.get("started_at"))
        stale_mem = (
            state.get("status") in ("queued", "running")
            and age is not None
            and age >= _REBUILD_STALE_SECONDS
        )
        if stale_mem or _pack_supersedes_rebuild(db, organization_id, as_of_period, state):
            with _auto_freeze_lock:
                _auto_freeze_state.pop(key, None)
            if db is not None:
                _write_persisted_rebuild(db, organization_id, as_of_period, None)
            return _idle_rebuild_status()
        return _public_rebuild_status(state)
    if db is not None:
        persisted = _read_persisted_rebuild(db, organization_id, as_of_period)
        if _pack_supersedes_rebuild(db, organization_id, as_of_period, persisted):
            _write_persisted_rebuild(db, organization_id, as_of_period, None)
            return _idle_rebuild_status()
        if _persisted_rebuild_is_live(persisted):
            return _public_rebuild_status(persisted)
        if persisted and persisted.get("status") in ("queued", "running"):
            # Dead job left a sticky flag — clear it so Update dataset can restart.
            _write_persisted_rebuild(db, organization_id, as_of_period, None)
    return _idle_rebuild_status()


def _complete_freeze_is_fresh(db: Session, organization_id: uuid.UUID, as_of_period: str) -> bool:
    """COMPLETE pack with MD&A snapshot — ready to stamp without rebuild."""
    period = to_period(as_of_period)
    row = db.scalars(
        select(CloseContextBlob).where(
            CloseContextBlob.organization_id == organization_id,
            CloseContextBlob.as_of_period == period,
            CloseContextBlob.status == "COMPLETE",
        )
    ).first()
    if row is None or not row.context_text:
        return False
    sections = row.sections_json if isinstance(row.sections_json, dict) else {}
    return isinstance(sections.get("mda_reporting_bundle"), dict)


def load_mda_export_artifacts(
    db: Session,
    organization_id: uuid.UUID,
    as_of_period: str,
) -> tuple[Any, Any, Any, FreezeContext]:
    """Load prebuilt MD&A bundle + TS/cash from a COMPLETE freeze pack.

    Raises ValueError with a stable code when the pack is missing/stale/incomplete.
    """
    from app.services.reporting.export.schemas import ReportingBundle

    period = to_period(as_of_period)
    freeze = get_servable_freeze(db, organization_id, period)
    if freeze is None:
        raise ValueError("freeze_pack_required")
    if freeze.status != "COMPLETE" or freeze.stale:
        raise ValueError("freeze_pack_stale")
    sections = freeze.sections if isinstance(freeze.sections, dict) else {}
    raw_bundle = sections.get("mda_reporting_bundle")
    if not isinstance(raw_bundle, dict):
        raise ValueError("freeze_pack_missing_mda_snapshot")
    bundle = ReportingBundle.model_validate(raw_bundle)
    ts_data = sections.get("mda_ts_data")
    cash_bridge = sections.get("mda_cash_bridge")
    if not isinstance(ts_data, dict) or cash_bridge is None:
        # Older packs: rebuild enrichment only (no gl_actuals SELECT *).
        from app.services.reporting.three_statement_payload import (
            build_cash_bridge_data,
            build_ts_data,
        )

        meta = {}
        row = db.scalars(
            select(CloseContextBlob).where(
                CloseContextBlob.organization_id == organization_id,
                CloseContextBlob.as_of_period == period,
            )
        ).first()
        if row is not None and isinstance(row.metadata_json, dict):
            meta = row.metadata_json
        start = str(meta.get("start_period") or period)
        end = str(meta.get("end_period") or period)
        if not isinstance(ts_data, dict):
            ts_data = build_ts_data(
                db, organization_id, as_of=period, start_period=start, end_period=end
            )
        if cash_bridge is None:
            cash_bridge = build_cash_bridge_data(
                db, organization_id, start_period=start, end_period=end, as_of=period
            )
    return bundle, ts_data, cash_bridge, freeze


def enqueue_freeze_rebuild(
    organization_id: uuid.UUID,
    *,
    as_of_period: str,
    start_period: str,
    end_period: str,
    force: bool = False,
    db: Session | None = None,
    supersede_stuck: bool = False,
) -> dict[str, Any]:
    """Enqueue a background freeze rebuild (or stamp a fresh COMPLETE pack).

    A background caller joins a run this process is already building. A user
    kickoff does not stop that run. Stop is a separate step, and the pack
    starts again only when someone asks. A persisted running flag with no
    thread here is a dead worker; the kickoff clears it and starts a pack.
    When force=False, nothing is running, and a COMPLETE pack with an MD&A
    snapshot exists, returns stamped idle.
    """
    period = to_period(as_of_period)
    key = _org_period_key(organization_id, period)
    with _auto_freeze_lock:
        existing = _auto_freeze_state.get(key)
        in_process = bool(existing and existing.get("status") in ("queued", "running"))
    if in_process:
        return _public_rebuild_status(existing, joined=True)

    persisted = _read_persisted_rebuild(db, organization_id, period) if db is not None else None
    if db is not None:
        stuck = (
            persisted
            and persisted.get("status") in ("queued", "running")
            and _persisted_rebuild_is_live(persisted)
        )
        if stuck and not supersede_stuck:
            return _public_rebuild_status(persisted, joined=True)
        if stuck and supersede_stuck:
            _write_persisted_rebuild(db, organization_id, period, None)
            force = True

    if not force and db is not None and _complete_freeze_is_fresh(db, organization_id, period):
        return {
            "status": "idle",
            "started_at": None,
            "error": None,
            "stamped": True,
            "message": "Dataset already current — stamped.",
        }

    started_at = _utcnow().isoformat()
    persisted_generation = _rebuild_generation(persisted) or 0
    with _auto_freeze_lock:
        prior = _auto_freeze_state.get(key) or {}
        generation = max(int(prior.get("generation") or 0), persisted_generation) + 1
        queued = {
            "status": "queued",
            "started_at": started_at,
            "error": None,
            "stamped": False,
            "message": "Queued close hydrate…",
            "generation": generation,
        }
        _auto_freeze_state[key] = queued
    _write_persisted_rebuild(db, organization_id, period, queued)
    threading.Thread(
        target=_run_auto_freeze_job,
        kwargs={
            "organization_id": organization_id,
            "as_of_period": period,
            "start_period": start_period,
            "end_period": end_period,
            "generation": generation,
        },
        name=f"freeze-rebuild-{period}",
        daemon=True,
    ).start()
    return get_freeze_rebuild_status(organization_id, period, db=db)


def stop_freeze_rebuild(
    organization_id: uuid.UUID,
    *,
    as_of_period: str,
    db: Session | None = None,
) -> dict[str, Any]:
    """End the pack that is building. Do not start another one.

    The last finished pack stays. A later kickoff starts a pack when the
    books are ready. The stopped generation is kept so the run that was
    cancelled cannot write the flag back or commit over it.
    """
    period = to_period(as_of_period)
    key = _org_period_key(organization_id, period)
    persisted = _read_persisted_rebuild(db, organization_id, period) if db is not None else None
    with _auto_freeze_lock:
        existing = dict(_auto_freeze_state.get(key) or {})
    in_process = existing.get("status") in ("queued", "running")
    stuck = bool(
        persisted
        and persisted.get("status") in ("queued", "running")
        and _persisted_rebuild_is_live(persisted)
    )
    if not in_process and not stuck:
        return get_freeze_rebuild_status(organization_id, period, db=db)

    old_pid = existing.get("backend_pid") or (persisted or {}).get("backend_pid")
    generation = max(
        int(existing.get("generation") or 0),
        int(_rebuild_generation(persisted) or 0),
    ) + 1
    stopped = {
        "status": "idle",
        "started_at": None,
        "error": None,
        "stamped": False,
        "message": "Stopped. Start the pack again when the books are loaded.",
        "generation": generation,
    }
    with _auto_freeze_lock:
        _auto_freeze_state[key] = stopped
    _write_persisted_rebuild(db, organization_id, period, stopped, generation=generation)
    if old_pid:
        _terminate_freeze_backend(int(old_pid))
    return _public_rebuild_status(stopped)


def enqueue_close_hydrate(
    db: Session,
    organization_id: uuid.UUID,
    *,
    as_of_period: str | None = None,
) -> dict[str, Any] | None:
    """After load/compile: start background freeze+MD&A hydrate (best effort)."""
    try:
        from app.services.organizations import get_organization_or_404
        from app.services.reporting.org_reporting_settings import review_reporting_window

        org = get_organization_or_404(db, organization_id)
        chosen, start_period, end_period, _, _ = review_reporting_window(
            db, org, as_of_period=as_of_period
        )
        # Load invalidated the pack (STALE) — force a real rebuild, don't stamp.
        return enqueue_freeze_rebuild(
            organization_id,
            as_of_period=chosen,
            start_period=start_period,
            end_period=end_period,
            force=True,
            db=db,
        )
    except Exception:
        logger.exception("Close hydrate enqueue failed for org=%s", organization_id)
        return None


def _freeze_run_is_current(key: str, generation: int) -> bool:
    with _auto_freeze_lock:
        state = _auto_freeze_state.get(key) or {}
        return state.get("generation") == generation


def _terminate_freeze_backend(pid: int | None) -> None:
    """Drop the database connection a freeze run is waiting on."""
    if not pid:
        return
    from sqlalchemy import text

    from app.db.session import SessionLocal

    db = SessionLocal()
    try:
        db.execute(text("SELECT pg_terminate_backend(:pid)"), {"pid": int(pid)})
        db.commit()
    except Exception:
        logger.info("Could not stop the previous freeze connection", exc_info=True)
        try:
            db.rollback()
        except Exception:
            pass
    finally:
        db.close()


def _run_auto_freeze_job(
    organization_id: uuid.UUID,
    *,
    as_of_period: str,
    start_period: str,
    end_period: str,
    generation: int,
) -> None:
    from sqlalchemy import text

    from app.db.session import SessionLocal
    from app.services.reporting.as_of_period import bind_as_of_period, reset_as_of_period

    key = _org_period_key(organization_id, as_of_period)
    if not _freeze_run_is_current(key, generation):
        return
    with _auto_freeze_lock:
        prior = dict(_auto_freeze_state.get(key) or {})
        if prior.get("generation") != generation:
            return
        running = {
            "status": "running",
            "started_at": prior.get("started_at") or _utcnow().isoformat(),
            "error": None,
            "stamped": False,
            "message": "Reading this year.",
            "generation": generation,
        }
        _auto_freeze_state[key] = running
    _persist_rebuild_with_fresh_session(
        organization_id, as_of_period, running, generation=generation
    )
    if not _freeze_run_is_current(key, generation):
        return
    db = SessionLocal()
    token = bind_as_of_period(as_of_period)
    try:
        pid = db.execute(text("SELECT pg_backend_pid()")).scalar()
        with _auto_freeze_lock:
            state = _auto_freeze_state.get(key)
            if not state or state.get("generation") != generation:
                return
            if pid:
                state["backend_pid"] = int(pid)
                snapshot = dict(state)
            else:
                snapshot = None
        if snapshot is not None:
            _persist_rebuild_with_fresh_session(
                organization_id, as_of_period, snapshot, generation=generation
            )

        def abandon() -> bool:
            return not _freeze_run_is_current(key, generation)

        def note(message: str) -> None:
            with _auto_freeze_lock:
                state = _auto_freeze_state.get(key)
                if not state or state.get("generation") != generation:
                    return
                if state.get("message") == message:
                    return
                state["message"] = message
                snapshot = {
                    "status": "running",
                    "started_at": state.get("started_at"),
                    "error": None,
                    "stamped": False,
                    "message": message,
                    "generation": generation,
                    "backend_pid": state.get("backend_pid"),
                }
            _persist_rebuild_with_fresh_session(
                organization_id, as_of_period, snapshot, generation=generation
            )

        from app.services.dashboard.cash_flow_gl_drilldown_service import (
            bind_cash_count_note,
            reset_cash_count_note,
        )

        note_token = bind_cash_count_note(note)
        try:
            build_and_store_freeze_blob(
                db,
                organization_id,
                as_of_period=as_of_period,
                start_period=start_period,
                end_period=end_period,
                abandon=abandon,
            )
        finally:
            reset_cash_count_note(note_token)
        if abandon():
            return
        logger.info(
            "Freeze rebuild COMPLETE for org=%s period=%s",
            organization_id,
            as_of_period,
        )
        with _auto_freeze_lock:
            state = _auto_freeze_state.get(key)
            if not state or state.get("generation") != generation:
                return
            _auto_freeze_state.pop(key, None)
        _persist_rebuild_with_fresh_session(
            organization_id, as_of_period, None, generation=generation
        )
    except FreezeRebuildSuperseded:
        return
    except Exception as exc:
        if not _freeze_run_is_current(key, generation):
            return
        logger.exception(
            "Freeze rebuild failed for org=%s period=%s",
            organization_id,
            as_of_period,
        )
        with _auto_freeze_lock:
            state = _auto_freeze_state.get(key)
            if not state or state.get("generation") != generation:
                return
            prior = state
            failed = {
                "status": "failed",
                "started_at": prior.get("started_at"),
                "error": f"{type(exc).__name__}: {exc}",
                "stamped": False,
                "message": "Hydrate failed",
                "generation": generation,
            }
            _auto_freeze_state[key] = failed
        _persist_rebuild_with_fresh_session(
            organization_id, as_of_period, failed, generation=generation
        )
    finally:
        reset_as_of_period(token)
        db.close()


def schedule_auto_freeze_after_validation(
    db: Session,
    organization_id: uuid.UUID,
    *,
    validation_status: str | None,
    as_of_period: str,
    start_period: str,
    end_period: str,
) -> bool:
    """Best-effort background freeze after validation pass/warning.

    Returns True if a rebuild was scheduled. Never raises to the caller.
    Debounces recent COMPLETE packs and prevents duplicate in-flight jobs
    for the same (org, period).
    """
    try:
        if not should_auto_freeze_for_validation(validation_status):
            return False
        period = to_period(as_of_period)
        if _recent_complete_exists(db, organization_id, period):
            logger.info(
                "Auto-freeze skipped (debounce) org=%s period=%s",
                organization_id,
                period,
            )
            return False
        status = enqueue_freeze_rebuild(
            organization_id,
            as_of_period=period,
            start_period=start_period,
            end_period=end_period,
            force=False,
            db=db,
        )
        return status.get("status") in ("queued", "running") or bool(status.get("stamped"))
    except Exception:
        logger.exception("Failed to schedule auto-freeze for org=%s", organization_id)
        return False


def prewarm_freeze_blobs(
    db: Session,
    *,
    organization_id: uuid.UUID | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Night-before / ops freeze rebuild for active orgs with a close month.

    Rebuilds COMPLETE packs so close morning is not cold. Per-org failures are
    isolated — one bad org does not abort the batch.
    """
    from app.models.organization import Organization
    from app.services.reporting.org_reporting_settings import resolve_org_reporting_window

    query = select(Organization).where(
        Organization.status.in_(("active", "trialing", "past_due")),
        Organization.close_month.is_not(None),
    )
    if organization_id is not None:
        query = query.where(Organization.id == organization_id)
    orgs = db.scalars(query.order_by(Organization.name)).all()

    results: list[dict[str, Any]] = []
    succeeded = 0
    failed = 0
    for org in orgs:
        try:
            as_of, start, end = resolve_org_reporting_window(db, org)
            entry: dict[str, Any] = {
                "organization_id": str(org.id),
                "organization_name": org.name,
                "as_of_period": as_of,
                "start_period": start,
                "end_period": end,
            }
            if dry_run:
                entry["status"] = "dry_run"
                results.append(entry)
                succeeded += 1
                continue
            freeze = build_and_store_freeze_blob(
                db,
                org.id,
                as_of_period=as_of,
                start_period=start,
                end_period=end,
            )
            entry["status"] = "complete"
            entry["freeze_status"] = freeze.status
            entry["built_at"] = freeze.context_as_of_iso
            entry["validation_status"] = freeze.validation_status
            results.append(entry)
            succeeded += 1
        except Exception as exc:
            failed += 1
            logger.exception("Prewarm freeze failed for org=%s", org.id)
            results.append(
                {
                    "organization_id": str(org.id),
                    "organization_name": org.name,
                    "status": "failed",
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )
            try:
                db.rollback()
            except Exception:
                pass

    return {
        "ok": failed == 0,
        "dry_run": dry_run,
        "total": len(orgs),
        "succeeded": succeeded,
        "failed": failed,
        "results": results,
        "generated_at": _utcnow().isoformat(),
    }
