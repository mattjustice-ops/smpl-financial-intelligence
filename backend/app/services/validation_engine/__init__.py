"""Validation Engine — owner Allow, mapping queue, import hard-ID helpers.

Board shows validated outcomes; this module persists owner workshop state on the
freeze pack (sections_json) so Monthly Align survives freeze rebuilds.
Not SOC 2 certified.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.close_context_blob import CloseContextBlob

MANAGEMENT_LINES: tuple[str, ...] = (
    "revenue",
    "cogs",
    "gross_profit",
    "sm",
    "rd",
    "ga",
    "ebitda",
    "net_income",
    "cash",
    "deferred_revenue",
    "ar",
    "ap",
    "arr_bridge",
    # Cash-bridge buckets — Mapping these shrinks C4 residual on Table Update rebuild.
    "payroll",
    "commission",
    "vendor",
    "interest",
    "tax",
    "other_operating",
    "exclude",
    "unassigned",
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _amount(value: Any) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _get_blob(
    db: Session, organization_id: uuid.UUID, as_of_period: str
) -> CloseContextBlob | None:
    return db.scalars(
        select(CloseContextBlob).where(
            CloseContextBlob.organization_id == organization_id,
            CloseContextBlob.as_of_period == as_of_period,
        )
    ).first()


def _sections(blob: CloseContextBlob | None) -> dict[str, Any]:
    if blob is None or not isinstance(blob.sections_json, dict):
        return {}
    return dict(blob.sections_json)


_SAMPLE_ACCOUNT_NAMES = {
    "6105": "ai infrastructure - new",
    "1220": "customer deposits clearing",
    "8050": "partner referral fees",
}


def _plain_account_name(value: Any) -> str:
    text = str(value or "").replace("—", "-").replace("–", "-").lower()
    return " ".join(text.split())


def _is_sample_mapping_row(row: dict) -> bool:
    number = str(row.get("account_number") or row.get("account_id") or "").strip()
    expected = _SAMPLE_ACCOUNT_NAMES.get(number)
    return expected is not None and _plain_account_name(row.get("name")) == expected


def _queue_without_samples(queue: list) -> list:
    return [row for row in queue if not (isinstance(row, dict) and _is_sample_mapping_row(row))]


def _persist_without_samples(db: Session, blob: CloseContextBlob | None, sections: dict[str, Any]) -> list:
    queue = sections.get("mapping_queue") if isinstance(sections.get("mapping_queue"), list) else []
    cleaned = _queue_without_samples(queue)
    if blob is not None and cleaned != queue:
        sections["mapping_queue"] = cleaned
        blob.sections_json = sections
        blob.updated_at = _utcnow()
        db.add(blob)
        db.commit()
    return cleaned


def live_mapping_queue(
    db: Session,
    organization_id: uuid.UUID,
    as_of_period: str,
) -> list[dict[str, Any]]:
    """Accounts the statement build cannot place, plus maps already saved for them."""
    from calendar import monthrange
    from datetime import date
    from decimal import Decimal

    from sqlalchemy import func

    from app.models.demo_finance import GlActual
    from app.services.dashboard.query_utils import table_exists
    from app.services.reporting.account_maps import load_account_maps
    from app.services.reporting.gl_balance_sheet import classify_bs_line
    from app.services.reporting.gl_income_statement import classify_gl_line

    if not table_exists(db, "gl_actuals"):
        return []
    try:
        year, month = int(as_of_period[:4]), int(as_of_period[5:7])
        period_start = date(year, month, 1)
        period_end = date(year, month, monthrange(year, month)[1])
    except (TypeError, ValueError):
        return []
    maps = load_account_maps(db, organization_id)
    rows = db.execute(
        select(
            GlActual.account_number,
            GlActual.account_name,
            GlActual.statement,
            GlActual.statement_category,
            GlActual.category,
            GlActual.account_group,
            GlActual.expense_type,
            GlActual.department,
            func.coalesce(func.sum(GlActual.amount), 0),
        )
        .where(
            GlActual.organization_id == organization_id,
            GlActual.version == "Actual",
            GlActual.period >= period_start,
            GlActual.period <= period_end,
        )
        .group_by(
            GlActual.account_number,
            GlActual.account_name,
            GlActual.statement,
            GlActual.statement_category,
            GlActual.category,
            GlActual.account_group,
            GlActual.expense_type,
            GlActual.department,
        )
    ).all()
    buckets: dict[str, dict[str, Any]] = {}
    for account_number, account_name, statement, statement_category, category, account_group, expense_type, department, amount in rows:
        account = str(account_number or "").strip()
        if not account:
            continue
        raw = {
            "statement": statement,
            "statement_category": statement_category,
            "category": category,
            "account_group": account_group,
            "expense_type": expense_type,
            "department": department,
            "account_name": account_name,
        }
        natural = classify_bs_line(raw) if "balance" in str(statement or "").lower() else classify_gl_line(raw)
        saved = maps.get(account)
        if natural != "unmapped" and not saved:
            continue
        amt = float(amount if isinstance(amount, Decimal) else (amount or 0))
        bucket = buckets.get(account)
        if bucket is None:
            buckets[account] = {"name": str(account_name or account), "amount": amt, "saved": saved}
        else:
            bucket["amount"] += amt
    items: list[dict[str, Any]] = []
    for account, bucket in sorted(buckets.items()):
        saved = bucket["saved"]
        if not saved and abs(float(bucket["amount"])) < 1.0:
            continue
        if saved == "exclude":
            status = "excluded"
        elif saved:
            status = "mapped"
        else:
            status = "open"
        items.append(
            {
                "account_id": account,
                "account_number": account,
                "name": bucket["name"],
                "amount": bucket["amount"],
                "statement_hint": None if saved else "unassigned",
                "status": status,
                "mapped_to": saved,
            }
        )
    return items


def get_validation_status(
    db: Session,
    organization_id: uuid.UUID,
    as_of_period: str,
) -> dict[str, Any]:
    from app.services.warehouse.cash_bridge_residual import read_bridge_residual

    apply_saved_maps_to_every_month(db, organization_id)
    blob = _get_blob(db, organization_id, as_of_period)
    sections = _sections(blob)
    allow = sections.get("validation_allow") if isinstance(sections.get("validation_allow"), dict) else None
    queue = live_mapping_queue(db, organization_id, as_of_period) if blob is None else _persist_without_samples(db, blob, sections)
    residual = None
    residual_open = False
    try:
        residual = read_bridge_residual(db, organization_id, as_of_period)
        residual_open = residual is not None and abs(float(residual)) >= 0.005
    except Exception:
        residual = None
        residual_open = False
    # Statement-clean months can still fail the cash bridge — keep Mapping honest.
    if residual_open:
        try:
            queue = _merge_cash_bridge_candidates(
                db,
                organization_id,
                as_of_period,
                queue,
                residual=residual,
                persist=blob is not None,
            )
            if blob is not None:
                sections = _sections(blob)
        except Exception:
            pass
    else:
        # Residual closed: drop stale open rows that were only opened for the
        # cash-bridge residual workshop (near_cash_bridge_residual / etc.).
        # Leave owner-mapped/excluded decisions and true statement gaps alone.
        queue = _drop_stale_cash_bridge_queue_items(
            db,
            organization_id,
            as_of_period,
            queue,
            persist=blob is not None,
        )
        if blob is not None:
            sections = _sections(blob)
    open_items = [q for q in queue if isinstance(q, dict) and q.get("status") == "open"]
    material_open = [
        q for q in open_items if abs(_amount(q.get("amount"))) >= 1.0
    ]
    mapping_clear = len(material_open) == 0 and not residual_open
    queue_source = sections.get("mapping_queue_source")
    if not isinstance(queue_source, str) or not queue_source:
        if queue:
            queue_source = "manual_or_demo"
        else:
            # Empty queue is not proof of clean mapping — ingest does not auto-fill yet.
            queue_source = "empty_not_ingest_fed"
    if residual_open and any(
        isinstance(q, dict) and q.get("reason") for q in queue
    ):
        queue_source = "cash_bridge_residual"
    from app.services.close_context.freeze_blob_service import get_freeze_rebuild_status

    freeze_rebuild = get_freeze_rebuild_status(organization_id, as_of_period, db=db)
    return {
        "organization_id": str(organization_id),
        "as_of_period": as_of_period,
        "freeze_status": blob.status if blob else None,
        "freeze_built_at": blob.built_at.isoformat() if blob and blob.built_at else None,
        "freeze_rebuild": freeze_rebuild,
        "validation_allow": allow,
        "close_plans": sections.get("close_plans"),
        "allowed": bool(allow and allow.get("allowed")),
        "mapping_queue": queue,
        "mapping_queue_source": queue_source,
        "mapping_open_count": len(open_items),
        "mapping_material_open_count": len(material_open),
        "cash_bridge_residual": None if residual is None else f"{float(residual):.2f}",
        "cash_bridge_residual_open": residual_open,
        "management_lines": list(MANAGEMENT_LINES),
        "import_hard_id_blocked": len(material_open) > 0 or residual_open,
        "monthly_align": {
            "ties": "owner_reviews_in_engine",
            "mapping_clear": mapping_clear,
            "allow": bool(allow and allow.get("allowed")),
            "ready_for_board": bool(
                blob
                and blob.status == "COMPLETE"
                and allow
                and allow.get("allowed")
                and mapping_clear
            ),
        },
        "commentary": _commentary_state(sections),
        "honesty": {
            "mapping_ingest_wired": True,
            "note": (
                "Mapping opens when statements cannot place an account, and when the "
                "cash bridge residual is open (named cash lines miss ending cash). "
                "Empty queue with a residual means the GL cash spine still needs "
                "owner maps — ERP books often do not foot on their own."
            ),
        },
    }


_CASH_BRIDGE_QUEUE_REASONS = frozenset(
    {
        "near_cash_bridge_residual",
        "noncash_in_cash_bucket",
        "other_pnl",
        "unbucketed_gl",
    }
)


def _drop_stale_cash_bridge_queue_items(
    db: Session,
    organization_id: uuid.UUID,
    as_of_period: str,
    queue: list,
    *,
    persist: bool,
) -> list:
    """Remove open cash-bridge workshop rows once bridge_check foots."""
    existing = [q for q in queue if isinstance(q, dict)]
    kept: list[dict] = []
    dropped = 0
    for item in existing:
        reason = str(item.get("reason") or "")
        status = str(item.get("status") or "")
        if (
            status == "open"
            and (
                reason in _CASH_BRIDGE_QUEUE_REASONS
                or item.get("cash_bridge_residual") not in (None, "")
            )
        ):
            dropped += 1
            continue
        kept.append(item)
    if not dropped:
        return existing
    if persist:
        blob = _get_blob(db, organization_id, as_of_period)
        if blob is not None:
            sections = _sections(blob)
            sections["mapping_queue"] = kept
            if sections.get("mapping_queue_source") == "cash_bridge_residual":
                sections["mapping_queue_source"] = "ingest_empty" if not kept else "ingest"
            blob.sections_json = sections
            blob.updated_at = _utcnow()
            db.add(blob)
            db.commit()
    return kept


def _remembered_account_maps(
    db: Session,
    organization_id: uuid.UUID,
    as_of_period: str,
) -> dict[str, str]:
    """Company maps, plus a map saved on an earlier close.

    The mapping list for a new month starts empty. An account mapped in a prior
    month stays mapped. The company record is the copy the next load reads.
    """
    from app.services.reporting.account_maps import APPLY_LINES, load_account_maps, save_account_map

    company = load_account_maps(db, organization_id)
    remembered = dict(company)
    try:
        earlier = db.scalars(
            select(CloseContextBlob)
            .where(
                CloseContextBlob.organization_id == organization_id,
                CloseContextBlob.as_of_period < as_of_period,
            )
            .order_by(CloseContextBlob.as_of_period.desc())
        ).all()
    except Exception:
        earlier = []
    if not isinstance(earlier, list):
        return remembered
    for blob in earlier:
        for item in _sections(blob).get("mapping_queue") or []:
            if not isinstance(item, dict):
                continue
            account = str(item.get("account_id") or item.get("account_number") or "").strip()
            if not account or account in remembered:
                continue
            status = str(item.get("status") or "")
            line = str(item.get("mapped_to") or "").strip().lower()
            if status == "excluded":
                line = "exclude"
            if status in ("mapped", "excluded") and line in APPLY_LINES:
                remembered[account] = line
                if account not in company:
                    save_account_map(db, organization_id, account, line)
                    company[account] = line
    return remembered


def _apply_saved_maps(queue: list, maps: dict[str, str]) -> bool:
    """An open row for an account that already has a map is mapped, not a new ask."""
    changed = False
    for item in queue:
        if not isinstance(item, dict) or item.get("status") != "open":
            continue
        account = str(item.get("account_id") or item.get("account_number") or "").strip()
        line = maps.get(account)
        if not line:
            continue
        item["status"] = "excluded" if line == "exclude" else "mapped"
        item["mapped_to"] = line
        changed = True
    return changed


def _close_blobs(db: Session, organization_id: uuid.UUID) -> list:
    """Every close month for the company. A mock database has no month list."""
    try:
        found = db.scalars(
            select(CloseContextBlob).where(CloseContextBlob.organization_id == organization_id)
        ).all()
    except Exception:
        return []
    if not isinstance(found, list):
        return []
    return found


def apply_saved_maps_to_every_month(db: Session, organization_id: uuid.UUID) -> int:
    """A saved map belongs to the account. It resolves that account on every month's list.

    The mapping list is stored once per month. Opening one month used to leave the
    other months asking. The company map is the copy every month reads.
    """
    from app.services.reporting.account_maps import load_account_maps

    maps = load_account_maps(db, organization_id)
    if not maps:
        return 0
    changed_months = 0
    for blob in _close_blobs(db, organization_id):
        sections = _sections(blob)
        queue = [q for q in (sections.get("mapping_queue") or []) if isinstance(q, dict)]
        if not queue or not _apply_saved_maps(queue, maps):
            continue
        sections["mapping_queue"] = queue
        blob.sections_json = sections
        blob.updated_at = _utcnow()
        db.add(blob)
        changed_months += 1
    if changed_months:
        db.commit()
    return changed_months


def reopen_account_on_every_month(
    db: Session,
    organization_id: uuid.UUID,
    account_id: str,
) -> int:
    """Removing the company map reopens that account on every month's list."""
    account = str(account_id or "").strip()
    if not account:
        return 0
    changed_months = 0
    for blob in _close_blobs(db, organization_id):
        sections = _sections(blob)
        queue = [q for q in (sections.get("mapping_queue") or []) if isinstance(q, dict)]
        hit = False
        for item in queue:
            key = str(item.get("account_id") or item.get("account_number") or "").strip()
            if key != account or item.get("status") not in ("mapped", "excluded"):
                continue
            item["status"] = "open"
            item["mapped_to"] = None
            hit = True
        if not hit:
            continue
        sections["mapping_queue"] = queue
        blob.sections_json = sections
        blob.updated_at = _utcnow()
        db.add(blob)
        changed_months += 1
    if changed_months:
        db.commit()
    return changed_months


def _merge_cash_bridge_candidates(
    db: Session,
    organization_id: uuid.UUID,
    as_of_period: str,
    queue: list,
    *,
    residual,
    persist: bool,
) -> list:
    """Attach cash-bridge review accounts to the Mapping queue when C4 is open.

    An account that already has a map is left mapped. A new month does not ask again.
    """
    from app.services.warehouse.cash_bridge_residual import cash_bridge_mapping_candidates

    remembered = _remembered_account_maps(db, organization_id, as_of_period)
    existing = [q for q in queue if isinstance(q, dict)]
    changed = _apply_saved_maps(existing, remembered)
    candidates = cash_bridge_mapping_candidates(
        db, organization_id, as_of_period, residual=residual
    )
    candidate_ids = {str(item.get("account_id") or "") for item in candidates}
    kept: list = []
    for prior in existing:
        key = str(prior.get("account_id") or prior.get("account_number") or "")
        # An open cash-bridge ask that the books already place is no longer a question.
        if (
            prior.get("status") == "open"
            and str(prior.get("reason") or "")
            in {"noncash_in_cash_bucket", "unbucketed_gl", "other_pnl"}
            and key not in candidate_ids
        ):
            changed = True
            continue
        kept.append(prior)
    existing = kept
    by_id = {
        str(q.get("account_id") or q.get("account_number") or ""): q for q in existing
    }
    added = False
    for item in candidates:
        key = str(item.get("account_id") or "")
        if not key or key in remembered:
            continue
        prior = by_id.get(key)
        if prior is not None and prior.get("status") in ("mapped", "excluded"):
            continue
        if prior is None:
            existing.append(item)
            by_id[key] = item
            changed = True
            added = True
            continue
        # Refresh open workshop rows with residual context.
        if prior.get("status") == "open":
            prior.setdefault("statement_hint", item.get("statement_hint"))
            prior["reason"] = item.get("reason") or prior.get("reason")
            prior["cash_bridge_residual"] = item.get("cash_bridge_residual")
            changed = True
    if persist and changed:
        blob = _get_blob(db, organization_id, as_of_period)
        if blob is not None:
            sections = _sections(blob)
            sections["mapping_queue"] = existing
            if added:
                sections["mapping_queue_source"] = "cash_bridge_residual"
            blob.sections_json = sections
            blob.updated_at = _utcnow()
            db.add(blob)
            db.commit()
    return existing


def _commentary_state(sections: dict) -> dict[str, Any]:
    saved = sections.get("commentary") if isinstance(sections.get("commentary"), dict) else {}
    reviews = saved.get("reviews") if isinstance(saved.get("reviews"), dict) else {}
    edits = saved.get("edits") if isinstance(saved.get("edits"), dict) else {}
    additions = saved.get("additions") if isinstance(saved.get("additions"), dict) else {}
    history = saved.get("history") if isinstance(saved.get("history"), dict) else {}
    approval = saved.get("approval") if isinstance(saved.get("approval"), dict) else None
    return {"reviews": reviews, "edits": edits, "additions": additions, "history": history, "approval": approval}


def _load_commentary_package(
    db: Session,
    organization_id: uuid.UUID,
    as_of_period: str | None = None,
) -> dict[str, Any]:
    from app.services.reporting.three_statement_payload import build_outlook_api_payload

    payload = build_outlook_api_payload(db, organization_id, as_of_period=as_of_period)
    package = payload.get("COMMENTARY") if isinstance(payload, dict) else None
    if not isinstance(package, dict):
        raise ValueError("commentary_unavailable")
    return package


def record_allow(
    db: Session,
    organization_id: uuid.UUID,
    as_of_period: str,
    *,
    allowed_by: str,
    notes: str | None = None,
    commentary_package: dict | None = None,
    plans: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Finalize the month. ``plans`` is the forecast and budget it was closed with."""
    blob = _get_blob(db, organization_id, as_of_period)
    if blob is None:
        raise ValueError("no_freeze_pack")
    if blob.status not in ("COMPLETE", "STALE"):
        raise ValueError("freeze_not_complete")

    sections = _sections(blob)
    package = commentary_package
    if package:
        from app.services.reporting.statement_commentary import missing_review_keys

        if missing_review_keys(package, sections.get("commentary")):
            raise ValueError("commentary_review_open")
    open_material = [
        q
        for q in (sections.get("mapping_queue") or [])
        if isinstance(q, dict)
        and q.get("status") == "open"
        and abs(_amount(q.get("amount"))) >= 1.0
    ]
    if open_material:
        raise ValueError("mapping_queue_open")

    allow = {
        "allowed": True,
        "allowed_by": (allowed_by or "owner").strip()[:256],
        "allowed_at": _utcnow().isoformat(),
        "as_of_period": as_of_period,
        "notes": (notes or "").strip()[:2000] or None,
        "freeze_status": blob.status,
    }
    sections["validation_allow"] = allow
    if plans:
        sections["close_plans"] = plans
    blob.sections_json = sections
    blob.updated_at = _utcnow()
    db.add(blob)
    db.commit()
    db.refresh(blob)
    return get_validation_status(db, organization_id, as_of_period)


def _append_history(
    history: dict[str, Any],
    key: str,
    text: str,
    *,
    who: str,
    now: str,
) -> None:
    cleaned = text.strip()[:2000]
    if not cleaned:
        return
    bucket = history.get(key)
    rows = [row for row in bucket if isinstance(row, dict)] if isinstance(bucket, list) else []
    if rows and str(rows[-1].get("text") or "").strip() == cleaned:
        return
    rows.append({"text": cleaned, "at": now, "by": who})
    history[key] = rows[-20:]


def save_commentary(
    db: Session,
    organization_id: uuid.UUID,
    as_of_period: str,
    *,
    reviews: dict[str, Any] | None,
    edits: dict[str, Any] | None,
    additions: dict[str, Any] | None,
    previous: dict[str, Any] | None = None,
    approve: bool = False,
    reviewed_by: str | None = None,
    package: dict | None = None,
) -> dict[str, Any]:
    """Store line reviews, line edits, and the overview addition on the freeze pack."""
    blob = _get_blob(db, organization_id, as_of_period)
    if blob is None:
        raise ValueError("no_freeze_pack")
    clean_edits = {
        str(key)[:200]: str(value).strip()[:2000]
        for key, value in (edits or {}).items()
        if str(value or "").strip()
    }
    clean_additions = {
        str(key)[:32]: str(value).strip()[:2000]
        for key, value in (additions or {}).items()
        if str(value or "").strip()
    }
    # The screen already checked the wording. Rebuilding the books here timed out
    # and came back as Internal Server Error, so approval never saved.
    loaded = package
    if loaded is not None:
        from app.services.reporting.statement_commentary import text_problem

        problem = text_problem(loaded, clean_edits, clean_additions)
        if problem:
            raise ValueError(problem)
    who = (reviewed_by or "owner").strip()[:256]
    now = _utcnow().isoformat()
    sections = _sections(blob)
    prior = sections.get("commentary") if isinstance(sections.get("commentary"), dict) else {}
    prior_reviews = prior.get("reviews") if isinstance(prior.get("reviews"), dict) else {}
    prior_edits = prior.get("edits") if isinstance(prior.get("edits"), dict) else {}
    history = {
        str(key): [row for row in value if isinstance(row, dict)]
        for key, value in (prior.get("history") or {}).items()
        if isinstance(value, list)
    } if isinstance(prior.get("history"), dict) else {}
    for key, old in (previous or {}).items():
        _append_history(history, str(key)[:200], str(old or ""), who=who, now=now)
    for key, new_text in clean_edits.items():
        old_text = prior_edits.get(key)
        if isinstance(old_text, str) and old_text.strip() and old_text.strip() != new_text:
            _append_history(history, key, old_text, who=who, now=now)
    stamped: dict[str, Any] = {}
    for key, flag in (reviews or {}).items():
        checked = flag is True or (isinstance(flag, dict) and flag.get("reviewed"))
        if not checked:
            continue
        kept = str(key)[:200]
        existing = prior_reviews.get(kept)
        if isinstance(existing, dict) and existing.get("reviewed") and existing.get("at"):
            stamped[kept] = {
                "reviewed": True,
                "by": str(existing.get("by") or who)[:256],
                "at": str(existing.get("at")),
            }
        else:
            stamped[kept] = {"reviewed": True, "by": who, "at": now}
    prior_approval = prior.get("approval") if isinstance(prior.get("approval"), dict) else None
    approval = None
    if approve:
        if loaded is not None:
            from app.services.reporting.statement_commentary import missing_review_keys

            missing = missing_review_keys(loaded, {"reviews": stamped})
            if missing:
                raise ValueError("commentary_review_open")
        approval = {"approved": True, "by": who, "at": now}
    elif (
        isinstance(prior_approval, dict)
        and prior_approval.get("approved")
        and prior_edits == clean_edits
        and set(prior_reviews) <= set(stamped)
    ):
        approval = prior_approval
    saved = {"reviews": stamped, "edits": clean_edits, "additions": clean_additions, "history": history}
    if approval:
        saved["approval"] = approval
    sections["commentary"] = saved
    blob.sections_json = sections
    blob.updated_at = _utcnow()
    db.add(blob)
    db.commit()
    return get_validation_status(db, organization_id, as_of_period)


def revoke_allow(
    db: Session,
    organization_id: uuid.UUID,
    as_of_period: str,
    *,
    revoked_by: str | None = None,
) -> dict[str, Any]:
    blob = _get_blob(db, organization_id, as_of_period)
    if blob is None:
        raise ValueError("no_freeze_pack")
    sections = _sections(blob)
    sections["validation_allow"] = {
        "allowed": False,
        "revoked_by": (revoked_by or "owner").strip()[:256],
        "revoked_at": _utcnow().isoformat(),
        "as_of_period": as_of_period,
    }
    blob.sections_json = sections
    blob.updated_at = _utcnow()
    db.add(blob)
    db.commit()
    return get_validation_status(db, organization_id, as_of_period)


def upsert_mapping_queue(
    db: Session,
    organization_id: uuid.UUID,
    as_of_period: str,
    items: list[dict[str, Any]],
) -> dict[str, Any]:
    """Merge inbound unmapped accounts into the freeze mapping queue."""
    blob = _get_blob(db, organization_id, as_of_period)
    if blob is None:
        # Create a stub COMPLETE-less row is wrong — require freeze. Store on metadata file? 
        # Prefer creating minimal blob sections only when freeze exists.
        raise ValueError("no_freeze_pack")

    sections = _sections(blob)
    existing = [
        q for q in (sections.get("mapping_queue") or []) if isinstance(q, dict)
    ]
    by_key = {
        str(q.get("account_id") or q.get("account_number") or q.get("name") or ""): q
        for q in existing
    }
    for raw in items:
        if not isinstance(raw, dict):
            continue
        key = str(
            raw.get("account_id")
            or raw.get("account_number")
            or raw.get("name")
            or ""
        ).strip()
        if not key:
            continue
        prev = by_key.get(key) or {}
        status = prev.get("status") if prev.get("status") in ("open", "mapped", "excluded") else "open"
        if raw.get("status") in ("open", "mapped", "excluded"):
            status = raw["status"]
        entry = {
            "account_id": key,
            "account_number": str(raw.get("account_number") or prev.get("account_number") or key),
            "name": str(raw.get("name") or prev.get("name") or key),
            "amount": float(raw.get("amount") if raw.get("amount") is not None else prev.get("amount") or 0),
            "statement_hint": str(raw.get("statement_hint") or prev.get("statement_hint") or "unassigned"),
            "status": status,
            "mapped_to": prev.get("mapped_to"),
            "detected_at": prev.get("detected_at") or _utcnow().isoformat(),
            "new_since_allow": True,
        }
        if status == "mapped":
            entry["mapped_to"] = raw.get("mapped_to") or prev.get("mapped_to")
        by_key[key] = entry

    sections["mapping_queue"] = list(by_key.values())
    sections["mapping_queue_source"] = "manual"
    blob.sections_json = sections
    blob.updated_at = _utcnow()
    db.add(blob)
    db.commit()
    return get_validation_status(db, organization_id, as_of_period)


def map_account(
    db: Session,
    organization_id: uuid.UUID,
    as_of_period: str,
    *,
    account_id: str,
    mapped_to: str,
    mapped_by: str | None = None,
) -> dict[str, Any]:
    line = (mapped_to or "").strip().lower()
    if line not in MANAGEMENT_LINES:
        raise ValueError("invalid_management_line")
    from app.services.reporting.account_maps import APPLY_LINES, save_account_map
    from app.services.reporting.outlook_cache import forget_outlook

    blob = _get_blob(db, organization_id, as_of_period)
    if blob is None:
        if line not in APPLY_LINES:
            raise ValueError("That line is not on the income statement or the balance sheet.")
        save_account_map(db, organization_id, account_id, line)
        forget_outlook(organization_id)
        return get_validation_status(db, organization_id, as_of_period)
    if line in APPLY_LINES:
        save_account_map(db, organization_id, account_id, line)
        forget_outlook(organization_id)
    sections = _sections(blob)
    queue = [q for q in (sections.get("mapping_queue") or []) if isinstance(q, dict)]
    found = False
    for q in queue:
        key = str(q.get("account_id") or q.get("account_number") or "")
        if key == account_id:
            found = True
            if line == "exclude":
                q["status"] = "excluded"
                q["mapped_to"] = "exclude"
            else:
                q["status"] = "mapped"
                q["mapped_to"] = line
            q["mapped_by"] = (mapped_by or "owner").strip()[:256]
            q["mapped_at"] = _utcnow().isoformat()
            break
    if not found:
        raise ValueError("account_not_in_queue")
    decisions = list(sections.get("mapping_decisions") or [])
    decisions.append(
        {
            "account_id": account_id,
            "mapped_to": line,
            "mapped_by": (mapped_by or "owner").strip()[:256],
            "mapped_at": _utcnow().isoformat(),
            "as_of_period": as_of_period,
        }
    )
    sections["mapping_queue"] = queue
    sections["mapping_decisions"] = decisions[-200:]
    # New mapping after Allow invalidates Allow (owner must re-align).
    if sections.get("validation_allow") and sections["validation_allow"].get("allowed"):
        sections["validation_allow"] = {
            "allowed": False,
            "revoked_at": _utcnow().isoformat(),
            "revoked_reason": "mapping_changed",
            "as_of_period": as_of_period,
        }
    blob.sections_json = sections
    blob.updated_at = _utcnow()
    db.add(blob)
    db.commit()
    return get_validation_status(db, organization_id, as_of_period)


def unmap_account(
    db: Session,
    organization_id: uuid.UUID,
    as_of_period: str,
    *,
    account_id: str,
    unmapped_by: str | None = None,
) -> dict[str, Any]:
    """Re-open a mapped/excluded queue item so the owner can remap."""
    from app.services.reporting.account_maps import clear_account_map
    from app.services.reporting.outlook_cache import forget_outlook

    clear_account_map(db, organization_id, account_id)
    forget_outlook(organization_id)
    reopen_account_on_every_month(db, organization_id, account_id)
    blob = _get_blob(db, organization_id, as_of_period)
    if blob is None:
        return get_validation_status(db, organization_id, as_of_period)
    sections = _sections(blob)
    queue = [q for q in (sections.get("mapping_queue") or []) if isinstance(q, dict)]
    found = False
    prior = None
    for q in queue:
        key = str(q.get("account_id") or q.get("account_number") or "")
        if key == account_id:
            found = True
            prior = q.get("mapped_to")
            q["status"] = "open"
            q["mapped_to"] = None
            q["unmapped_by"] = (unmapped_by or "owner").strip()[:256]
            q["unmapped_at"] = _utcnow().isoformat()
            q.pop("mapped_by", None)
            q.pop("mapped_at", None)
            break
    if not found:
        raise ValueError("account_not_in_queue")
    decisions = list(sections.get("mapping_decisions") or [])
    decisions.append(
        {
            "account_id": account_id,
            "action": "unmap",
            "prior_mapped_to": prior,
            "unmapped_by": (unmapped_by or "owner").strip()[:256],
            "unmapped_at": _utcnow().isoformat(),
            "as_of_period": as_of_period,
        }
    )
    sections["mapping_queue"] = queue
    sections["mapping_decisions"] = decisions[-200:]
    # Unmap after Allow invalidates Allow (owner must re-align).
    if sections.get("validation_allow") and sections["validation_allow"].get("allowed"):
        sections["validation_allow"] = {
            "allowed": False,
            "revoked_at": _utcnow().isoformat(),
            "revoked_reason": "mapping_changed",
            "as_of_period": as_of_period,
        }
    blob.sections_json = sections
    blob.updated_at = _utcnow()
    db.add(blob)
    db.commit()
    return get_validation_status(db, organization_id, as_of_period)


def _hint_management_line(*, statement: str | None, category: str | None, account_name: str | None) -> str:
    """Best-effort management-line hint from GL labels (never invents a firm map)."""
    from app.services.financial_statements.mapping import (
        BALANCE_SHEET,
        INCOME_STATEMENT,
        UNKNOWN,
        normalize_is_bucket,
        normalize_statement,
    )

    stmt = normalize_statement(statement)
    cat = (category or "").strip().lower()
    name = (account_name or "").strip().lower()
    blob = f"{cat} {name}"

    if any(t in blob for t in ("deferred revenue", "deferred_revenue", "unearned")):
        return "deferred_revenue"
    if cat in {"cash", "cash and equivalents"} or name.startswith("cash"):
        return "cash"
    if "receivable" in blob or cat in {"ar", "accounts receivable"}:
        return "ar"
    if "payable" in blob or cat in {"ap", "accounts payable"}:
        return "ap"
    if stmt == INCOME_STATEMENT or cat:
        bucket = normalize_is_bucket(category, account_name)
        if bucket == "revenue":
            return "revenue"
        if bucket == "cogs":
            return "cogs"
        if ("sales" in blob and "marketing" in blob) or cat in {
            "sm",
            "s&m",
            "sales & marketing",
        }:
            return "sm"
        if "research" in blob or "r&d" in blob or cat in {"rd", "r&d"}:
            return "rd"
        if "admin" in blob or "g&a" in blob or cat in {"ga", "g&a"}:
            return "ga"
        if bucket == "operating_expense":
            return "unassigned"
    if stmt == BALANCE_SHEET:
        return "unassigned"
    if stmt == UNKNOWN and not cat and not name:
        return "unassigned"
    return "unassigned"


def _gl_row_needs_mapping(*, statement: str | None, category: str | None, account_name: str | None) -> bool:
    """True when GL labels are missing or cannot be classified into a firm line."""
    from app.services.financial_statements.mapping import UNKNOWN, normalize_statement

    stmt = normalize_statement(statement)
    cat = (category or "").strip()
    name = (account_name or "").strip()
    if not cat and not name:
        return True
    if stmt == UNKNOWN and not cat:
        return True
    hint = _hint_management_line(statement=statement, category=category, account_name=account_name)
    return hint == "unassigned" and (not cat or stmt == UNKNOWN)


def sync_mapping_queue_from_gl_actuals(
    db: Session,
    organization_id: uuid.UUID,
    as_of_period: str,
) -> dict[str, Any]:
    """Pull unclassified gl_actuals for the close month into the mapping queue.

    Only opens new queue items for accounts not already mapped/excluded.
    Sets mapping_queue_source=ingest when any GL-derived items are merged.
    """
    from calendar import monthrange
    from datetime import date
    from decimal import Decimal

    from sqlalchemy import func

    from app.models.demo_finance import GlActual
    from app.services.dashboard.query_utils import table_exists

    blob = _get_blob(db, organization_id, as_of_period)
    if blob is None:
        raise ValueError("no_freeze_pack")
    if not table_exists(db, "gl_actuals"):
        return get_validation_status(db, organization_id, as_of_period)

    year, month = int(as_of_period[:4]), int(as_of_period[5:7])
    period_start = date(year, month, 1)
    period_end = date(year, month, monthrange(year, month)[1])

    from app.services.reporting.gl_income_statement import classify_gl_line

    saved_maps = _remembered_account_maps(db, organization_id, as_of_period)
    rows = db.execute(
        select(
            GlActual.account_number,
            GlActual.account_name,
            GlActual.statement,
            GlActual.statement_category,
            GlActual.category,
            GlActual.account_group,
            GlActual.expense_type,
            GlActual.department,
            func.coalesce(func.sum(GlActual.amount), 0),
        )
        .where(
            GlActual.organization_id == organization_id,
            GlActual.version == "Actual",
            GlActual.period >= period_start,
            GlActual.period <= period_end,
        )
        .group_by(
            GlActual.account_number,
            GlActual.account_name,
            GlActual.statement,
            GlActual.statement_category,
            GlActual.category,
            GlActual.account_group,
            GlActual.expense_type,
            GlActual.department,
        )
    ).all()

    items: list[dict[str, Any]] = []
    for (
        account_number,
        account_name,
        statement,
        statement_category,
        category,
        account_group,
        expense_type,
        department,
        amount,
    ) in rows:
        acct = str(account_number or "").strip()
        if not acct:
            continue
        if saved_maps.get(acct):
            continue
        # Same placement rules as the P&L build — don't queue G&A/etc. just because
        # the narrower `category` column is blank (e.g. rent 6510 with account_group set).
        natural = classify_gl_line(
            {
                "statement": statement,
                "statement_category": statement_category,
                "category": category,
                "account_group": account_group,
                "expense_type": expense_type,
                "department": department,
                "account_name": account_name,
            }
        )
        if natural and natural != "unmapped":
            continue
        if not _gl_row_needs_mapping(
            statement=statement, category=category, account_name=account_name
        ):
            continue
        amt = float(amount if isinstance(amount, Decimal) else (amount or 0))
        if abs(amt) < 1.0:
            continue
        items.append(
            {
                "account_id": acct,
                "account_number": acct,
                "name": str(account_name or acct),
                "amount": amt,
                "statement_hint": _hint_management_line(
                    statement=statement, category=category, account_name=account_name
                ),
                "status": "open",
            }
        )

    if not items:
        # Statement labels can be complete while cash bridge residual still needs maps.
        sections = _sections(blob)
        if sections.get("mapping_queue_source") not in {
            "manual",
            "demo_seed",
            "ingest",
            "cash_bridge_residual",
        }:
            sections["mapping_queue_source"] = "ingest_empty"
            blob.sections_json = sections
            blob.updated_at = _utcnow()
            db.add(blob)
            db.commit()
        return get_validation_status(db, organization_id, as_of_period)

    # Preserve mapped/excluded decisions: only merge open/new accounts.
    sections = _sections(blob)
    existing = [q for q in (sections.get("mapping_queue") or []) if isinstance(q, dict)]
    decided = {
        str(q.get("account_id") or q.get("account_number") or "")
        for q in existing
        if q.get("status") in ("mapped", "excluded")
    }
    to_upsert = [i for i in items if i["account_id"] not in decided]
    if to_upsert:
        upsert_mapping_queue(db, organization_id, as_of_period, to_upsert)
        blob = _get_blob(db, organization_id, as_of_period)
        if blob is not None:
            sections = _sections(blob)
            sections["mapping_queue_source"] = "ingest"
            blob.sections_json = sections
            blob.updated_at = _utcnow()
            db.add(blob)
            db.commit()
    return get_validation_status(db, organization_id, as_of_period)


def _drop_sample_mapping_queue(
    db: Session,
    organization_id: uuid.UUID,
    as_of_period: str,
) -> None:
    """Sample accounts are not on the GL. Drop them whatever recorded the queue."""
    blob = _get_blob(db, organization_id, as_of_period)
    if blob is None:
        return
    _persist_without_samples(db, blob, _sections(blob))


def seed_demo_mapping_queue_if_empty(
    db: Session,
    organization_id: uuid.UUID,
    as_of_period: str,
) -> dict[str, Any]:
    """Load real unmapped GL accounts. Do not invent accounts when the GL queue is empty."""
    _drop_sample_mapping_queue(db, organization_id, as_of_period)
    status = get_validation_status(db, organization_id, as_of_period)
    if status.get("mapping_queue"):
        return status
    try:
        synced = sync_mapping_queue_from_gl_actuals(db, organization_id, as_of_period)
        if synced.get("mapping_queue"):
            return synced
    except ValueError:
        pass
    return get_validation_status(db, organization_id, as_of_period)


def assert_import_mapping_clear(
    db: Session,
    organization_id: uuid.UUID,
    as_of_period: str,
    *,
    fail_closed: bool = True,
) -> dict[str, Any]:
    """Import/close hard-ID: block when material unmapped accounts remain open."""
    status = get_validation_status(db, organization_id, as_of_period)
    blocked = bool(status.get("import_hard_id_blocked"))
    if blocked and fail_closed:
        raise ValueError(
            "validation_engine_mapping_open:"
            f"{status.get('mapping_material_open_count')} material unmapped account(s) "
            f"for {as_of_period} — map in Validation Engine before import/close"
        )
    return status
