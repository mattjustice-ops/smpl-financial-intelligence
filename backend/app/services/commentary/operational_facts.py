"""m2-g4: operational facts (counts / rates / usage / HC) only when loaded and supporting $.

Stamps ``operational_volumes`` when volume×rate (or headcount/hires) facts are already on
the line. Material lines that need those webs but lack facts queue ``operational_volumes``
(and ``headcount_roster`` for compensation) — never invent units, rates, or hires.

Customer usage for usage-based revenue must arrive as **grouped** period×customer×meter
rollups (OPEN_ITEMS F8), not raw event grain.
"""

from __future__ import annotations

from typing import Any

from app.services.commentary.evidence_webs import FEED_HC_ROSTER, FEED_OPS_VOLUMES
from app.services.commentary.standard_checks import (
    KIND_COMPENSATION,
    KIND_HOSTING,
    KIND_IMPLEMENTATION,
    KIND_SOFTWARE,
    KIND_SUBSCRIPTION,
    classify_account_kind,
)

# Account kinds that may cite volume×rate / usage / HC when feeds ship.
_OPS_KINDS = frozenset(
    {
        KIND_IMPLEMENTATION,
        KIND_HOSTING,
        KIND_SOFTWARE,
        KIND_SUBSCRIPTION,
        KIND_COMPENSATION,
    }
)
# Queue missing ops/HC only for these (subscription ARR is m2-g3; stamp usage if present).
_OPS_QUEUE_KINDS = frozenset(
    {
        KIND_IMPLEMENTATION,
        KIND_HOSTING,
        KIND_SOFTWARE,
        KIND_COMPENSATION,
    }
)

_COUNT_LABELS = frozenset(
    {
        "implementations",
        "customers",
        "users",
        "heads",
        "headcount",
        "hires",
        "departures",
        "seats",
        "units",
        "messages",
        "tokens",
        "tickets",
        "hours",
        "mau",
    }
)


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _label_of(item: Any) -> str:
    if isinstance(item, dict):
        return str(item.get("label") or "").strip()
    return str(getattr(item, "label", "") or "").strip()


def _variance_of(item: Any) -> float | None:
    if isinstance(item, dict):
        return _num(item.get("variance"))
    return _num(getattr(item, "variance", None))


def _facts_of(item: Any) -> list[Any]:
    return list(getattr(item, "facts", None) or (item.get("facts") if isinstance(item, dict) else []) or [])


def fact_label(fact: Any) -> str:
    return str(getattr(fact, "label", None) or (fact.get("label") if isinstance(fact, dict) else "") or "").strip()


def is_count_fact(label: str) -> bool:
    text = (label or "").casefold()
    if not text:
        return False
    if text in _COUNT_LABELS:
        return True
    if "implementation" in text and "fee" not in text and "average" not in text:
        return True
    if text.endswith(" count") or text.endswith(" units"):
        return True
    return False


def is_rate_fact(label: str) -> bool:
    text = (label or "").casefold()
    return any(tok in text for tok in ("average", "fee", "rate", "price", "unit cost", "salary"))


def has_volume_rate_pair(facts: list[Any]) -> bool:
    labels = [fact_label(f).casefold() for f in facts]
    has_count = any(is_count_fact(lab) for lab in labels)
    has_rate = any(is_rate_fact(lab) for lab in labels)
    return has_count and has_rate


def has_headcount_facts(facts: list[Any]) -> bool:
    labels = {fact_label(f).casefold() for f in facts}
    return bool(labels & {"headcount", "hires", "departures", "heads", "employees"})


def line_needs_ops_web(label: str, *, driver_label: str = "") -> bool:
    return classify_account_kind(label, driver_label=driver_label) in _OPS_KINDS


def material_ops_targets(
    lines: list[Any],
    *,
    materiality: float,
) -> list[dict[str, Any]]:
    """Material lines (and nested drivers) that may cite ops/HC webs."""
    floor = abs(float(materiality)) if materiality else 0.0
    out: list[dict[str, Any]] = []
    for line in lines or []:
        line_label = _label_of(line)
        line_var = _variance_of(line)
        facts = _facts_of(line)
        kind = classify_account_kind(line_label)
        if (
            line_needs_ops_web(line_label)
            and line_var is not None
            and abs(line_var) >= floor
        ):
            out.append(
                {
                    "label": line_label,
                    "variance": line_var,
                    "kind": kind,
                    "facts": facts,
                    "has_volume_rate": has_volume_rate_pair(facts),
                    "has_headcount": has_headcount_facts(facts),
                }
            )
        drivers = list(
            getattr(line, "drivers", None)
            or (line.get("drivers") if isinstance(line, dict) else [])
            or []
        )
        for driver in drivers:
            d_label = _label_of(driver)
            d_var = _variance_of(driver)
            if not d_label or d_var is None or abs(d_var) < floor:
                continue
            if not line_needs_ops_web(d_label, driver_label=line_label):
                continue
            d_facts = _facts_of(driver)
            # Drivers rarely carry facts; fall back to parent line facts for HC on dept lines.
            merged_facts = d_facts or facts
            out.append(
                {
                    "label": d_label,
                    "variance": d_var,
                    "kind": classify_account_kind(d_label, driver_label=line_label),
                    "facts": merged_facts,
                    "has_volume_rate": has_volume_rate_pair(merged_facts),
                    "has_headcount": has_headcount_facts(merged_facts),
                    "parent_label": line_label,
                }
            )
    return out


def collect_ops_fact_rows(targets: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Flatten supporting count/rate/HC facts for the evidence stamp."""
    rows: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for target in targets:
        for fact in target.get("facts") or []:
            label = fact_label(fact)
            if not label:
                continue
            if not (is_count_fact(label) or is_rate_fact(label) or label.casefold() in {"hires", "departures", "headcount"}):
                continue
            key = (str(target.get("label") or "").casefold(), label.casefold())
            if key in seen:
                continue
            seen.add(key)
            if isinstance(fact, dict):
                current = _num(fact.get("current"))
                base = _num(fact.get("base"))
            else:
                current = _num(getattr(fact, "current", None))
                base = _num(getattr(fact, "base", None))
            rows.append(
                {
                    "line": target.get("label"),
                    "label": label,
                    "current": current,
                    "base": base,
                }
            )
    return rows


def stamp_operational_volumes(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not rows:
        return None
    return {
        "ships": True,
        "status": "pass",
        "facts": rows[:24],
        "note": (
            "Operational counts/rates from loaded line facts only. "
            "Customer usage must be grouped period×customer×meter aggregates (F8)."
        ),
    }


def stamp_headcount_roster(targets: list[dict[str, Any]]) -> dict[str, Any] | None:
    hc_rows = [
        t
        for t in targets
        if t.get("has_headcount") and t.get("kind") == KIND_COMPENSATION
    ]
    if not hc_rows and not any(t.get("has_headcount") for t in targets):
        return None
    # Any line with HC facts is enough to mark the roster feed attached.
    if not any(t.get("has_headcount") for t in targets):
        return None
    return {
        "ships": True,
        "status": "pass",
        "lines": [str(t.get("label") or "") for t in targets if t.get("has_headcount")][:12],
    }


def feed_gaps_for_missing_ops(
    targets: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Queue when a material ops-capable line has neither volume×rate nor HC facts."""
    gaps: list[dict[str, Any]] = []
    seen: set[str] = set()
    for target in targets:
        kind = str(target.get("kind") or "")
        if kind not in _OPS_QUEUE_KINDS:
            continue
        if target.get("has_volume_rate") or target.get("has_headcount"):
            continue
        label = str(target.get("label") or "").strip() or "line"
        key = label.casefold()
        if key in seen:
            continue
        seen.add(key)
        amount = abs(float(target.get("variance") or 0)) or None
        if kind == KIND_COMPENSATION:
            feed_id = FEED_HC_ROSTER
            feed_label = "Headcount roster / plan"
            driver = "headcount_delta"
        else:
            feed_id = FEED_OPS_VOLUMES
            feed_label = "Operational volumes (seats, tokens, tickets, …)"
            driver = "volume_x_rate"
        gaps.append(
            {
                "source": feed_id,
                "amount": amount,
                "reason": (
                    f"Need feed '{feed_id}' ({feed_label}) before citing "
                    f"driver '{driver}' on '{label}'. Do not invent the cause."
                ),
            }
        )
    return gaps


def headcount_clause(facts: list[dict[str, Any]]) -> str:
    """Short HC bit for board prose when headcount/hires facts are loaded."""
    headcount = None
    hires = None
    for fact in facts or []:
        label = str(fact.get("label") or "").casefold()
        if label == "headcount" and headcount is None:
            headcount = fact
        if label == "hires" and hires is None:
            hires = fact
    bits: list[str] = []
    if headcount is not None:
        cur = _num(headcount.get("current"))
        base = _num(headcount.get("base"))
        if cur is not None and base is not None and abs(cur - base) >= 0.5:
            bits.append(f"headcount {int(round(base))} to {int(round(cur))}")
        elif cur is not None:
            bits.append(f"headcount {int(round(cur))}")
    if hires is not None:
        n = _num(hires.get("current"))
        if n is not None and abs(n) >= 1:
            count = int(round(abs(n)))
            bits.append(f"{count} hire" + ("" if count == 1 else "s"))
    if not bits:
        return ""
    if len(bits) == 1:
        return bits[0]
    return bits[0] + ", " + bits[1]
