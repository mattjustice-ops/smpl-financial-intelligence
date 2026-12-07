"""Account-kind checks: run data checks before opening a review-queue item.

Checks are never copied from one kind of account to another. Missing data →
review queue, never a guessed cause in board prose.
"""

from __future__ import annotations

import re
from typing import Any

AccountKind = str

KIND_COMPENSATION = "compensation"
KIND_HOSTING = "hosting"
KIND_SUBSCRIPTION = "subscription"
KIND_IMPLEMENTATION = "implementation"
KIND_LEGAL = "legal"
KIND_SOFTWARE = "software"
KIND_MARKETING = "marketing"
KIND_BAD_DEBT = "bad_debt"
KIND_RENT = "rent"
KIND_GENERIC = "generic"

_HOSTING_OPTIONS = re.compile(
    r"usage growth|price change|one-time charge|unit price|cloud bill",
    re.IGNORECASE,
)


def classify_account_kind(label: str, *, driver_label: str = "") -> AccountKind:
    text = f"{label} {driver_label}".casefold()
    if any(tok in text for tok in ("compensat", "payroll", "salar", "wage", "bonus", "commission")):
        return KIND_COMPENSATION
    if any(tok in text for tok in ("hosting", "cloud", "aws", "compute")):
        return KIND_HOSTING
    if "subscription" in text and "software" not in text:
        return KIND_SUBSCRIPTION
    if "implementation" in text or "onboarding" in text:
        return KIND_IMPLEMENTATION
    if any(tok in text for tok in ("legal", "attorney", "counsel")):
        return KIND_LEGAL
    if "bad debt" in text or "allowance" in text:
        return KIND_BAD_DEBT
    if "rent" in text or "facilit" in text or "lease" in text:
        return KIND_RENT
    if "software" in text or "saas" in text:
        return KIND_SOFTWARE
    if any(tok in text for tok in ("marketing", "campaign", "advertis", "paid search")):
        return KIND_MARKETING
    return KIND_GENERIC


def checks_for_kind(kind: AccountKind) -> list[str]:
    """Ordered check names the engine should attempt for this account kind."""
    return {
        KIND_COMPENSATION: ["hires_departures", "pay_changes", "pay_dates", "accruals"],
        KIND_HOSTING: ["usage_x_price", "credits", "committed_spend"],
        KIND_SUBSCRIPTION: ["arr_to_revenue", "partial_month", "usage_overage", "credits_refunds"],
        KIND_IMPLEMENTATION: ["volume_x_rate"],
        KIND_LEGAL: ["invoices_by_matter", "accrual_reversal"],
        KIND_SOFTWARE: ["seats_x_price", "renewals", "prepaids"],
        KIND_MARKETING: ["spend_by_campaign_tag"],
        KIND_BAD_DEBT: ["aging", "reserves", "writeoffs"],
        KIND_RENT: ["lease_schedule", "straight_line"],
        KIND_GENERIC: ["gl_children"],
    }.get(kind, ["gl_children"])


def hosting_options_misapplied(text: str, *, kind: AccountKind) -> bool:
    """True when hosting-style options appear on a non-hosting line (case 26)."""
    if kind == KIND_HOSTING:
        return False
    return bool(_HOSTING_OPTIONS.search(text or ""))


def strip_record_id_suffix(name: str) -> str:
    """Drop trailing numeric CRM/record IDs: 'Evergreen Solutions 603' → 'Evergreen Solutions'."""
    text = (name or "").strip()
    cleaned = re.sub(r"\s+\d{2,}$", "", text)
    return cleaned.strip() or text


def churn_change_verb(bucket: str, amount: float) -> str:
    """Churn/contraction never described as adding (case 30)."""
    b = (bucket or "").casefold()
    if b in {"churn", "contraction"}:
        return "of"
    if amount >= 0:
        return "adding"
    return "reducing"


def prose_has_forbidden_markers(text: str) -> bool:
    """Case 25: no questions or placeholder vendors; finding brackets (m1-g5) are allowed."""
    if not text:
        return False
    if "?" in text:
        return True
    if re.search(r"\bVendor\s+(Engineering|Product|Sales|Marketing|Support|Finance|G&A|R&D)\b", text, re.I):
        return True
    # Non-finding brackets (old AI prompts) remain forbidden.
    for match in re.finditer(r"\[([^\]]*)\]", text):
        inner = match.group(1)
        low = inner.casefold()
        if "?" in inner:
            return True
        if "$" in inner or re.search(r"\b(new|gone|up|down|credit|uncoded)\b", low):
            continue
        return True
    return False


def review_queue_item(
    *,
    kind: str,
    line_change_id: str,
    message: str,
    amount: float | None = None,
    feed_id: str | None = None,
) -> dict[str, Any]:
    item: dict[str, Any] = {
        "kind": kind,
        "line_change_id": line_change_id,
        "message": message,
        "amount": amount,
        "status": "open",
    }
    if feed_id:
        item["feed_id"] = feed_id
    return item
