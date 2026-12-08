"""m2-g6: when a Campfire txn comment is enough vs when an M2 web must fire.

Immaterial lines stay silent (Milestone 1). A material line whose account
family has no evidence web keeps the Campfire counterparty comment. A material
line in a family that has a web must cite that web or queue the missing feed.
The txn comment is not the Why for that line.
"""

from __future__ import annotations

from typing import Any

from app.services.commentary.evidence_webs import m2_drivers_for_account
from app.services.commentary.standard_checks import (
    KIND_COMPENSATION,
    KIND_HOSTING,
    KIND_IMPLEMENTATION,
    KIND_MARKETING,
    KIND_SOFTWARE,
    classify_account_kind,
)
from app.services.commentary.why_rank import trips_materiality

ESCALATION_SILENCE = "silence"
ESCALATION_LEDGER = "ledger"
ESCALATION_WEB = "web"


def escalation_for_line(
    *,
    label: str,
    amount: float | None,
    base: float | None = None,
    floor: float | None = None,
    driver_label: str = "",
) -> str:
    """Return silence, ledger, or web for one line change."""
    if not trips_materiality(amount, base=base, floor=floor):
        return ESCALATION_SILENCE
    kind = classify_account_kind(label, driver_label=driver_label)
    if m2_drivers_for_account(kind):
        return ESCALATION_WEB
    return ESCALATION_LEDGER


def withhold_counterparty_why(*, escalation: str, web_cited: bool) -> bool:
    """A missing web cannot be replaced by a counterparty comment.

    Ledger lines keep the Campfire txn comment. A family line keeps it only
    once the web itself is in the sentence.
    """
    return (escalation or "") == ESCALATION_WEB and not web_cited


def _join_names(names: list[str]) -> str:
    cleaned = [n for n in names if n]
    if not cleaned:
        return ""
    if len(cleaned) == 1:
        return cleaned[0]
    if len(cleaned) == 2:
        return cleaned[0] + " and " + cleaned[1]
    return ", ".join(cleaned[:-1]) + ", and " + cleaned[-1]


def _usage_clause(evidence: dict[str, Any]) -> str:
    usage = evidence.get("vendor_usage")
    if not isinstance(usage, dict) or not usage.get("ships"):
        return ""
    vendors = [str(v).strip() for v in (usage.get("vendors") or []) if str(v).strip()]
    if vendors:
        return "usage meters loaded for " + _join_names(vendors[:4])
    count = usage.get("row_count")
    try:
        n = int(count) if count is not None else 0
    except (TypeError, ValueError):
        n = 0
    if n > 0:
        return f"usage meters loaded ({n} rows)"
    return ""


def _labor_clause(evidence: dict[str, Any]) -> str:
    bridge = evidence.get("labor_cost_bridge")
    if not isinstance(bridge, dict) or not bridge.get("ships"):
        return ""
    facts = bridge.get("facts") if isinstance(bridge.get("facts"), dict) else {}
    heads = facts.get("heads") if isinstance(facts.get("heads"), dict) else {}
    opening = heads.get("opening")
    ending = heads.get("ending")
    try:
        if opening is not None and ending is not None:
            return f"headcount {int(opening)} to {int(ending)} on the labor bridge"
    except (TypeError, ValueError):
        pass
    labels = [
        str(bar.get("label") or "").strip()
        for bar in (bridge.get("printed_bars") or [])
        if isinstance(bar, dict) and str(bar.get("label") or "").strip()
    ]
    if labels:
        return "labor bridge loaded (" + _join_names(labels[:3]) + ")"
    return ""


def _ops_count_clause(evidence: dict[str, Any], label: str) -> str:
    stamp = evidence.get("operational_volumes")
    if not isinstance(stamp, dict) or not stamp.get("ships"):
        return ""
    bits: list[str] = []
    for fact in stamp.get("facts") or []:
        if not isinstance(fact, dict):
            continue
        if str(fact.get("line") or "").casefold() != label.casefold():
            continue
        name = str(fact.get("label") or "").strip()
        current = fact.get("current")
        if not name or current is None:
            continue
        try:
            bits.append(f"{int(round(float(current)))} {name}")
        except (TypeError, ValueError):
            continue
    return _join_names(bits[:3])


def _funnel_clause(evidence: dict[str, Any]) -> str:
    raw = evidence.get("marketing_funnel") or evidence.get("funnel")
    if not isinstance(raw, dict) or raw.get("ships") is False:
        return ""
    counts = raw.get("counts") if isinstance(raw.get("counts"), dict) else raw
    bits: list[str] = []
    for key, title in (("mqls", "MQLs"), ("sqls", "SQLs"), ("opportunities", "opportunities")):
        value = counts.get(key) if isinstance(counts, dict) else None
        if value is None:
            continue
        try:
            bits.append(f"{int(round(float(value)))} {title}")
        except (TypeError, ValueError):
            continue
    return _join_names(bits[:3])


def attached_web_clause(*, label: str, evidence: dict[str, Any] | None) -> str:
    """Sentence fragment from a web that is already on the pack.

    Empty when the pack has nothing citeable. The caller queues in that case.
    Dollars stay on the line drivers; this clause does not invent amounts.
    """
    ev = evidence or {}
    kind = classify_account_kind(label)
    if kind in {KIND_HOSTING, KIND_SOFTWARE}:
        return _usage_clause(ev)
    if kind == KIND_COMPENSATION:
        return _labor_clause(ev)
    if kind == KIND_IMPLEMENTATION:
        return _ops_count_clause(ev, label)
    if kind == KIND_MARKETING:
        return _funnel_clause(ev)
    return ""
