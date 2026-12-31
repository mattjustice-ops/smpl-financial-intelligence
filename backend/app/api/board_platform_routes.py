"""Board Platform live payload + Claude commentary routes."""

from __future__ import annotations

import logging
import uuid
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps.request_context import get_request_user_id
from app.db.session import get_db
from app.services.board_platform_service import BoardPlatformPayload, build_board_platform_payload
from app.services.commentary.clarify_before_write import CLARIFY_BEFORE_WRITE_INTERACTIVE
from app.services.commentary.llm_factory import build_commentary_llm_client, LLMError
from app.services.organizations import get_organization_or_404
from app.services.ops.usage_context import reset_usage_context, set_usage_context
from app.services.ops.usage_limits import assert_within_usage_limits
from app.services.reporting.as_of_period import bind_as_of_period, reset_as_of_period
from app.services.reporting.export.board_commentary_service import (
    build_slide_commentary,
    copilot_context_blob,
    enrich_slide_with_ai,
    parse_focus_period_from_question,
)
from app.services.reporting.export.data_collector import collect_board_platform_bundle, collect_copilot_bundle
from app.services.reporting.org_reporting_settings import resolve_org_reporting_window
from app.services.reporting.three_statement_payload import build_cash_bridge_data, build_ts_data
from app.services.reporting.validation_gate import raise_if_validation_blocked

logger = logging.getLogger(__name__)

board_platform_router = APIRouter(prefix="/board-platform", tags=["board-platform"])

# Web board tab ids → narrative slide keys (board/index.html + BoardPlatformApp).
BOARD_SLIDE_KEY_ALIASES: dict[str, str] = {
    "exec": "executive_summary",
    "executive": "executive_summary",
    "arr": "arr_waterfall",
    "revenue": "gaap_revenue",
    "gtm": "gtm_performance",
    "cash": "cash_forecast",
    "headcount": "headcount",
    "risks": "risks_opportunities",
    "risk": "risks_opportunities",
}


def normalize_board_slide_key(slide_key: str) -> str:
    key = slide_key.strip()
    return BOARD_SLIDE_KEY_ALIASES.get(key, key)


class BoardCommentaryRequest(BaseModel):
    slide_key: str = Field(min_length=1, max_length=64)


class BoardCommentaryResponse(BaseModel):
    slide_key: str
    commentary: dict[str, str]


class CopilotRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    prefer_live: bool = False


class CopilotResponse(BaseModel):
    answer: str
    as_of_period: str
    context_as_of: str
    context_source: str  # freeze | live
    stale: bool = False
    focus_period: str | None = None


class SlideDeckTemplateResponse(BaseModel):
    loaded: bool
    id: str | None = None
    filename: str | None = None
    slide_count: int | None = None
    byte_size: int | None = None
    sha256: str | None = None
    status: str | None = None
    created_at: str | None = None


class FreezeBlobResponse(BaseModel):
    organization_id: str
    as_of_period: str
    status: str
    context_as_of: str
    stale: bool
    validation_status: str | None = None
    char_count: int | None = None


@board_platform_router.get("/payload", response_model=BoardPlatformPayload)
def board_platform_payload(
    organization_id: uuid.UUID,
    include_commentary: bool = Query(False),
    include_validation: bool = Query(False),
    include_three_statement: bool = Query(False),
    block_on_validation: bool = Query(False),
    db: Session = Depends(get_db),
) -> BoardPlatformPayload:
    try:
        return build_board_platform_payload(
            db,
            organization_id,
            include_commentary=include_commentary,
            include_validation=include_validation,
            include_three_statement=include_three_statement,
            block_on_validation=block_on_validation,
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Board platform payload failed: {type(exc).__name__}: {exc}",
        ) from exc


@board_platform_router.post("/commentary/regenerate", response_model=BoardCommentaryResponse)
def regenerate_slide_commentary(
    organization_id: uuid.UUID,
    body: BoardCommentaryRequest,
    db: Session = Depends(get_db),
) -> BoardCommentaryResponse:
    from app.services.close_context.freeze_blob_service import get_servable_freeze

    org = get_organization_or_404(db, organization_id, module="board_export")
    assert_within_usage_limits(db, org, require_ai=True)
    usage_tokens = set_usage_context(organization_id=organization_id, feature="board_commentary_regenerate")
    as_of, _start_period, _end_period = resolve_org_reporting_window(db, org)

    freeze = get_servable_freeze(db, organization_id, as_of)
    freeze_kwargs = {}
    if freeze is not None:
        freeze_kwargs = {
            "freeze_context_text": freeze.context_text,
            "freeze_context_as_of": freeze.context_as_of_iso,
            "freeze_status": freeze.status,
            "freeze_stale": freeze.stale,
        }

    # Interactive regenerate must finish under ~2 minutes. Numbers come from the
    # slide payload JSON; freeze prose supplies drivers. Collect close-month only
    # so warehouse work does not dominate Claude time.
    token = bind_as_of_period(as_of)
    try:
        bundle = collect_board_platform_bundle(
            db,
            organization_id,
            scenario="Combined",
            start_period=as_of,
            end_period=as_of,
            as_of_period=as_of,
            include_validation=False,
        )
    finally:
        reset_as_of_period(token)
        reset_usage_context(usage_tokens)

    # Board regenerate is best-effort; do not block on pipeline_waterfall_ties fails.
    # Export routes still honor block_on_failure for PPTX/XLSX.

    slide_key = normalize_board_slide_key(body.slide_key)
    allowed = frozenset(BOARD_SLIDE_KEY_ALIASES.values())
    if slide_key not in allowed:
        raise HTTPException(status_code=404, detail=f"Unknown slide key: {body.slide_key}")
    base = build_slide_commentary(bundle, slide_key)
    slide = enrich_slide_with_ai(bundle, slide_key, base, **freeze_kwargs)
    if slide.what_happened and not slide.recommended_actions and not slide.leadership_watch:
        narrative = slide.what_happened
    else:
        narrative = slide.narrative_block() or base.narrative_block() or base.what_happened

    return BoardCommentaryResponse(
        slide_key=slide_key,
        commentary={
            "narrative": narrative,
            "what_happened": slide.what_happened or narrative,
            "why_it_happened": slide.why_it_happened,
            "impact": slide.impact,
            "favorable": slide.favorable,
            "unfavorable": slide.unfavorable,
            "leadership_watch": slide.leadership_watch,
            "recommended_actions": slide.recommended_actions,
        },
    )


@board_platform_router.post("/copilot", response_model=CopilotResponse)
def board_copilot(
    organization_id: uuid.UUID,
    body: CopilotRequest,
    db: Session = Depends(get_db),
) -> CopilotResponse:
    from datetime import datetime, timezone
    import json

    from app.services.close_context.freeze_blob_service import get_servable_freeze

    org = get_organization_or_404(db, organization_id, module="board_export")
    assert_within_usage_limits(db, org, require_ai=True)
    usage_tokens = set_usage_context(organization_id=organization_id, feature="board_copilot")
    as_of, start_period, end_period = resolve_org_reporting_window(db, org)

    focus_period = parse_focus_period_from_question(
        body.question,
        default=as_of,
        start_period=start_period,
        end_period=end_period,
    )

    context_source = "live"
    stale = False
    context_built_at = datetime.now(timezone.utc)
    metrics_blob = ""
    bundle = None
    cash_bridge_table = None
    ts_data = None
    freeze_id: str | None = None
    frozen_evidence: dict | None = None
    frozen_attribution: dict | None = None

    freeze = None if body.prefer_live else get_servable_freeze(db, organization_id, as_of)
    if freeze is not None:
        context_source = "freeze"
        stale = freeze.stale
        context_built_at = freeze.built_at
        # Quality-first for Q&A: prefer freeze, soft-cap so interactive stays under 2 minutes.
        metrics_blob = freeze.context_text or ""
        if len(metrics_blob) > 32000:
            metrics_blob = metrics_blob[:32000] + "\n…[freeze context soft-capped at 32k for Copilot]"
        if focus_period != as_of:
            metrics_blob = (
                f"Copilot focus month: {focus_period} (frozen close pack is {as_of}). "
                "Prefer focus-month detail if present in the pack; otherwise say coverage is limited.\n\n"
                + metrics_blob
            )
        sections = freeze.sections if isinstance(freeze.sections, dict) else {}
        if isinstance(sections.get("evidence_package"), dict):
            frozen_evidence = sections["evidence_package"]
        if isinstance(sections.get("attribution_package"), dict):
            frozen_attribution = sections["attribution_package"]
        freeze_id = f"freeze:{organization_id}:{as_of}"
    else:
        token = bind_as_of_period(as_of)
        try:
            bundle = collect_copilot_bundle(
                db,
                organization_id,
                scenario="Combined",
                start_period=start_period,
                end_period=end_period,
                as_of_period=as_of,
                focus_period=focus_period,
                lightweight=True,
            )
        except Exception as exc:
            reset_usage_context(usage_tokens)
            raise HTTPException(
                status_code=503,
                detail=f"Could not load warehouse metrics for Copilot: {type(exc).__name__}: {exc}",
            ) from exc
        finally:
            reset_as_of_period(token)

        cash_bridge_table = build_cash_bridge_data(
            db,
            organization_id,
            start_period=start_period,
            end_period=end_period,
            as_of=as_of,
        )
        ts_data = build_ts_data(
            db,
            organization_id,
            as_of=as_of,
            start_period=start_period,
            end_period=end_period,
        )
        metrics_blob = copilot_context_blob(
            bundle,
            cash_bridge_table=cash_bridge_table,
            ts_data=ts_data,
            focus_period=focus_period,
            max_chars=48000,
        )
        # Seed a freeze pack in the background so the next Copilot / MD&A call is fast.
        try:
            from app.services.close_context.freeze_blob_service import schedule_auto_freeze_after_validation

            schedule_auto_freeze_after_validation(
                db,
                organization_id,
                validation_status="pass",
                as_of_period=as_of,
                start_period=start_period,
                end_period=end_period,
            )
        except Exception:
            logger.debug("Copilot background freeze schedule skipped", exc_info=True)
        try:
            exec_json = bundle.executive_flow.model_dump(mode="json")
            kpis = exec_json.get("kpis")
            if kpis:
                metrics_blob += "\n\nExecutive KPIs JSON:\n" + str(kpis)[:3000]
        except Exception:
            pass
        context_built_at = datetime.now(timezone.utc)

    if context_built_at.tzinfo is None:
        context_built_at = context_built_at.replace(tzinfo=timezone.utc)
    context_as_of = context_built_at.astimezone(timezone.utc).isoformat()
    freshness_label = "stale freeze" if stale else ("freeze pack" if context_source == "freeze" else "live warehouse")

    from app.services.commentary.attribution_verify import (
        DONT_KNOW_ATTRIBUTION,
        DONT_KNOW_FORWARD,
        apply_forward_looking_policy_to_text,
        attribution_package_for_prompt,
        build_attribution_package_from_copilot_structures,
        build_attribution_package_from_text_blob,
        fail_closed_attribution_text,
        merge_attribution_packages,
        verify_text_attribution,
    )
    from app.services.commentary.citation_verify import (
        fail_closed_citation_text,
        verify_text_citations,
    )
    from app.services.commentary.claim_verify import (
        build_evidence_package_from_copilot_structures,
        evidence_package_for_prompt,
        evidence_values_from_package,
        keep_verified_copilot_sentences,
        without_blob_evidence_keys,
    )

    # The freeze already stores the structured lines. Prose-scraped blob.* keys
    # are not a pass: a figure has to match one of those lines.
    if frozen_evidence is not None:
        evidence_package = frozen_evidence
    else:
        evidence_package = build_evidence_package_from_copilot_structures(
            bundle=bundle,
            ts_data=ts_data,
            cash_bridge_table=cash_bridge_table,
            metrics_blob=metrics_blob,
            focus_period=focus_period,
            freeze_id=freeze_id,
            period_label=as_of,
            org_id=str(organization_id),
            loaded_at=context_as_of,
            is_final=False,
        )
    evidence_package = without_blob_evidence_keys(evidence_package)
    evidence = evidence_values_from_package(evidence_package)

    if frozen_attribution is not None:
        attribution = merge_attribution_packages(
            frozen_attribution,
            build_attribution_package_from_text_blob(metrics_blob),
            metric="copilot_package",
            period=focus_period,
        )
    else:
        attribution = build_attribution_package_from_copilot_structures(
            bundle=bundle,
            cash_bridge_table=cash_bridge_table,
            metrics_blob=metrics_blob,
            focus_period=focus_period,
        )

    evidence_prompt = evidence_package_for_prompt(evidence_package)
    attribution_prompt = attribution_package_for_prompt(attribution)

    try:
        client = build_commentary_llm_client(purpose="interactive")
        raw = client.generate(
            system_prompt=(
                "You are the board Copilot for a B2B SaaS board platform. "
                "Quote only figures that appear in the evidence package values. "
                "If the question needs a figure that is not one of those lines, say the freeze pack does not have that line. "
                "Do not print evidence keys or source paths in the sentence. "
                "Causal / 'what happened' claims may only name drivers in the ATTRIBUTION PACKAGE "
                "(e.g. expansion, churn, payroll, collections). "
                "Multi-driver 'and'/comma lists require every named driver allowlisted. "
                "If a cause is not in allowed_drivers, omit it — do not invent deal-count stories. "
                "Forward-looking / 'watch out' claims must ground in forecast or pipeline "
                "drivers from the attribution package — do not invent future drivers. "
                "When the question names a month, use that month's sections — especially "
                "'Monthly operational cash bridges' and 'Monthly Actual trends'. "
                f"{CLARIFY_BEFORE_WRITE_INTERACTIVE}\n"
                "Use the three-part answer only when the person asks about the company's "
                "numbers, drivers, or this close. Then write 2-3 sentences in each part: "
                "primary driver and variance, the financial and operational root cause, "
                "and the recommended action. Do not use markdown headings. "
                "A greeting or any other question that is not about the books is one plain reply. "
                "Answer the person, then name two or three specific things in this freeze they can open next. "
                "Do not force that reply into the three sections, and do not say a part could not be stated from the close. "
                "Use $ and % consistently. "
                f"Data freshness for this answer: {freshness_label}, context as of {context_as_of}, "
                f"close period {as_of}."
            ),
            user_prompt=(
                f"Organization: {org.name}. Org close month: {as_of}. FY window: {start_period}–{end_period}.\n"
                f"Question focus month: {focus_period}.\n"
                f"Context source: {context_source}"
                f"{' (STALE — last complete freeze)' if stale else ''}. "
                f"Context as of: {context_as_of}.\n"
                f"Metrics:\n{metrics_blob}\n\n"
                "EVIDENCE PACKAGE (post-LLM verify uses this same dict; state only these values):\n"
                f"```json\n{json.dumps(evidence_prompt, indent=2, default=str)}\n```\n\n"
                "ATTRIBUTION PACKAGE (post-LLM attribution verify; name only these drivers):\n"
                f"```json\n{json.dumps(attribution_prompt, indent=2, default=str)}\n```\n\n"
                f"Question: {body.question}\n\n"
                "Respond JSON. "
                'If the question is not about the books: {"mode":"conversation","reply":"...","primary_driver":"","root_cause":"","recommended_action":""}. '
                'If it is about the books: {"mode":"analysis","reply":"","primary_driver":"...","root_cause":"...","recommended_action":"..."}. '
                "Plain sentences only. No markdown."
            ),
            max_tokens=1200,
        )
        from app.services.commentary.claim_verify import DONT_KNOW_NARRATIVE
        from app.services.commentary.copilot_sections import (
            COPILOT_SECTION_MISSING,
            assemble_copilot_answer,
            conversation_reply,
            sections_from_model,
            wants_conversation,
        )

        if not isinstance(raw, dict):
            raise LLMError("Copilot returned an empty response.")
        primary, cause, action = sections_from_model(raw)
        if wants_conversation(raw, body.question):
            reply = conversation_reply(raw)
            if not reply:
                reply = "\n\n".join(
                    part.strip()
                    for part in (primary, cause, action)
                    if part.strip() and COPILOT_SECTION_MISSING not in part
                )
            if not reply:
                reply = (
                    "I'm here. Ask me about ARR, pipeline, cash, GTM, or headcount for this close."
                )
            kept, _claim = keep_verified_copilot_sentences(reply, evidence)
            answer = (
                kept.strip()
                if kept.strip() and kept.strip() != DONT_KNOW_NARRATIVE
                else reply
            )
            reset_usage_context(usage_tokens)
            return CopilotResponse(
                answer=answer,
                as_of_period=as_of,
                context_as_of=context_as_of,
                context_source=context_source,
                stale=stale,
                focus_period=focus_period,
            )

        def finish_section(text: str) -> str:
            body = (text or "").strip()
            if not body:
                return COPILOT_SECTION_MISSING
            kept, claim_result = keep_verified_copilot_sentences(body, evidence)
            if not claim_result.ok:
                logger.warning(
                    "P15 Copilot dropped sentences that did not match freeze lines: %s",
                    claim_result.summary(),
                )
            if not kept.strip() or kept.strip() == DONT_KNOW_NARRATIVE:
                return COPILOT_SECTION_MISSING
            attr_result = verify_text_attribution(kept, attribution)
            if not attr_result.ok:
                logger.warning(
                    "P15 Copilot attribution strip (allowlist_size=%s): %s",
                    attr_result.allowlist_size,
                    attr_result.summary(),
                )
                kept = fail_closed_attribution_text(
                    kept, attr_result, policy="interactive"
                )
            if kept.strip() == DONT_KNOW_ATTRIBUTION:
                return COPILOT_SECTION_MISSING
            kept, fwd_result = apply_forward_looking_policy_to_text(
                kept, attribution, policy="interactive"
            )
            if not fwd_result.ok:
                logger.warning(
                    "P15 Copilot forward-looking strip: %s",
                    fwd_result.summary(),
                )
            if kept.strip() == DONT_KNOW_FORWARD:
                return COPILOT_SECTION_MISSING
            cite_result = verify_text_citations(kept, evidence_package)
            if not cite_result.ok:
                logger.warning(
                    "P15 Copilot citation-verify soft-warn (numbers trusted): %s",
                    cite_result.summary(),
                )
                kept = fail_closed_citation_text(
                    kept, cite_result, policy="interactive"
                )
            return kept.strip() or COPILOT_SECTION_MISSING

        answer = assemble_copilot_answer(
            finish_section(primary),
            finish_section(cause),
            finish_section(action),
        )
    except LLMError as exc:
        reset_usage_context(usage_tokens)
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        reset_usage_context(usage_tokens)
        raise HTTPException(
            status_code=503,
            detail=f"SMPL Copilot failed: {type(exc).__name__}: {exc}",
        ) from exc

    reset_usage_context(usage_tokens)
    return CopilotResponse(
        answer=answer,
        as_of_period=as_of,
        context_as_of=context_as_of,
        context_source=context_source,
        stale=stale,
        focus_period=focus_period,
    )


@board_platform_router.post("/freeze-context", response_model=FreezeBlobResponse)
def freeze_close_context(
    organization_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> FreezeBlobResponse:
    """Build/store a COMPLETE close-context freeze pack for the org close period."""
    from app.services.close_context.freeze_blob_service import build_and_store_freeze_blob

    org = get_organization_or_404(db, organization_id, module="board_export")
    as_of, start_period, end_period = resolve_org_reporting_window(db, org)
    token = bind_as_of_period(as_of)
    try:
        freeze = build_and_store_freeze_blob(
            db,
            organization_id,
            as_of_period=as_of,
            start_period=start_period,
            end_period=end_period,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail=f"Freeze context failed: {type(exc).__name__}: {exc}",
        ) from exc
    finally:
        reset_as_of_period(token)

    return FreezeBlobResponse(
        organization_id=str(organization_id),
        as_of_period=freeze.as_of_period,
        status=freeze.status,
        context_as_of=freeze.context_as_of_iso,
        stale=freeze.stale,
        validation_status=freeze.validation_status,
        char_count=len(freeze.context_text) if freeze.context_text else 0,
    )


@board_platform_router.get("/freeze-context", response_model=FreezeBlobResponse)
def get_freeze_close_context(
    organization_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> FreezeBlobResponse:
    """Inspect the servable freeze pack (COMPLETE or labeled STALE)."""
    from app.services.close_context.freeze_blob_service import get_servable_freeze

    org = get_organization_or_404(db, organization_id, module="board_export")
    as_of, _, _ = resolve_org_reporting_window(db, org)
    freeze = get_servable_freeze(db, organization_id, as_of)
    if freeze is None:
        raise HTTPException(status_code=404, detail="No COMPLETE/STALE freeze pack for this close period")
    return FreezeBlobResponse(
        organization_id=str(organization_id),
        as_of_period=freeze.as_of_period,
        status=freeze.status,
        context_as_of=freeze.context_as_of_iso,
        stale=freeze.stale,
        validation_status=freeze.validation_status,
        char_count=len(freeze.context_text) if freeze.context_text else 0,
    )


def _slide_deck_response(row) -> SlideDeckTemplateResponse:
    if row is None:
        return SlideDeckTemplateResponse(loaded=False)
    created = row.created_at.isoformat() if row.created_at is not None else None
    return SlideDeckTemplateResponse(
        loaded=True,
        id=str(row.id),
        filename=row.filename,
        slide_count=row.slide_count,
        byte_size=row.byte_size,
        sha256=row.sha256,
        status=row.status,
        created_at=created,
    )


@board_platform_router.get("/slide-template", response_model=SlideDeckTemplateResponse)
def get_slide_deck_template(
    organization_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> SlideDeckTemplateResponse:
    """The company's active board deck, without the file bytes."""
    from app.services.close_context.slide_deck_template import active_slide_deck

    get_organization_or_404(db, organization_id, module="board_export")
    return _slide_deck_response(active_slide_deck(db, organization_id))


@board_platform_router.post("/slide-template", response_model=SlideDeckTemplateResponse)
async def store_slide_deck_template(
    organization_id: uuid.UUID = Form(...),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
) -> SlideDeckTemplateResponse:
    """Store a company's PowerPoint as the active board template."""
    from app.services.close_context.slide_deck_template import SlideDeckRejected, store_slide_deck

    get_organization_or_404(db, organization_id, module="board_export")
    raw = await file.read()
    try:
        row = store_slide_deck(db, organization_id, raw, file.filename)
    except SlideDeckRejected as exc:
        raise HTTPException(status_code=400, detail=exc.message) from exc
    return _slide_deck_response(row)


class DeckPaletteUpdate(BaseModel):
    colors: dict[str, str | None] = Field(default_factory=dict)
    reset: bool = False


class DeckRecordResponse(BaseModel):
    organization_id: str
    close_month: str | None = None
    fiscal_year_end_month: int
    presentation: str
    template_filename: str | None = None
    palette_custom: bool
    palette_stored: dict[str, str]
    palette: dict[str, str]


def _deck_record_response(db: Session, org) -> DeckRecordResponse:
    from app.services.close_context.slide_deck_template import active_slide_deck
    from app.services.reporting.deck_palette import company_deck_record

    template = active_slide_deck(db, org.id)
    record = company_deck_record(
        organization_id=org.id,
        close_month=org.close_month,
        fiscal_year_end_month=org.fiscal_year_end_month,
        palette_raw=org.deck_palette,
        template_filename=template.filename if template is not None else None,
    )
    return DeckRecordResponse.model_validate(record)


@board_platform_router.get("/deck-record", response_model=DeckRecordResponse)
def get_company_deck_record(
    organization_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> DeckRecordResponse:
    """Close month, fiscal year, deck colors, and whether the company uses our deck."""
    org = get_organization_or_404(db, organization_id, module="board_export")
    return _deck_record_response(db, org)


class CompanyProfileUpdate(BaseModel):
    profile: dict[str, Any] = Field(default_factory=dict)


@board_platform_router.get("/company-profile")
def get_company_profile(
    organization_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Who the company is, as recorded, and the fields it has not provided."""
    from app.services.company_profile import FIELD_LABELS, load_company_profile

    get_organization_or_404(db, organization_id)
    return {**load_company_profile(db, organization_id), "labels": FIELD_LABELS}


@board_platform_router.put("/company-profile")
def save_company_profile_route(
    organization_id: uuid.UUID,
    body: CompanyProfileUpdate,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Replace the company's profile. Blank fields are cleared."""
    from app.services.company_profile import FIELD_LABELS, CompanyProfileRejected, save_company_profile

    get_organization_or_404(db, organization_id)
    try:
        record = save_company_profile(db, organization_id, body.profile)
    except CompanyProfileRejected as exc:
        raise HTTPException(status_code=400, detail=exc.message) from exc
    return {**record, "labels": FIELD_LABELS}


@board_platform_router.put("/deck-record", response_model=DeckRecordResponse)
def save_company_deck_palette(
    organization_id: uuid.UUID,
    body: DeckPaletteUpdate,
    db: Session = Depends(get_db),
) -> DeckRecordResponse:
    """Store colors for our board deck. An empty palette keeps the shipped colors."""
    from app.services.reporting.deck_palette import DeckPaletteRejected, merge_palette

    org = get_organization_or_404(db, organization_id, module="board_export")
    try:
        org.deck_palette = merge_palette(org.deck_palette, body.colors, reset=body.reset)
    except DeckPaletteRejected as exc:
        raise HTTPException(status_code=400, detail=exc.message) from exc
    db.add(org)
    db.commit()
    db.refresh(org)
    return _deck_record_response(db, org)
