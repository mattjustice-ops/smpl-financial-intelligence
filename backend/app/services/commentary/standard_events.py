"""Event-layer signals: matching amounts, tags, accrual chains, multi-line vendors, BS↔P&L.

Detectors emit Event + Link drafts. Missing tags become owner questions, never silence-as-normal.
Level-5 causes are never invented here.
"""

from __future__ import annotations

from typing import Any

from app.services.commentary.standard_records import Event, Link, OwnerQuestion, ReviewerFlag


def detect_matching_amount_pairs(
    movements: list[dict[str, Any]],
    *,
    tolerance: float = 1.0,
    period: str = "",
) -> list[Event]:
    """Same absolute amount on two lines/accounts in one period → candidate event."""
    events: list[Event] = []
    used: set[int] = set()
    for i, left in enumerate(movements):
        if i in used:
            continue
        left_amt = _num(left.get("amount"))
        if left_amt is None or abs(left_amt) < 1:
            continue
        for j in range(i + 1, len(movements)):
            if j in used:
                continue
            right_amt = _num(movements[j].get("amount"))
            if right_amt is None:
                continue
            if abs(abs(left_amt) - abs(right_amt)) > tolerance:
                continue
            if (left_amt > 0) == (right_amt > 0):
                continue  # looking for offsetting pair
            used.add(i)
            used.add(j)
            desc = (
                f"Matching {abs(left_amt):.0f} between "
                f"{left.get('account') or left.get('label')} and "
                f"{movements[j].get('account') or movements[j].get('label')}"
            )
            events.append(
                Event(
                    id=f"evt_match_{i}_{j}",
                    description=desc,
                    discovery="matching_amount",
                    periods=[period] if period else [],
                    recurrence="timing",
                    evidence=[str(left.get("entry_id") or ""), str(movements[j].get("entry_id") or "")],
                    status="confirmed",
                    amount=abs(left_amt),
                )
            )
            break
    return events


def detect_accrual_reversal_actual_trio(
    entries: list[dict[str, Any]],
    *,
    period: str = "",
) -> list[Event]:
    """Accrual → reversal → actual chain when entry references / tags align."""
    by_tag: dict[str, list[dict[str, Any]]] = {}
    for entry in entries:
        tag = str(entry.get("tag") or entry.get("entry_reference") or "").strip()
        if not tag:
            continue
        by_tag.setdefault(tag, []).append(entry)
    events: list[Event] = []
    for tag, rows in by_tag.items():
        kinds = {str(r.get("entry_type") or "").casefold() for r in rows}
        if not ({"accrual", "reversal", "actual"} <= kinds or {"accrual", "reversal"} <= kinds):
            continue
        total = sum(abs(_num(r.get("amount")) or 0.0) for r in rows) / max(1, len(rows))
        events.append(
            Event(
                id=f"evt_accrual_{tag}",
                description=f"Accrual chain for {tag}",
                discovery="entry_reference",
                periods=[period] if period else [],
                recurrence="timing",
                evidence=[tag],
                status="confirmed",
                amount=total,
            )
        )
    return events


def detect_multiline_counterparty(
    movements: list[dict[str, Any]],
    *,
    period: str = "",
) -> list[tuple[Event, list[Link]]]:
    """Same vendor/customer on multiple lines → one event, links per line."""
    by_party: dict[str, list[dict[str, Any]]] = {}
    for row in movements:
        party = str(row.get("counterparty") or row.get("customer") or row.get("vendor") or "").strip()
        if not party:
            continue
        by_party.setdefault(party.casefold(), []).append(row)
    out: list[tuple[Event, list[Link]]] = []
    for key, rows in by_party.items():
        accounts = {str(r.get("account") or r.get("label") or "") for r in rows}
        if len(accounts) < 2:
            continue
        total = sum(_num(r.get("amount")) or 0.0 for r in rows)
        party = str(rows[0].get("counterparty") or rows[0].get("customer") or rows[0].get("vendor") or key)
        evt = Event(
            id=f"evt_multi_{key.replace(' ', '_')}",
            description=party,
            discovery="flux_vendor",
            periods=[period] if period else [],
            recurrence="unknown",
            evidence=[str(a) for a in accounts if a],
            status="confirmed",
            amount=total,
            counterparty=party,
        )
        links = [
            Link(
                id=f"lnk_multi_{key}_{i}",
                line_change_id=str(r.get("line_change_id") or r.get("account") or ""),
                event_id=evt.id,
                amount=_num(r.get("amount")),
                how_found="multiline_counterparty",
            )
            for i, r in enumerate(rows)
        ]
        out.append((evt, links))
    return out


def detect_bs_pl_pairs(
    pl_lines: list[dict[str, Any]],
    bs_lines: list[dict[str, Any]],
    *,
    tolerance: float = 1.0,
) -> tuple[list[Link], list[ReviewerFlag], list[OwnerQuestion]]:
    """Pair P&L movements with BS flux when amounts agree; else reviewer flag / question."""
    links: list[Link] = []
    flags: list[ReviewerFlag] = []
    questions: list[OwnerQuestion] = []
    for pl in pl_lines:
        pl_amt = _num(pl.get("amount") if pl.get("amount") is not None else pl.get("variance"))
        pair_hint = str(pl.get("bs_pair") or pl.get("pair_account") or "").strip()
        if pl_amt is None:
            continue
        match = None
        for bs in bs_lines:
            bs_label = str(bs.get("account") or bs.get("label") or "")
            if pair_hint and pair_hint.casefold() not in bs_label.casefold() and bs_label.casefold() not in pair_hint.casefold():
                continue
            bs_amt = _num(bs.get("amount") if bs.get("amount") is not None else bs.get("variance"))
            if bs_amt is None:
                continue
            if abs(abs(pl_amt) - abs(bs_amt)) <= tolerance:
                match = bs
                links.append(
                    Link(
                        id=f"lnk_bs_{pl.get('id') or pl_label(pl)}_{bs.get('id') or bs_label}",
                        line_change_id=str(pl.get("id") or pl_label(pl)),
                        event_id=str(bs.get("event_id") or ""),
                        amount=pl_amt,
                        how_found="bs_pl_pair",
                        share=1.0,
                    )
                )
                break
        if match is None and pair_hint:
            flags.append(
                ReviewerFlag(
                    kind="bs_pl_disagree",
                    line_change_id=str(pl.get("id") or pl_label(pl)),
                    message=f"P&L {pl_label(pl)} has no matching BS movement on {pair_hint}.",
                    amount=pl_amt,
                )
            )
            questions.append(
                OwnerQuestion(
                    id=f"oq_bs_{pl.get('id') or pl_label(pl)}",
                    line_change_id=str(pl.get("id") or pl_label(pl)),
                    owner=str(pl.get("owner") or ""),
                    question=f"Which balance-sheet account pairs with {pl_label(pl)} this period?",
                    status="open",
                )
            )
    return links, flags, questions


def volume_rate_timing_split(
    *,
    actual_volume: float,
    plan_volume: float,
    actual_rate: float,
    plan_rate: float,
) -> dict[str, float]:
    """Plan-defined volume × rate split (commentary reads; does not mutate the engine)."""
    volume_effect = (actual_volume - plan_volume) * plan_rate
    rate_effect = (actual_rate - plan_rate) * actual_volume
    # Cross term attributed to rate by convention (same as many FP&A bridges).
    return {
        "volume": volume_effect,
        "rate": rate_effect,
        "timing": 0.0,
        "total": volume_effect + rate_effect,
    }


def pl_label(row: dict[str, Any]) -> str:
    return str(row.get("account") or row.get("label") or "").strip()


def _num(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number:
        return None
    return number
