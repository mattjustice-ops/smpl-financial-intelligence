"""Milestone 1 Campfire quality gate — checklist automation for two closes.

See docs/commentary/gates/M1_CAMPFIRE_GATE.md. Board prose must foot, use real
counterparties (or uncoded), txn labels when present, and stay question-free.
"""

from __future__ import annotations

import re
from typing import Any

from app.services.commentary.standard_checks import prose_has_forbidden_markers
from app.services.commentary.standard_package import UNCODED_COUNTERPARTY, is_placeholder_counterparty
from app.services.commentary.standard_writer import ending_balance_bit
from app.services.commentary.why_rank import trips_materiality

_HEDGE = re.compile(
    r"\b(may reflect|confirm whether|might be|could be|possibly|suggests that)\b",
    re.IGNORECASE,
)
_TO_ENDING = re.compile(
    r"\b(increased|decreased)\s+\$[\d,.]+[km]?\s+to\s+(\$[\d,.]+[km]?)",
    re.IGNORECASE,
)
_CURRENCY = re.compile(r"\$(\d[\d,]*(?:\.\d+)?)([kmKM])?")


def _num(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number:
        return None
    return number


def _dollars_from_text(token: str) -> float | None:
    match = _CURRENCY.fullmatch(token.strip())
    if not match:
        return None
    raw = float(match.group(1).replace(",", ""))
    suffix = (match.group(2) or "").lower()
    if suffix == "k":
        return raw * 1_000
    if suffix == "m":
        return raw * 1_000_000
    return raw


def check_prose_board_safe(paragraph: str) -> list[str]:
    """No questions, hedges, or forbidden markers on the board."""
    fails: list[str] = []
    if prose_has_forbidden_markers(paragraph):
        fails.append("forbidden_markers")
    if "?" in (paragraph or ""):
        fails.append("question_mark")
    if _HEDGE.search(paragraph or ""):
        fails.append("speculative_hedge")
    return fails


def check_direction_honesty(paragraph: str, *, current: float | None, prior: float | None, variance: float | None) -> list[str]:
    """Every increased/decreased … to $Y on the parent must pass ending_balance_bit."""
    fails: list[str] = []
    if variance is None:
        return fails
    for match in _TO_ENDING.finditer(paragraph or ""):
        ending_token = match.group(2)
        stated = _dollars_from_text(ending_token)
        if stated is None:
            fails.append("unparsed_ending " + ending_token)
            continue
        if current is not None and abs(stated - abs(current)) > 1.0 and abs(stated - current) > 1.0:
            # Parent ending in text should match current (display rounding OK).
            if abs(_display_round(current) - stated) > 1.0:
                fails.append("ending_mismatch " + ending_token)
        bit = ending_balance_bit(variance, current, prior)
        if not bit:
            fails.append("false_to_ending " + ending_token)
    return fails


def _display_round(amount: float) -> float:
    abs_amt = abs(amount)
    if abs_amt >= 1_000_000:
        return round(abs_amt / 1_000_000, 2) * 1_000_000
    if abs_amt >= 1_000:
        return round(abs_amt / 1_000, 2) * 1_000
    if abs_amt < 100:
        return round(abs_amt, 2)
    return float(round(abs_amt))


def check_coverage_xor(evidence: dict[str, Any], paragraph: str) -> list[str]:
    """Material lines must appear in prose; sub-threshold lines must not lead a sentence."""
    fails: list[str] = []
    materiality = _num(evidence.get("materiality")) or 10_000.0
    lines = list(evidence.get("lines") or [])
    blob = paragraph or ""
    for line in lines:
        label = str(line.get("label") or "").strip()
        variance = _num(line.get("variance"))
        prior = _num(line.get("comparison_amount"))
        if not label or variance is None:
            continue
        flagged = trips_materiality(variance, base=prior, floor=materiality)
        # Leading sentence mention (start of line or after newline).
        lead = re.search(rf"(^|\n){re.escape(label)}\b", blob)
        if flagged and not lead and label.casefold() not in blob.casefold():
            # Department rollups may name the dept without the full GL label.
            dept = str(line.get("department") or "").strip()
            if dept and re.search(rf"(^|\n){re.escape(dept)}\b", blob):
                continue
            # Account number stripped labels in dept sentences.
            bare = re.sub(r"^\d{3,5}\s+", "", label).strip()
            if bare and bare.casefold() in blob.casefold():
                continue
            fails.append("missing_material_line " + label)
        if not flagged and lead:
            fails.append("subthreshold_lead " + label)
    return fails


def check_counterparties(evidence: dict[str, Any], paragraph: str) -> list[str]:
    """No invented dept-as-vendor; uncoded must be stated when events are blank."""
    fails: list[str] = []
    low = (paragraph or "").casefold()
    for event in evidence.get("events") or []:
        if not isinstance(event, dict):
            continue
        party = str(event.get("customer") or event.get("counterparty") or "").strip()
        bucket = str(event.get("bucket") or "")
        if not party:
            if UNCODED_COUNTERPARTY not in low and "uncoded" not in low:
                # Only required when the event is material enough to publish.
                amt = _num(event.get("amount")) or 0.0
                if abs(amt) >= 10_000:
                    fails.append("uncoded_not_stated")
            continue
        if is_placeholder_counterparty(party, bucket=bucket):
            if party.casefold() in low and "uncoded" not in low:
                fails.append("placeholder_vendor_in_prose " + party)
    return fails


def check_txn_findings_when_present(evidence: dict[str, Any], paragraph: str) -> list[str]:
    """When package events carry move labels, prose should use finding language."""
    fails: list[str] = []
    package = evidence.get("standard_package") or {}
    events = list(package.get("events") or [])
    if not events:
        return fails
    low = (paragraph or "").casefold()
    labeled = [
        e
        for e in events
        if str(e.get("move_label") or "").strip()
        and not e.get("placeholder")
        and str(e.get("counterparty") or "").strip()
    ]
    # m2-g6: a family line whose web is missing does not print the txn chip.
    web_lines = {
        str(lc.get("id") or "")
        for lc in (package.get("line_changes") or [])
        if str(lc.get("escalation") or "") == "web"
    }
    queued_lines = {
        str(item.get("line_change_id") or "")
        for item in list(evidence.get("missing_feed_queue") or [])
        + list(evidence.get("review_queue") or [])
        if str(item.get("kind") or "") == "missing_feed"
    }
    held_lines = web_lines & queued_lines
    if held_lines:
        linked: dict[str, set[str]] = {}
        for link in package.get("links") or []:
            evt_id = str(link.get("event_id") or "")
            line_id = str(link.get("line_change_id") or "")
            if evt_id and line_id:
                linked.setdefault(evt_id, set()).add(line_id)
        labeled = [
            e
            for e in labeled
            if not (
                linked.get(str(e.get("id") or ""))
                and linked[str(e.get("id") or "")] <= held_lines
            )
        ]
    if not labeled:
        return fails
    # At least one real counterparty or uncoded should appear.
    if "uncoded" not in low and not any(
        str(e.get("counterparty") or "").casefold() in low for e in labeled
    ):
        fails.append("txn_findings_missing_from_prose")
    return fails


def check_no_coa_dump(paragraph: str) -> list[str]:
    """account×dept publish should not dump every GL as its own What line.

    Revenue product lines often start with a CoA number (4000 Subscription) —
    that is not a dump. Flag only numbered leads that also carry (Department).
    """
    fails: list[str] = []
    leads = 0
    dumpish = 0
    for line in (paragraph or "").splitlines():
        text = line.strip()
        if not text:
            continue
        leads += 1
        if re.match(r"^\d{3,5}\s+.+\([^)]+\)\s+(increased|decreased|rose|fell)\b", text):
            dumpish += 1
    if leads >= 4 and dumpish >= max(3, leads - 1):
        fails.append("coa_dump")
    return fails


def evaluate_section(paragraph: str, evidence: dict[str, Any]) -> dict[str, Any]:
    """Run the Campfire checklist for one section paragraph + evidence."""
    parent = evidence.get("parent") or {}
    variance = _num(parent.get("variance"))
    current = _num(parent.get("current"))
    prior = _num(parent.get("comparison_amount"))
    fails: list[str] = []
    fails.extend(check_prose_board_safe(paragraph))
    fails.extend(check_direction_honesty(paragraph, current=current, prior=prior, variance=variance))
    fails.extend(check_coverage_xor(evidence, paragraph))
    fails.extend(check_counterparties(evidence, paragraph))
    fails.extend(check_txn_findings_when_present(evidence, paragraph))
    fails.extend(check_no_coa_dump(paragraph))
    # Foot: package review queue should not hold an open parent tie_gap for the lede.
    queue = evidence.get("review_queue") or (evidence.get("standard_package") or {}).get("review_queue") or []
    for item in queue:
        kind = str(item.get("kind") or "")
        msg = str(item.get("message") or "")
        if kind == "tie_gap" and "departments miss the parent" in msg:
            fails.append("parent_tie_gap")
    return {
        "ok": not fails,
        "fails": fails,
        "paragraph": paragraph,
    }
