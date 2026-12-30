"""Put a saved forecast waterfall on the movement lines.

Older drafts stored the Customer Success display: New Business was the bucket
total, and Reactivation was Customer Success reactivation only. Winback sat in
New Business, so October through December showed Reactivation as $0.

The version's own opportunities already carry the movement types. When a saved
row is still on the old display, the lines are rebuilt from those opportunities
and churn is the amount that keeps that version's ending ARR. A row that already
matches the movement lines is left alone.
"""

from __future__ import annotations

from typing import Any

from app.services.reporting.pipeline_deals import is_estimate_line

_MOVE_TYPES = ("New Business", "Expansion", "Reactivation", "Contraction")
_TOLERANCE = 1.0


def _num(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _period(value: Any) -> str:
    text = str(value or "")
    return text[:7] if len(text) >= 7 else ""


def _lever(levers: dict[str, Any] | None, key: str) -> float:
    if not isinstance(levers, dict) or levers.get(key) is None:
        return 1.0
    try:
        value = float(levers[key])
    except (TypeError, ValueError):
        return 1.0
    return value / 100.0 if value > 2 else value


def _opportunity_moves(rows: list[dict[str, Any]]) -> dict[str, dict[str, float]]:
    by_period: dict[str, dict[str, float]] = {}
    for row in rows:
        period = _period(row.get("forecast_period") or row.get("period"))
        kind = str(row.get("opportunity_type") or "")
        amount = _num(row.get("weighted_arr"))
        if not period or kind not in _MOVE_TYPES or amount is None or is_estimate_line(row):
            continue
        bucket = by_period.setdefault(period, {name: 0.0 for name in _MOVE_TYPES})
        bucket[kind] += amount
    return by_period


def _close(left: float | None, right: float | None) -> bool:
    return left is not None and right is not None and abs(left - right) < _TOLERANCE


def normalize_forecast_waterfall_tables(
    tables: dict[str, list[dict[str, Any]]],
    levers: dict[str, Any] | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Return tables whose waterfall rows use New Business, Expansion, Reactivation, and Contraction movement lines."""
    rows = tables.get("forecast_mrr_waterfall")
    if not rows:
        return tables
    moves = _opportunity_moves(tables.get("forecast_opportunities") or [])
    if not moves:
        return tables
    nb_lever = _lever(levers, "nb")
    exp_lever = _lever(levers, "exp")
    out_rows: list[dict[str, Any]] = []
    changed = False
    for raw in rows:
        row = dict(raw)
        period = _period(row.get("period"))
        month = moves.get(period)
        if not month:
            out_rows.append(row)
            continue
        saved_nb = _num(row.get("new_business_arr"))
        saved_exp = _num(row.get("expansion_arr"))
        saved_react = _num(row.get("reactivation_arr"))
        saved_cont = _num(row.get("contraction_arr"))
        beginning = _num(row.get("beginning_arr"))
        ending = _num(row.get("ending_arr"))
        move_nb = month["New Business"] * nb_lever
        move_exp = month["Expansion"] * exp_lever
        move_react = month["Reactivation"]
        move_cont = abs(month["Contraction"])
        if (
            _close(saved_nb, move_nb)
            and _close(saved_exp, move_exp)
            and _close(saved_react, move_react)
            and _close(saved_cont, move_cont)
        ):
            out_rows.append(row)
            continue
        old_display = (
            (saved_react is None or saved_react + _TOLERANCE < move_react)
            or (saved_exp is not None and saved_exp + _TOLERANCE < move_exp)
            or (saved_cont is not None and saved_cont + _TOLERANCE < move_cont)
        )
        if not old_display or beginning is None or ending is None:
            out_rows.append(row)
            continue
        churn = beginning + move_nb + move_exp + move_react - move_cont - ending
        if churn < -_TOLERANCE:
            out_rows.append(row)
            continue
        row["new_business_arr"] = round(move_nb, 2)
        row["expansion_arr"] = round(move_exp, 2)
        row["reactivation_arr"] = round(move_react, 2)
        row["contraction_arr"] = round(move_cont, 2)
        row["churn_arr"] = round(max(churn, 0.0), 2)
        row["net_new_arr"] = round(ending - beginning, 2)
        out_rows.append(row)
        changed = True
    if not changed:
        return tables
    out = dict(tables)
    out["forecast_mrr_waterfall"] = out_rows
    return out
