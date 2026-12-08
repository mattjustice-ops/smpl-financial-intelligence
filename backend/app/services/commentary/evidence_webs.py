"""M2-g0 evidence-web registry.

Maps durable feed ids → driver kinds commentary may cite. Board prose may use an
M2 driver only when that feed is attached (loaded + present on the evidence
pack). Otherwise emit a review-queue item with the missing feed id — never invent.

Campfire-floor (M1) ledger drivers do not require an extra web: GL / flux events
already on the pack are enough.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable

from app.services.commentary.standard_checks import (
    KIND_COMPENSATION,
    KIND_HOSTING,
    KIND_IMPLEMENTATION,
    KIND_MARKETING,
    KIND_SOFTWARE,
    KIND_SUBSCRIPTION,
    AccountKind,
    classify_account_kind,
    review_queue_item,
)

# --- Feed ids (stable; use these in queue messages and OPEN_ITEMS) ---

FEED_GL_FLUX = "gl_flux_events"
FEED_GL_DETAIL = "gl_actuals"
FEED_VENDOR_USAGE = "vendor_usage"
FEED_HC_ROSTER = "headcount_roster"
FEED_LABOR_BRIDGE = "labor_cost_bridge"
FEED_ARR_HISTORY = "customer_arr_history"
FEED_ARR_WATERFALL = "arr_waterfall"
FEED_COMMISSION_SCHEDULE = "commission_schedule"
FEED_MARKETING_FUNNEL = "marketing_funnel"
FEED_CONTRACT_TERMS = "contract_terms"
FEED_OPS_VOLUMES = "operational_volumes"
FEED_PRODUCT_USAGE = "product_usage"
FEED_INTEGRITY_CONTINUITY = "integrity_continuity"

# --- Driver kinds (what a Why claim is allowed to assert) ---

DRIVER_LEDGER = "ledger"  # M1 floor: counterparties, tags, txn moves from GL/flux
DRIVER_VOLUME_RATE = "volume_x_rate"
DRIVER_HEADCOUNT = "headcount_delta"
DRIVER_LABOR_BARS = "labor_bridge_bars"
DRIVER_ARR_MOVEMENT = "arr_movement"
DRIVER_USAGE = "usage_meters"
DRIVER_FUNNEL = "funnel_volumes"
DRIVER_CONTRACT = "contract_terms"
DRIVER_COMMISSION = "commission_schedule"
DRIVER_CONTINUITY = "integrity_continuity"
DRIVER_PRODUCT_USAGE = "product_usage"


@dataclass(frozen=True)
class EvidenceWeb:
    feed_id: str
    label: str
    driver_kinds: tuple[str, ...]
    """Driver kinds this feed is allowed to support when attached."""


# Registry: one web per feed.
EVIDENCE_WEBS: tuple[EvidenceWeb, ...] = (
    EvidenceWeb(FEED_GL_FLUX, "GL flux / txn events", (DRIVER_LEDGER,)),
    EvidenceWeb(FEED_GL_DETAIL, "GL detail (gl_actuals)", (DRIVER_LEDGER,)),
    EvidenceWeb(FEED_VENDOR_USAGE, "Vendor usage meters", (DRIVER_USAGE, DRIVER_VOLUME_RATE)),
    EvidenceWeb(
        FEED_HC_ROSTER,
        "Headcount roster / plan",
        (DRIVER_HEADCOUNT, DRIVER_LABOR_BARS),
    ),
    EvidenceWeb(FEED_LABOR_BRIDGE, "Labor cost bridge", (DRIVER_LABOR_BARS, DRIVER_HEADCOUNT)),
    EvidenceWeb(
        FEED_ARR_HISTORY,
        "Customer ARR history",
        (DRIVER_ARR_MOVEMENT,),
    ),
    EvidenceWeb(FEED_ARR_WATERFALL, "ARR waterfall", (DRIVER_ARR_MOVEMENT,)),
    EvidenceWeb(
        FEED_COMMISSION_SCHEDULE,
        "Commission schedule / roll-forward",
        (DRIVER_COMMISSION,),
    ),
    EvidenceWeb(FEED_MARKETING_FUNNEL, "Marketing funnel volumes", (DRIVER_FUNNEL,)),
    EvidenceWeb(FEED_CONTRACT_TERMS, "Contract terms / rate cards", (DRIVER_CONTRACT,)),
    EvidenceWeb(
        FEED_OPS_VOLUMES,
        "Operational volumes (seats, tokens, tickets, …)",
        (DRIVER_VOLUME_RATE, DRIVER_USAGE),
    ),
    EvidenceWeb(
        FEED_PRODUCT_USAGE,
        "Customer product usage (grouped meters)",
        (DRIVER_PRODUCT_USAGE,),
    ),
    EvidenceWeb(
        FEED_INTEGRITY_CONTINUITY,
        "Integrity / continuity (hist vs close)",
        (DRIVER_CONTINUITY, DRIVER_LEDGER),
    ),
)

_WEBS_BY_FEED = {w.feed_id: w for w in EVIDENCE_WEBS}

# Account kind → M2 driver kinds that need a web beyond the ledger floor.
# Ledger-only Why stays on M1 without these.
_M2_DRIVERS_BY_KIND: dict[AccountKind, tuple[str, ...]] = {
    KIND_COMPENSATION: (DRIVER_LABOR_BARS, DRIVER_HEADCOUNT),
    KIND_HOSTING: (DRIVER_USAGE, DRIVER_VOLUME_RATE),
    KIND_SOFTWARE: (DRIVER_VOLUME_RATE, DRIVER_CONTRACT),
    KIND_SUBSCRIPTION: (DRIVER_ARR_MOVEMENT,),
    KIND_IMPLEMENTATION: (DRIVER_VOLUME_RATE,),
    KIND_MARKETING: (DRIVER_FUNNEL,),
}

# Evidence pack keys / truthy signals that mean a feed is attached.
_FEED_ATTACH_KEYS: dict[str, tuple[str, ...]] = {
    FEED_GL_FLUX: ("events", "flux_events", "standard_events", "vendor_counterparties"),
    FEED_GL_DETAIL: ("gl_rows", "gl_detail", "gl_actuals"),
    FEED_VENDOR_USAGE: ("vendor_usage", "usage_meters", "usage_facts"),
    FEED_HC_ROSTER: ("headcount_roster", "hc_roster", "roster"),
    FEED_LABOR_BRIDGE: ("labor_cost_bridge", "labor_bridge", "compensation_bridge"),
    FEED_ARR_HISTORY: ("customer_arr_history", "arr_history", "customer_events"),
    FEED_ARR_WATERFALL: ("arr_waterfall", "net_new_arr_bridge"),
    FEED_COMMISSION_SCHEDULE: ("commission_schedule", "deferred_commissions_rollforward"),
    FEED_MARKETING_FUNNEL: ("marketing_funnel", "funnel", "mql_rows"),
    FEED_CONTRACT_TERMS: ("contract_terms", "rate_cards"),
    FEED_OPS_VOLUMES: ("operational_volumes", "ops_volumes", "volume_facts"),
    FEED_INTEGRITY_CONTINUITY: ("integrity_continuity", "continuity", "hist_vs_close"),
}


def webs_for_driver(driver_kind: str) -> list[EvidenceWeb]:
    kind = (driver_kind or "").strip()
    return [w for w in EVIDENCE_WEBS if kind in w.driver_kinds]


def feeds_for_driver(driver_kind: str) -> list[str]:
    return [w.feed_id for w in webs_for_driver(driver_kind)]


def attached_feeds(evidence: dict[str, Any] | None) -> set[str]:
    """Return feed ids present on this evidence pack (or explicitly listed)."""
    ev = evidence or {}
    explicit = ev.get("attached_feeds") or ev.get("loaded_feeds") or []
    found: set[str] = {str(x).strip() for x in explicit if str(x).strip()}

    for feed_id, keys in _FEED_ATTACH_KEYS.items():
        if feed_id in found:
            continue
        for key in keys:
            val = ev.get(key)
            if val is None or val is False:
                continue
            if isinstance(val, (list, tuple, dict, set)) and len(val) == 0:
                continue
            found.add(feed_id)
            break

    # Ledger floor: non-empty ranked drivers / events imply GL flux is usable.
    if FEED_GL_FLUX not in found:
        if ev.get("events") or ev.get("ranked_drivers") or ev.get("drivers"):
            found.add(FEED_GL_FLUX)
    return found


def can_cite_driver(driver_kind: str, attached: Iterable[str]) -> bool:
    """True when at least one web that supports this driver is attached.

    Ledger driver is always allowed when GL flux or GL detail is attached;
    also allowed as the M1 default when the pack already has events/drivers.
    """
    kind = (driver_kind or "").strip()
    attached_set = set(attached)
    if kind == DRIVER_LEDGER:
        # M1 Campfire floor: ledger Why does not require an extra M2 web.
        return True
    feeds = feeds_for_driver(kind)
    if not feeds:
        return False
    return any(f in attached_set for f in feeds)


def missing_feed_for_driver(driver_kind: str, attached: Iterable[str]) -> str | None:
    """Primary missing feed id to name on the review queue (deterministic order)."""
    if can_cite_driver(driver_kind, attached):
        return None
    feeds = feeds_for_driver(driver_kind)
    attached_set = set(attached)
    for feed_id in feeds:
        if feed_id not in attached_set:
            return feed_id
    return feeds[0] if feeds else None


def cite_or_queue(
    *,
    driver_kind: str,
    line_change_id: str,
    attached: Iterable[str],
    message: str | None = None,
    amount: float | None = None,
) -> dict[str, Any] | None:
    """Return None if the driver may be cited; else a review-queue item with feed_id."""
    missing = missing_feed_for_driver(driver_kind, attached)
    if missing is None:
        return None
    web = _WEBS_BY_FEED.get(missing)
    label = web.label if web else missing
    item = review_queue_item(
        kind="missing_feed",
        line_change_id=line_change_id,
        message=message
        or (
            f"Need feed '{missing}' ({label}) before citing driver '{driver_kind}'. "
            "Do not invent the cause."
        ),
        amount=amount,
    )
    item["feed_id"] = missing
    item["driver_kind"] = driver_kind
    return item


def m2_drivers_for_account(kind: AccountKind | str) -> tuple[str, ...]:
    return _M2_DRIVERS_BY_KIND.get(str(kind), ())


def queue_missing_m2_webs_for_line(
    *,
    label: str,
    line_change_id: str,
    attached: Iterable[str],
    driver_label: str = "",
    amount: float | None = None,
) -> list[dict[str, Any]]:
    """For a flagged line, queue each required M2 driver whose feed is missing.

    Does not block M1 ledger Why. Used so material lines surface precise feed gaps.
    """
    kind = classify_account_kind(label, driver_label=driver_label)
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for driver_kind in m2_drivers_for_account(kind):
        item = cite_or_queue(
            driver_kind=driver_kind,
            line_change_id=line_change_id,
            attached=attached,
            amount=amount,
        )
        if not item:
            continue
        feed_id = str(item.get("feed_id") or "")
        if feed_id in seen:
            continue
        seen.add(feed_id)
        out.append(item)
    return out


def enrich_evidence_webs(evidence: dict[str, Any]) -> dict[str, Any]:
    """Attach registry snapshot + missing-feed queue seeds onto the evidence pack."""
    attached = sorted(attached_feeds(evidence))
    evidence["attached_feeds"] = attached
    evidence["evidence_web_registry"] = [
        {
            "feed_id": w.feed_id,
            "label": w.label,
            "driver_kinds": list(w.driver_kinds),
            "attached": w.feed_id in attached,
        }
        for w in EVIDENCE_WEBS
    ]
    return evidence
