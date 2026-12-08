"""m2-g8: the review queue the reporting UI can act on.

Missing feeds and tie breaks stay off the board paragraph.
The analyst updates the comment. The screen does not ask an owner.
"""

from __future__ import annotations

from typing import Any

# Source kinds already stamped on the package, grouped for the reporting screen.
_KIND = {
    "missing_feed": "missing_feed",
    "tie_gap": "tie_break",
    "absolute_tie": "tie_break",
}


def reporting_queue(evidence: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Actionable items only. Other reviewer flags stay on the package."""
    if not isinstance(evidence, dict):
        return []
    labels = _line_labels(evidence)
    seen: set[tuple[str, str, str, str]] = set()
    items: list[dict[str, Any]] = []
    for raw in list(evidence.get("review_queue") or []):
        if not isinstance(raw, dict):
            continue
        kind = _KIND.get(str(raw.get("kind") or ""))
        if not kind:
            continue
        message = str(raw.get("message") or raw.get("question") or "").strip()
        if not message:
            continue
        line_id = str(raw.get("line_change_id") or "")
        feed_id = str(raw.get("feed_id") or "")
        key = (kind, line_id, feed_id, message)
        if key in seen:
            continue
        seen.add(key)
        items.append(
            {
                "kind": kind,
                "line_change_id": line_id,
                "line_label": labels.get(line_id, ""),
                "feed_id": feed_id,
                "message": message,
                "amount": raw.get("amount"),
            }
        )
    return items


def queue_text_in_prose(paragraph: str, items: list[dict[str, Any]] | None) -> bool:
    """True when a queue message was copied into the board paragraph."""
    text = (paragraph or "").casefold()
    if not text:
        return False
    for item in items or []:
        message = str((item or {}).get("message") or (item or {}).get("question") or "").strip()
        if len(message) >= 12 and message.casefold() in text:
            return True
    return False


def _line_labels(evidence: dict[str, Any]) -> dict[str, str]:
    labels: dict[str, str] = {}
    package = evidence.get("standard_package") or {}
    for line in package.get("line_changes") or []:
        if not isinstance(line, dict):
            continue
        line_id = str(line.get("id") or "")
        label = str(line.get("account") or "").strip()
        if line_id and label:
            labels[line_id] = label
    for line in evidence.get("lines") or []:
        if not isinstance(line, dict):
            continue
        line_id = str(line.get("line_change_id") or "")
        label = str(line.get("label") or "").strip()
        if line_id and label:
            labels[line_id] = label
    return labels
