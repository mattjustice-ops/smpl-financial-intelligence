"""m2-g3: subscription / ARR Why from customer history + waterfall that foots (or queue).

ARR movements are context beside subscription GAAP — they must not invent customers or
pretend ARR dollars foot recognized revenue. Stamp feeds when loaded; queue precise
feed ids when a material subscription line has neither customers nor a shipping waterfall.
"""

from __future__ import annotations

from typing import Any

from app.services.commentary.evidence_webs import FEED_ARR_HISTORY, FEED_ARR_WATERFALL

ARR_BUCKETS = frozenset(
    {"new business", "expansion", "churn", "contraction", "reactivation", "expected"}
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


def is_subscription_label(label: str) -> bool:
    text = (label or "").casefold()
    if "implementation" in text or "onboarding" in text or "professional" in text:
        return False
    if "recurring" in text and "service" in text:
        return False
    return "subscription" in text


def material_subscription_targets(
    lines: list[Any],
    *,
    materiality: float,
) -> list[dict[str, Any]]:
    floor = abs(float(materiality)) if materiality else 0.0
    out: list[dict[str, Any]] = []
    for line in lines or []:
        label = _label_of(line)
        variance = _variance_of(line)
        if not is_subscription_label(label):
            continue
        if variance is None or abs(variance) < floor:
            continue
        out.append({"label": label, "variance": variance})
    return out


def _event_fields(event: Any) -> dict[str, Any]:
    if isinstance(event, dict):
        return event
    return {
        "customer": getattr(event, "customer", "") or "",
        "amount": getattr(event, "amount", None),
        "bucket": getattr(event, "bucket", "") or "",
        "account_label": getattr(event, "account_label", "") or "",
        "others": getattr(event, "others", 0) or 0,
        "others_amount": getattr(event, "others_amount", 0) or 0,
    }


def arr_customer_events(events: list[Any]) -> list[dict[str, Any]]:
    """Customer movements that may appear on the subscription line only."""
    out: list[dict[str, Any]] = []
    for event in events or []:
        raw = _event_fields(event)
        bucket = str(raw.get("bucket") or "").strip()
        customer = str(raw.get("customer") or "").strip()
        amount = _num(raw.get("amount"))
        if not bucket or bucket.casefold() not in ARR_BUCKETS:
            continue
        if not customer or amount is None:
            continue
        out.append(
            {
                "customer": customer,
                "amount": amount,
                "bucket": bucket,
                "others": int(raw.get("others") or 0),
                "others_amount": _num(raw.get("others_amount")) or 0.0,
            }
        )
    out.sort(key=lambda row: (-abs(float(row["amount"])), str(row["customer"]).casefold()))
    return out


def stamp_customer_arr_history(events: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not events:
        return None
    return {
        "ships": True,
        "status": "pass",
        "customers": [
            {
                "customer": e["customer"],
                "amount": e["amount"],
                "bucket": e["bucket"],
            }
            for e in events[:8]
        ],
    }


def subscription_has_arr_facts(lines: list[Any]) -> bool:
    for line in lines or []:
        if not is_subscription_label(_label_of(line)):
            continue
        facts = list(getattr(line, "facts", None) or (line.get("facts") if isinstance(line, dict) else []) or [])
        for fact in facts:
            label = str(getattr(fact, "label", None) or (fact.get("label") if isinstance(fact, dict) else "") or "").casefold()
            if "arr" in label:
                return True
    return False


def stamp_arr_waterfall(
    *,
    bridge_result: dict[str, Any] | None = None,
    has_arr_facts: bool = False,
) -> dict[str, Any] | None:
    """Ship when the net-new bridge foots, or when MoM ARR bucket facts are already on the line."""
    if isinstance(bridge_result, dict) and bridge_result.get("status") == "pass":
        return {
            "ships": True,
            "status": "pass",
            "source": "net_new_arr_bridge",
            "display": bridge_result.get("display") or {},
            "facts": bridge_result.get("facts") or {},
        }
    if isinstance(bridge_result, dict) and bridge_result.get("status") == "fail":
        return {
            "ships": False,
            "status": "fail",
            "source": "net_new_arr_bridge",
            "reason": str(bridge_result.get("reason") or "ARR waterfall does not foot"),
        }
    if has_arr_facts:
        return {
            "ships": True,
            "status": "pass",
            "source": "subscription_arr_facts",
        }
    return None


def scope_arr_events_to_subscription(
    events: list[Any],
    *,
    subscription_label: str,
) -> list[Any]:
    """Force ARR-bucket events onto the subscription account_label; leave other events alone."""
    if not subscription_label:
        return list(events or [])
    out: list[Any] = []
    for event in events or []:
        raw = _event_fields(event)
        bucket = str(raw.get("bucket") or "").strip().casefold()
        if bucket not in ARR_BUCKETS:
            out.append(event)
            continue
        if isinstance(event, dict):
            updated = dict(event)
            updated["account_label"] = subscription_label
            out.append(updated)
            continue
        # Pydantic model — copy with account_label.
        try:
            out.append(event.model_copy(update={"account_label": subscription_label}))
        except Exception:
            out.append(event)
    return out


def feed_gaps_for_missing_arr_why(
    targets: list[dict[str, Any]],
    *,
    history_stamp: dict[str, Any] | None,
    waterfall_stamp: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    history_ok = bool(history_stamp and history_stamp.get("ships"))
    waterfall_ok = bool(waterfall_stamp and waterfall_stamp.get("ships"))
    if history_ok or waterfall_ok:
        # Waterfall failed to foot but history shipped — still surface the foot gap.
        gaps: list[dict[str, Any]] = []
        if waterfall_stamp and waterfall_stamp.get("ships") is False:
            gaps.append(
                {
                    "source": FEED_ARR_WATERFALL,
                    "amount": abs(float(targets[0]["variance"])) if targets else None,
                    "reason": (
                        f"Need feed '{FEED_ARR_WATERFALL}' (ARR waterfall) before citing "
                        f"driver 'arr_movement' as a footed bridge. "
                        f"{waterfall_stamp.get('reason') or 'Waterfall does not foot.'} "
                        "Do not invent ARR."
                    ),
                }
            )
        return gaps
    if not targets:
        return []
    # Neither customers nor waterfall — queue both primary feeds once.
    amount = abs(float(targets[0]["variance"]))
    label = str(targets[0].get("label") or "Subscription")
    return [
        {
            "source": FEED_ARR_HISTORY,
            "amount": amount,
            "reason": (
                f"Need feed '{FEED_ARR_HISTORY}' (Customer ARR history) before citing "
                f"customers on '{label}'. Do not invent ARR."
            ),
        },
        {
            "source": FEED_ARR_WATERFALL,
            "amount": amount,
            "reason": (
                f"Need feed '{FEED_ARR_WATERFALL}' (ARR waterfall) before citing "
                f"driver 'arr_movement' on '{label}'. Do not invent ARR."
            ),
        },
    ]
