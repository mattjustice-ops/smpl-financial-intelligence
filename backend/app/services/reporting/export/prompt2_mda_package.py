"""Prompt 2: Claude generates MD&A variance commentary JSON; inject into Excel template."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from app.core.config import _BACKEND_ROOT
from app.services.commentary.llm_factory import build_commentary_llm_client
from app.services.reporting.export.mda_package_data import loaded_sides
from app.services.reporting.export.mda_package_injection import (
    build_mda_package_xlsx_bytes,
    resolve_mda_package_template,
    trim_commentary_response,
)
from app.services.reporting.export.mda_package_payload import build_mda_package_payload
from app.services.company_profile import company_context_for_prompt
from app.services.reporting.export.prompt2_system import PROMPT2_SYSTEM
from app.services.reporting.export.prompt5_deck import _marketing_by_channel
from app.services.reporting.export.schemas import ReportingBundle

logger = logging.getLogger(__name__)

ARCHIVE_DIR = _BACKEND_ROOT / "tmp" / "mda-package-archive"
MDA_COMMENTARY_MAX_TOKENS = 24000

# The verifiers replace a rejected string with one of these sentinels. They are
# internal outcomes, not commentary, so they must never reach a customer's cell.
_DK_PREFIX = "I don't know"


def _blank_unverified_cells(node: Any) -> tuple[Any, int]:
    """Recursively replace verification sentinels with empty strings.

    Returns the cleaned structure and the number of cells blanked.
    """
    if isinstance(node, str):
        return ("", 1) if node.lstrip().startswith(_DK_PREFIX) else (node, 0)
    if isinstance(node, dict):
        out: dict[Any, Any] = {}
        total = 0
        for key, value in node.items():
            out[key], count = _blank_unverified_cells(value)
            total += count
        return out, total
    if isinstance(node, list):
        cleaned: list[Any] = []
        total = 0
        for value in node:
            new_value, count = _blank_unverified_cells(value)
            cleaned.append(new_value)
            total += count
        return cleaned, total
    return node, 0


def build_prompt2_user_message(
    bundle: ReportingBundle,
    *,
    ts_data: dict[str, Any] | None = None,
    cash_bridge_data: dict[str, Any] | None = None,
    freeze_context_text: str | None = None,
    freeze_context_as_of: str | None = None,
    freeze_status: str | None = None,
    freeze_stale: bool = False,
) -> str:
    from app.services.reporting.export.freeze_prompt import format_freeze_prompt_block

    payload = build_mda_package_payload(
        bundle, ts_data=ts_data, cash_bridge_data=cash_bridge_data
    )
    # Quality-first: never truncate freeze prose for Prompt 2 — numbers still come from JSON.
    freeze_max = None
    freeze_block = format_freeze_prompt_block(
        context_text=freeze_context_text,
        context_as_of=freeze_context_as_of,
        status=freeze_status,
        stale=freeze_stale,
        max_chars=freeze_max,
        number_guidance=(
            "Use this freeze for narrative tone, operational drivers, and period framing. "
            "Dollar / percent figures must still come from DATA PAYLOAD JSON only — never invent."
        ),
    )
    return (
        "Generate the complete MD&A variance commentary package for the close period below.\n"
        "Return a single JSON object keyed by sheet name. Each row_id must include the three "
        "commentary columns (or description/recommended_action for risks_and_opportunities).\n"
        "Be comprehensive: cover each payload row with specific, board-ready commentary — "
        "do not shorten into generic summaries.\n"
        "Use only metrics present in the payload — never invent dollars or percentages.\n"
        "Cite each material dollar/percent with a _sources key, table.column, formula_id, "
        "or ENGINE_PATH — e.g. '$110,000 (mrr_waterfall.ending_mrr)'.\n"
        "Causal / attribution language may only name drivers in "
        "attribution_package.allowed_drivers; multi-driver 'and'/comma lists require "
        "every named driver allowlisted; if that list is empty, restate metrics "
        "without inventing causes.\n\n"
        f"{company_context_for_prompt(bundle.company_profile)}\n\n"
        f"{freeze_block}"
        f"DATA PAYLOAD (JSON):\n{json.dumps(payload, separators=(',', ':'))}"
    )


def _archive_artifacts(period: str, payload: dict[str, Any], commentary: dict[str, Any], xlsx: bytes) -> None:
    try:
        dest = ARCHIVE_DIR / period
        dest.mkdir(parents=True, exist_ok=True)
        (dest / f"mda_package_payload_{period}.json").write_text(
            json.dumps(payload, indent=2), encoding="utf-8"
        )
        (dest / f"mda_package_commentary_{period}.json").write_text(
            json.dumps(commentary, indent=2), encoding="utf-8"
        )
        (dest / f"SMPL_MDA_Package_{period}.xlsx").write_bytes(xlsx)
    except OSError as exc:
        logger.warning("Could not archive MDA package artifacts: %s", exc)


def build_claude_mda_package_xlsx_bytes(
    bundle: ReportingBundle,
    *,
    ts_data: dict[str, Any] | None = None,
    cash_bridge_data: dict[str, Any] | None = None,
    max_retries: int = 1,
    skip_claude: bool = False,
    freeze_context_text: str | None = None,
    freeze_context_as_of: str | None = None,
    freeze_status: str | None = None,
    freeze_stale: bool = False,
) -> tuple[bytes, str]:
    """Prompt 2: Claude commentary JSON + SMPL_MDA_Package template injection."""
    template = resolve_mda_package_template()
    if template is None:
        raise FileNotFoundError(
            "SMPL_MDA_Package template not found. Set MDA_PACKAGE_TEMPLATE or restore "
            "backend/templates/mda/SMPL_MDA_Package_Template.xlsx."
        )

    payload = build_mda_package_payload(
        bundle, ts_data=ts_data, cash_bridge_data=cash_bridge_data
    )
    deck = payload.get("deck_payload") or {}
    channels = _marketing_by_channel(bundle, bundle.as_of_period)
    display = payload.get("variance_commentary_display")
    risks = ((payload.get("sheets") or {}).get("risks_and_opportunities") or {}).get("rows") or []

    # Every comment in this workbook is against budget. Without one there is nothing to write.
    no_budget = not any(loaded_sides(bundle, ts_data)["budget"].values())
    if skip_claude or no_budget:
        commentary: dict[str, Any] = {}
        if no_budget:
            note = f"No budget is loaded for {payload['close_period_label']}."
            commentary = {"variance_commentary": {"vc_arr_ending": {"period_vs_budget": note}}}
        xlsx_bytes = build_mda_package_xlsx_bytes(
            template_path=template,
            commentary=commentary,
            close_period=bundle.as_of_period,
            display=display,
            bundle=bundle,
            deck=deck,
            ts_data=ts_data,
            cash_bridge_data=cash_bridge_data,
            channels=channels,
            risks=risks,
        )
        _archive_artifacts(bundle.as_of_period, payload, commentary, xlsx_bytes)
        return xlsx_bytes, "metrics_only"

    client = build_commentary_llm_client(purpose="export")
    user_message = build_prompt2_user_message(
        bundle,
        ts_data=ts_data,
        cash_bridge_data=cash_bridge_data,
        freeze_context_text=freeze_context_text,
        freeze_context_as_of=freeze_context_as_of,
        freeze_status=freeze_status,
        freeze_stale=freeze_stale,
    )

    last_error = ""
    commentary = {}
    for attempt in range(max_retries + 1):
        try:
            if hasattr(client, "generate"):
                raw = client.generate(  # type: ignore[attr-defined]
                    system_prompt=PROMPT2_SYSTEM,
                    user_prompt=user_message,
                    max_tokens=MDA_COMMENTARY_MAX_TOKENS,
                )
            else:
                raise RuntimeError("LLM client does not support JSON generation.")
            commentary = trim_commentary_response(raw)
            if not commentary.get("variance_commentary"):
                raise RuntimeError("Claude response missing variance_commentary sheet.")

            # P15 hard block: variance display must tie to period_matrix before emit.
            from app.services.reporting.export.board_platform_metrics import (
                evidence_values_from_mda_payload,
                verify_variance_commentary_tieout,
            )
            from app.services.commentary.attribution_verify import (
                build_attribution_package_from_mda_payload,
                raise_if_attribution_fully_unverifiable,
                verify_nested_commentary_attribution,
            )
            from app.services.commentary.citation_verify import (
                verify_nested_commentary_citations,
            )
            from app.services.commentary.claim_verify import (
                CommentaryIntegrityError,
                attach_sources_to_values,
                verify_nested_commentary_strings,
            )

            display = payload.get("variance_commentary_display") or {}
            matrix = (payload.get("deck_payload") or {}).get("period_matrix") or {}
            verify_variance_commentary_tieout(display, matrix, fail_closed=True)

            evidence_values = evidence_values_from_mda_payload(payload)
            # Prefer serialized evidence_package.values when present (same dict shown to LLM).
            ep = payload.get("evidence_package") or {}
            if ep.get("values"):
                from app.services.commentary.claim_verify import _to_decimal

                merged = dict(evidence_values)
                for k, v in (ep.get("values") or {}).items():
                    num = _to_decimal(v)
                    if num is not None:
                        merged[str(k)] = num
                evidence_values = merged

            commentary, claim_result = verify_nested_commentary_strings(
                commentary, evidence_values
            )
            if not claim_result.ok:
                logger.warning(
                    "P15 MD&A claim-verify stripped/omitted unverifiable claims: %s",
                    claim_result.summary(),
                )
            # If every variance cell was wiped to don't-know after inventing numbers, block emit.
            vc = commentary.get("variance_commentary") or {}
            dont_know_marker = "could not be verified against engine evidence"
            vc_texts = []
            for row in vc.values():
                if isinstance(row, dict):
                    vc_texts.extend(str(v) for v in row.values() if isinstance(v, str))
            if vc_texts and all(dont_know_marker in t for t in vc_texts):
                raise CommentaryIntegrityError(
                    "P15 fail-closed: MD&A variance commentary had no verifiable numeric claims; "
                    f"blocking package emit. {claim_result.summary(max_failures=8)}",
                    result=claim_result,
                )

            attribution = payload.get("attribution_package") or build_attribution_package_from_mda_payload(
                payload
            )
            commentary, attr_result = verify_nested_commentary_attribution(
                commentary, attribution
            )
            if not attr_result.ok:
                logger.warning(
                    "P15 MD&A attribution-verify stripped/omitted unverifiable drivers: %s",
                    attr_result.summary(),
                )
            raise_if_attribution_fully_unverifiable(commentary, attr_result)

            # Post-LLM citation check: material $/% must cite _sources keys.
            sources = ep.get("_sources") if isinstance(ep, dict) else None
            if not isinstance(sources, dict) or not sources:
                sources = attach_sources_to_values(
                    {k: str(v) for k, v in evidence_values.items()},
                    period_label=str(
                        payload.get("close_period_label")
                        or payload.get("close_period")
                        or ""
                    )
                    or None,
                    org_id=(str(ep.get("org_id") or "") or None) if isinstance(ep, dict) else None,
                    loaded_at=(str(ep.get("loaded_at") or "") or None) if isinstance(ep, dict) else None,
                    is_final=ep.get("is_final") if isinstance(ep, dict) else None,
                )
            commentary, cite_result = verify_nested_commentary_citations(
                commentary, sources
            )
            if not cite_result.ok:
                logger.warning(
                    "P15 MD&A citation-verify stripped/omitted uncited claims: %s",
                    cite_result.summary(),
                )
            cite_marker = "without a verifiable _sources citation"
            cite_texts = []
            vc_after = commentary.get("variance_commentary") or {}
            for row in vc_after.values():
                if isinstance(row, dict):
                    cite_texts.extend(str(v) for v in row.values() if isinstance(v, str))
            if cite_texts and all(cite_marker in t for t in cite_texts):
                raise CommentaryIntegrityError(
                    "P15 fail-closed: MD&A variance commentary had no verifiable "
                    "_sources citations; blocking package emit. "
                    f"{cite_result.summary(max_failures=8)}",
                )

            from app.services.commentary.narrative_verify import (
                evidence_close_period,
                verify_nested_commentary_narrative,
            )

            commentary, narr_result = verify_nested_commentary_narrative(
                commentary,
                close_period=evidence_close_period(payload)
                or str(bundle.as_of_period or "")[:7]
                or None,
                policy="strict",
                strip=True,
            )
            if not narr_result.ok:
                logger.warning(
                    "P15 MD&A narrative-verify soft-warn / strip: %s",
                    narr_result.summary(),
                )

            payload_warnings = payload.get("payload_warnings") or []
            if payload_warnings:
                logger.warning("MDA package payload warnings: %s", "; ".join(payload_warnings))

            # Blank rejected cells rather than shipping the verification sentinel as
            # prose. This runs after the fail-closed citation gate above so that gate
            # still sees the markers and can block a wholly unverified package; from
            # here on an empty cell is the honest output, since the alternative was a
            # workbook that told the reader "I don't know" in the commentary column.
            commentary, blanked = _blank_unverified_cells(commentary)
            if blanked:
                logger.warning(
                    "P15 MD&A: blanked %d unverified commentary cell(s) before write",
                    blanked,
                )

            xlsx_bytes = build_mda_package_xlsx_bytes(
                template_path=template,
                commentary=commentary,
                close_period=bundle.as_of_period,
                display=display,
                bundle=bundle,
                deck=deck,
                ts_data=ts_data,
                cash_bridge_data=cash_bridge_data,
                channels=channels,
                risks=risks,
            )
            _archive_artifacts(bundle.as_of_period, payload, commentary, xlsx_bytes)
            return xlsx_bytes, "claude_prompt2"
        except Exception as exc:
            last_error = str(exc)
            logger.warning("Prompt 2 MDA package attempt %s failed: %s", attempt + 1, last_error)

    raise RuntimeError(
        f"Claude MDA package generation failed after retries. Last error: {last_error or 'unknown'}"
    )
