"""GL working level — author Why at account (or account×dept), roll up by sum.

Campfire authors at the GL leaf. Intermediate expense_type / compensation /
labor nodes are rollups only: their amounts must equal the sum of account
leaves beneath them.
"""

from __future__ import annotations

from typing import Any


def _as_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number:
        return None
    return number


def _amount(node: dict[str, Any] | None) -> float | None:
    if not node:
        return None
    return _as_float(node.get("amount"))


def is_account_leaf(node: dict[str, Any] | None) -> bool:
    if not node or not isinstance(node, dict):
        return False
    role = str(node.get("role") or "").strip().casefold()
    if role == "plug":
        return False
    if str(node.get("account_number") or "").strip():
        return True
    if role == "account":
        return True
    kids = [c for c in (node.get("children") or []) if isinstance(c, dict)]
    return not kids and _amount(node) is not None


def account_leaves(node: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Depth-first GL (or account×dept) leaves under node."""
    if not node or not isinstance(node, dict):
        return []
    if is_account_leaf(node):
        return [node]
    out: list[dict[str, Any]] = []
    for child in node.get("children") or []:
        if isinstance(child, dict):
            out.extend(account_leaves(child))
    return out


def _leaf_key(node: dict[str, Any]) -> str:
    acct = str(node.get("account_number") or "").strip()
    if acct:
        return "acct:" + acct
    nid = str(node.get("id") or "").strip()
    if nid:
        return "id:" + nid
    return "label:" + str(node.get("label") or "").strip().casefold()


def drivers_at_working_level(
    current: dict[str, Any] | None,
    base: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """MoM drivers at GL working level under a department / expense_type node."""
    cur_leaves = {_leaf_key(n): n for n in account_leaves(current)}
    base_leaves = {_leaf_key(n): n for n in account_leaves(base)}
    keys = list(dict.fromkeys([*cur_leaves.keys(), *base_leaves.keys()]))
    drivers: list[dict[str, Any]] = []
    for key in keys:
        cur = cur_leaves.get(key)
        bas = base_leaves.get(key)
        cur_amt = _amount(cur)
        base_amt = _amount(bas)
        if cur_amt is None and base_amt is None:
            continue
        if cur_amt is None:
            cur_amt = 0.0
        if base_amt is None:
            base_amt = 0.0
        variance = cur_amt - base_amt
        if abs(variance) < 1e-9:
            continue
        label_node = cur or bas or {}
        acct = str(label_node.get("account_number") or "").strip()
        raw_label = str(label_node.get("label") or key).strip()
        label = f"{acct} {raw_label}".strip() if acct and acct not in raw_label else raw_label
        drivers.append(
            {
                "label": label,
                "variance": variance,
                "measure": "variance_dollars",
                "id": str(label_node.get("id") or key),
                "account_number": acct,
            }
        )
    drivers.sort(key=lambda item: (-abs(float(item["variance"])), str(item["id"])))
    return drivers


def rollup_foots(node: dict[str, Any] | None, *, tol: float = 0.01) -> tuple[bool, float | None]:
    """True when node.amount equals the sum of account leaves (when leaves exist)."""
    if not node:
        return True, None
    leaves = account_leaves(node)
    if not leaves:
        return True, None
    # If node itself is a leaf, it foots by definition.
    if is_account_leaf(node) and len(leaves) == 1 and leaves[0] is node:
        return True, 0.0
    parent_amt = _amount(node)
    if parent_amt is None:
        return True, None
    leaf_sum = sum(_amount(leaf) or 0.0 for leaf in leaves)
    gap = parent_amt - leaf_sum
    return abs(gap) <= tol, gap
