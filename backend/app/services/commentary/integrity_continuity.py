"""m2-g5: close vs rewritten-history mismatches — disclose honestly, never invent ops.

When ARR (or other) history for the close period is compiled/rewritten rather than
customer-uploaded, commentary must say so (or queue) instead of narrating fake
operational causes for the discontinuity.
"""

from __future__ import annotations

from typing import Any

FEED_INTEGRITY_CONTINUITY = "integrity_continuity"

# history_status_by_period source values
SOURCE_CUSTOMER = "customer"
SOURCE_COMPILED = "compiled"
SOURCE_NONE = "none"


def _period(value: Any) -> str:
    text = str(value or "").strip()
    return text[:7] if len(text) >= 7 else text


def mismatch_from_arr_history_status(
    *,
    period: str,
    status: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Build a continuity mismatch when history is compiled or missing for the close period."""
    period = _period(period)
    if not period:
        return None
    if not status:
        return {
            "id": f"arr_history:{period}:absent",
            "kind": "rewritten_history",
            "period": period,
            "feed": "customer_arr_history",
            "source": SOURCE_NONE,
            "message": (
                f"ARR customer history for {period} is not loaded. "
                "Do not invent customer movements or treat compiled rewrite as uploaded truth."
            ),
        }
    source = str(status.get("source") or SOURCE_NONE).strip().casefold() or SOURCE_NONE
    rows = int(status.get("rows") or 0)
    if source == SOURCE_CUSTOMER and rows > 0:
        return None
    if source == SOURCE_COMPILED:
        return {
            "id": f"arr_history:{period}:compiled",
            "kind": "rewritten_history",
            "period": period,
            "feed": "customer_arr_history",
            "source": SOURCE_COMPILED,
            "rows": rows,
            "message": (
                f"ARR history for {period} is compiled/rewritten "
                f"({rows} rows), not customer-uploaded. "
                "Disclose continuity; do not invent an ops story for the rewrite."
            ),
        }
    return {
        "id": f"arr_history:{period}:{source}",
        "kind": "rewritten_history",
        "period": period,
        "feed": "customer_arr_history",
        "source": source,
        "rows": rows,
        "message": (
            f"ARR history for {period} has no customer upload (source={source}). "
            "Disclose continuity; do not invent customer Why."
        ),
    }


def mismatch_from_waterfall_foot_fail(waterfall: dict[str, Any] | None) -> dict[str, Any] | None:
    """When an ARR waterfall stamp failed to foot, treat as continuity integrity."""
    if not isinstance(waterfall, dict):
        return None
    if waterfall.get("ships") is False or str(waterfall.get("status") or "").casefold() == "fail":
        reason = str(waterfall.get("reason") or "ARR waterfall does not foot").strip()
        return {
            "id": "arr_waterfall:foot_fail",
            "kind": "waterfall_foot",
            "feed": "arr_waterfall",
            "message": (
                f"{reason} Disclose the continuity break; "
                "do not invent volume/mix to paper over the gap."
            ),
        }
    return None


def stamp_integrity_continuity(
    mismatches: list[dict[str, Any]],
    *,
    checked: bool,
) -> dict[str, Any] | None:
    """Attach when a continuity check ran. Mismatches are disclosed on the stamp."""
    if not checked:
        return None
    if not mismatches:
        return {
            "ships": True,
            "status": "pass",
            "mismatches": [],
            "disclosure": "",
        }
    disclosure = " ".join(str(m.get("message") or "").strip() for m in mismatches if m.get("message"))
    return {
        "ships": True,
        "status": "disclosed",
        "mismatches": mismatches,
        "disclosure": disclosure.strip(),
    }


def continuity_disclosure_bit(stamp: dict[str, Any] | None) -> str:
    """Short board-safe continuity clause (no invented ops)."""
    if not isinstance(stamp, dict) or not stamp.get("ships"):
        return ""
    if str(stamp.get("status") or "").casefold() != "disclosed":
        return ""
    mismatches = list(stamp.get("mismatches") or [])
    if not mismatches:
        return ""
    kinds = {str(m.get("kind") or "") for m in mismatches}
    if "rewritten_history" in kinds and "waterfall_foot" in kinds:
        return (
            "continuity note: close history includes rewritten ARR rows and the "
            "waterfall does not foot — disclosed, not invented"
        )
    if "rewritten_history" in kinds:
        sources = {str(m.get("source") or "") for m in mismatches if m.get("source")}
        if SOURCE_COMPILED in sources:
            return "continuity note: ARR history for this period is compiled/rewritten, not customer-uploaded"
        return "continuity note: ARR customer history is not loaded for this period"
    if "waterfall_foot" in kinds:
        return "continuity note: ARR waterfall does not foot to ending ARR"
    return "continuity note: close vs history mismatch disclosed"


def feed_gaps_for_continuity(
    stamp: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """Queue actionable continuity items when mismatches are disclosed."""
    if not isinstance(stamp, dict) or str(stamp.get("status") or "").casefold() != "disclosed":
        return []
    gaps: list[dict[str, Any]] = []
    for item in stamp.get("mismatches") or []:
        gaps.append(
            {
                "source": FEED_INTEGRITY_CONTINUITY,
                "amount": None,
                "reason": str(item.get("message") or "").strip()
                or (
                    f"Need feed '{FEED_INTEGRITY_CONTINUITY}' (Integrity / continuity) "
                    "before inventing an ops cause for a hist vs close break."
                ),
            }
        )
    return gaps


def load_arr_history_status(db: Any, org: Any, period: str) -> dict[str, Any] | None:
    """Read history_status_by_period for one close month; None when unloadable."""
    period = _period(period)
    if not period or db is None or org is None:
        return None
    try:
        from app.services.warehouse.compile_customer_grain import history_status_by_period

        by_period = history_status_by_period(db, org, [period])
    except Exception:
        return None
    return by_period.get(period)
