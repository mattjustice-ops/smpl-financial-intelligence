"""Shared Why ranking — one implementation for rollup, workbook, MD&A, and board.

Only same-measure variance_dollars parts reduce the remainder. Context grains
(ARR, headcount, campaigns) are ranked for naming but never subtracted from
the P&L variance.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence

MEASURE_VARIANCE_DOLLARS = "variance_dollars"
MEASURE_ARR = "arr_movement"
MEASURE_HEADCOUNT = "headcount"
MEASURE_CAMPAIGN = "campaign_spend"
MEASURE_ALLOCATION = "allocation"
MEASURE_RECLASS = "reclassification"
MEASURE_PRIOR_UNUSUAL = "prior_unusual"
MEASURE_LABOR_BRIDGE = "labor_bridge_bar"
MEASURE_FEED_GAP = "feed_gap"

CONTEXT_MEASURES = frozenset(
    {
        MEASURE_ARR,
        MEASURE_HEADCOUNT,
        MEASURE_CAMPAIGN,
        MEASURE_PRIOR_UNUSUAL,
    }
)

REMAINDER_MEASURES = frozenset(
    {
        MEASURE_VARIANCE_DOLLARS,
        MEASURE_LABOR_BRIDGE,
        MEASURE_ALLOCATION,
        MEASURE_RECLASS,
    }
)

BASE_FLOOR = 10_000.0
COVERAGE_FLOOR_SHARE = 0.10
LOW_COVERAGE_SHARE = 0.50
SAME_DIRECTION_CAP = 3
OFFSET_CAP = 1


def trips_materiality(
    amount: float | None,
    *,
    base: float | None = None,
    floor: float | None = None,
    pct: float | None = None,
) -> bool:
    """Campfire shared flag: |amount| ≥ $10k **or** |amount| ≥ 10% of |base|.

    Used for line comment XOR silence (base = prior/comparison) and for naming
    drivers inside a line (base = the line change). Sub-threshold parts sum into
    other-accounts — never a plug.
    """
    value = _as_float(amount)
    if value is None:
        return False
    dollar_floor = float(BASE_FLOOR if floor is None else floor)
    share = float(COVERAGE_FLOOR_SHARE if pct is None else pct)
    if abs(value) >= dollar_floor:
        return True
    base_value = _as_float(base)
    if base_value is not None and abs(base_value) >= 1.0 and abs(value) >= abs(base_value) * max(0.0, share):
        return True
    return False


def materiality_months_for_kind(comparison_kind: str, *, ytd_months: int | None = None) -> int:
    """Months in the comparison window used to scale the dollar floor."""
    kind = (comparison_kind or "").strip().lower()
    if kind in {"mom", "forecast", "budget"}:
        return 1
    if kind in {"qoq", "qtd"}:
        return 3
    if kind in {"yoy"}:
        return 1
    if kind in {"ytd"}:
        months = int(ytd_months or 0)
        return max(1, months) if months else 1
    return 1


def scaled_materiality(
    base_floor: float | None = None,
    *,
    materiality_months: int = 1,
) -> float:
    floor = float(base_floor if base_floor is not None else BASE_FLOOR)
    months = max(1, int(materiality_months or 1))
    return floor * months


def _as_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number:  # NaN
        return None
    return number


def _part_id(part: dict[str, Any], index: int) -> str:
    for key in ("id", "account_number", "label"):
        raw = str(part.get(key) or "").strip()
        if raw:
            return raw
    return f"idx:{index}"


def _measure_of(part: dict[str, Any]) -> str:
    measure = str(part.get("measure") or "").strip()
    if measure:
        return measure
    # Untagged account/child drivers are variance dollars by convention.
    return MEASURE_VARIANCE_DOLLARS


@dataclass(frozen=True)
class RankedWhy:
    """Deterministic ranking result for one parent/line variance."""

    chosen: list[dict[str, Any]] = field(default_factory=list)
    offset: list[dict[str, Any]] = field(default_factory=list)
    unnamed: list[dict[str, Any]] = field(default_factory=list)
    remainder: float | None = None
    coverage_share: float = 0.0
    low_coverage: bool = False
    materiality: float = BASE_FLOOR
    materiality_months: int = 1
    named_total: float = 0.0
    omit_remainder_in_prose: bool = False
    remainder_offsets: bool = False
    tie_gap: float | None = None

    @property
    def named(self) -> list[dict[str, Any]]:
        return list(self.chosen) + list(self.offset)


def rank_why(
    variance: float | None,
    parts: Sequence[dict[str, Any]] | None,
    *,
    materiality: float | None = None,
    materiality_months: int = 1,
    base_floor: float | None = None,
    same_cap: int = SAME_DIRECTION_CAP,
    offset_cap: int = OFFSET_CAP,
    coverage_floor_share: float = COVERAGE_FLOOR_SHARE,
    low_coverage_share: float = LOW_COVERAGE_SHARE,
    share_setting: float | None = None,
) -> RankedWhy:
    """Rank same-measure drivers; compute remainder that ties to the variance.

    Context-measure parts are excluded from remainder math. They may still be
    returned separately by callers that want grain naming.

    When share_setting is set (standard), a driver that covers at least that
    share of the line is named even if it is under the dollar floor.
    """
    months = max(1, int(materiality_months or 1))
    floor = float(materiality) if materiality is not None else scaled_materiality(base_floor, materiality_months=months)
    var = _as_float(variance)
    empty = RankedWhy(materiality=floor, materiality_months=months)
    if var is None:
        return empty

    eligible: list[dict[str, Any]] = []
    for index, raw in enumerate(parts or []):
        if not isinstance(raw, dict):
            continue
        label = str(raw.get("label") or "").strip()
        amount = _as_float(raw.get("variance") if raw.get("variance") is not None else raw.get("amount"))
        if not label or amount is None or abs(amount) < 1e-9:
            continue
        measure = _measure_of(raw)
        if measure not in REMAINDER_MEASURES:
            continue
        item = {
            "label": label,
            "variance": amount,
            "measure": measure,
            "id": _part_id(raw, index),
            "kind": str(raw.get("kind") or "driver"),
        }
        for key in ("account_number", "department", "contribution", "role", "linked", "entry_type"):
            if key in raw and raw[key] is not None:
                item[key] = raw[key]
        eligible.append(item)

    # Stable sort: |amount| desc, then id asc.
    eligible.sort(key=lambda item: (-abs(item["variance"]), str(item["id"])))

    def passes_name_floor(amount: float) -> bool:
        # Shared Campfire OR flag against the line change (or explicit share_setting).
        share = float(share_setting) if share_setting is not None else float(coverage_floor_share)
        return trips_materiality(amount, base=var, floor=floor, pct=share)

    same_dir = (var >= 0)
    same = [item for item in eligible if (item["variance"] >= 0) == same_dir and passes_name_floor(item["variance"])]
    opposite = [
        item for item in eligible if (item["variance"] >= 0) != same_dir and passes_name_floor(item["variance"])
    ]
    chosen = same[: max(0, int(same_cap))]
    offset = opposite[: max(0, int(offset_cap))]
    named = chosen + offset
    named_ids = {str(item["id"]) for item in named}
    unnamed = [item for item in eligible if str(item["id"]) not in named_ids]
    named_total = sum(item["variance"] for item in named)
    # Standard: other_accounts is the sum of unnamed accounts' changes (a real
    # sum), never variance − named (a plug that always ties). When nothing is
    # named yet, leave remainder unset — the sentence is What-only.
    if not named:
        rest = None
        tie_gap = None
    else:
        rest = sum(item["variance"] for item in unnamed)
        if abs(rest) < 1e-9:
            rest = 0.0
        claimed = named_total + rest
        gap = var - claimed
        # Sub-dollar dust (near-equal reclass nets, float noise) is not a real
        # other-accounts story and must not invent a tie_gap / What-only hold.
        if abs(gap) < 1.0 and abs(rest) < 1.0:
            rest = 0.0
            tie_gap = None
            unnamed = []
        else:
            tie_gap = gap if abs(gap) >= 1e-6 else None

    coverage = (abs(named_total) / abs(var)) if abs(var) >= 1 else (1.0 if named else 0.0)
    low_coverage = bool(named and coverage < low_coverage_share)
    # Never omit a nonzero remainder from prose — there is no dollar floor.
    omit_prose = False
    # Unnamed remainder moves against the line when opposite sign.
    remainder_offsets = bool(
        rest is not None and named and abs(rest) >= 1e-9 and (rest > 0) != (var > 0)
    )

    return RankedWhy(
        chosen=chosen,
        offset=offset,
        unnamed=unnamed,
        remainder=rest,
        coverage_share=coverage,
        low_coverage=low_coverage,
        materiality=floor,
        materiality_months=months,
        named_total=named_total,
        omit_remainder_in_prose=omit_prose,
        remainder_offsets=remainder_offsets,
        tie_gap=tie_gap,
    )


def context_parts(parts: Sequence[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Parts that may be named beside the move but never reduce remainder."""
    out: list[dict[str, Any]] = []
    for index, raw in enumerate(parts or []):
        if not isinstance(raw, dict):
            continue
        measure = _measure_of(raw)
        if measure not in CONTEXT_MEASURES:
            continue
        label = str(raw.get("label") or "").strip()
        amount = _as_float(raw.get("variance") if raw.get("variance") is not None else raw.get("amount"))
        if not label:
            continue
        item = {
            "label": label,
            "variance": amount,
            "measure": measure,
            "id": _part_id(raw, index),
            "kind": str(raw.get("kind") or "context"),
        }
        out.append(item)
    out.sort(key=lambda item: (-abs(item["variance"] or 0.0), str(item["id"])))
    return out


def coverage_metrics(lines: Iterable[dict[str, Any]]) -> dict[str, float]:
    """Close-level coverage: share of material lines with Why, avg variance explained."""
    material = 0
    with_why = 0
    shares: list[float] = []
    for line in lines:
        variance = _as_float(line.get("variance"))
        materiality = _as_float(line.get("materiality")) or BASE_FLOOR
        if variance is None or abs(variance) < materiality:
            continue
        material += 1
        ranked = line.get("ranked") or {}
        named = ranked.get("named") or line.get("ranked_drivers") or []
        if named or line.get("events") or line.get("context_grain"):
            with_why += 1
        share = _as_float(ranked.get("coverage_share"))
        if share is None and named and abs(variance) >= 1:
            share = abs(sum(_as_float(item.get("variance")) or 0.0 for item in named)) / abs(variance)
        if share is not None:
            shares.append(share)
    return {
        "material_lines": float(material),
        "lines_with_why": float(with_why),
        "why_coverage_rate": (with_why / material) if material else 0.0,
        "avg_variance_explained": (sum(shares) / len(shares)) if shares else 0.0,
    }


def other_accounts_clause(amount: float, *, offsets: bool = False, materiality: float = BASE_FLOOR) -> str | None:
    """Prose for the remainder; omit when under materiality."""
    if abs(amount) < max(1.0, materiality):
        return None
    # Money formatting is left to the caller; this returns the connective + dollars placeholder key.
    if offsets:
        return "partly_offset"
    return "with_other"


def detect_reclassification_pairs(
    parts: Sequence[dict[str, Any]],
    *,
    tolerance: float = 1.0,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Find offsetting equal-magnitude moves; emit one reclass node, drop the pair as drivers.

    Returns (reclass_nodes, remaining_parts).
    """
    remaining = [dict(part) for part in parts]
    reclasses: list[dict[str, Any]] = []
    used: set[int] = set()
    for i, left in enumerate(remaining):
        if i in used:
            continue
        left_amt = _as_float(left.get("variance") if left.get("variance") is not None else left.get("amount"))
        left_label = str(left.get("label") or "").strip()
        if left_amt is None or not left_label:
            continue
        for j in range(i + 1, len(remaining)):
            if j in used:
                continue
            right = remaining[j]
            right_amt = _as_float(right.get("variance") if right.get("variance") is not None else right.get("amount"))
            right_label = str(right.get("label") or "").strip()
            if right_amt is None or not right_label:
                continue
            net = left_amt + right_amt
            if abs(net) > tolerance:
                continue
            if abs(left_amt) < 1:
                continue
            # Opposite signs, near-equal magnitude → one reclassification.
            # Variance is the pair net (near zero), never one leg's gross: using
            # the gross invents a phantom remainder and breaks line footing.
            used.add(i)
            used.add(j)
            reclasses.append(
                {
                    "label": f"Reclassification between {left_label} and {right_label}",
                    "variance": net,
                    "gross": abs(left_amt),
                    "measure": MEASURE_RECLASS,
                    "kind": "reclassification",
                    "id": f"reclass:{_part_id(left, i)}:{_part_id(right, j)}",
                    "entry_type": "reclassification",
                    "legs": [left_label, right_label],
                }
            )
            break
    kept = [part for index, part in enumerate(remaining) if index not in used]
    return reclasses, kept


def tag_driver_measure(label: str = "", *, explicit: str | None = None) -> str:
    """Default measure for a driver label when the client omitted one."""
    if explicit:
        return explicit
    text = (label or "").casefold()
    if "allocation" in text or "allocat" in text:
        return MEASURE_ALLOCATION
    if "reclass" in text:
        return MEASURE_RECLASS
    return MEASURE_VARIANCE_DOLLARS
