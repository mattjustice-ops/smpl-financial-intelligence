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


TXN_NEW = "new"
TXN_GONE = "gone"
TXN_UP = "up"
TXN_DOWN = "down"
TXN_CREDIT = "credit"
TXN_OTHER = "other"

_TXN_LABELS = {
    TXN_NEW: "new",
    TXN_GONE: "gone",
    TXN_UP: "up",
    TXN_DOWN: "down",
    TXN_CREDIT: "credit",
}


def classify_txn_move(
    *,
    prior_amount: float | None,
    current_amount: float | None,
    entry_type: str = "",
    event_kind: str = "",
    amount: float | None = None,
) -> str:
    """Campfire txn labels: new / gone / up / down / credit."""
    entry = (entry_type or "").casefold()
    kind = (event_kind or "").casefold()
    if "credit" in entry or "reversal" in entry or kind in {"credit_reversal", "credit"}:
        return TXN_CREDIT
    prior = _num(prior_amount)
    current = _num(current_amount)
    if prior is not None and current is not None:
        if abs(prior) < 0.005 and abs(current) >= 0.005:
            return TXN_NEW
        if abs(current) < 0.005 and abs(prior) >= 0.005:
            return TXN_GONE
        if current > prior + 0.005:
            return TXN_UP
        if current < prior - 0.005:
            return TXN_DOWN
        return TXN_UP
    delta = _num(amount)
    if delta is None:
        return TXN_UP
    return TXN_UP if delta >= 0 else TXN_DOWN


def txn_comparison(
    rows: list[dict[str, Any]],
    *,
    materiality: float = 10_000.0,
    line_variance: float | None = None,
) -> dict[str, Any]:
    """Compare counterparties across periods; labeled moves foot by construction.

    Each row should carry prior_amount / current_amount (spend levels) or a MoM
    amount. Material counterparties are labeled new/gone/up/down/credit; the
    sub-threshold remainder is one `other` finding so named + other always equals
    the covered delta (and line_variance when provided and complete).
    """
    floor = max(1.0, float(materiality or 10_000.0))
    findings: list[dict[str, Any]] = []
    small_net = 0.0
    covered = 0.0
    for index, row in enumerate(rows or []):
        if not isinstance(row, dict):
            continue
        prior = _num(row.get("prior_amount"))
        current = _num(row.get("current_amount"))
        if prior is not None and current is not None:
            delta = current - prior
        else:
            delta = _num(row.get("amount") if row.get("amount") is not None else row.get("variance"))
            if delta is None:
                continue
            prior = prior if prior is not None else 0.0
            current = current if current is not None else (prior + delta)
        if abs(delta) < 1e-9:
            continue
        covered += delta
        party = str(
            row.get("counterparty") or row.get("customer") or row.get("vendor") or row.get("label") or ""
        ).strip()
        move = classify_txn_move(
            prior_amount=prior,
            current_amount=current,
            entry_type=str(row.get("entry_type") or ""),
            event_kind=str(row.get("event_kind") or ""),
            amount=delta,
        )
        if abs(delta) < floor and move != TXN_CREDIT:
            small_net += delta
            continue
        tx_count = _num(row.get("tx_count"))
        prior_tx = _num(row.get("prior_tx_count"))
        findings.append(
            {
                "id": f"txn_{index}_{move}",
                "kind": move,
                "label": _TXN_LABELS.get(move, move),
                "counterparty": party,
                "amount": delta,
                "prior_amount": prior,
                "current_amount": current,
                "tx_count": int(tx_count) if tx_count is not None else None,
                "prior_tx_count": int(prior_tx) if prior_tx is not None else None,
                "account_number": str(row.get("account_number") or "").strip(),
                "department": str(row.get("department") or "").strip(),
            }
        )
    if abs(small_net) >= 1e-9:
        findings.append(
            {
                "id": "txn_other",
                "kind": TXN_OTHER,
                "label": "other",
                "counterparty": "other counterparties",
                "amount": small_net,
                "prior_amount": None,
                "current_amount": None,
                "tx_count": None,
                "prior_tx_count": None,
                "account_number": "",
                "department": "",
            }
        )
    claimed = sum(float(item["amount"]) for item in findings)
    # By construction, claimed == covered (material + other). Optional full-line check.
    tie_gap = None
    if line_variance is not None:
        gap = float(line_variance) - claimed
        if abs(gap) >= 0.005:
            tie_gap = gap
    findings.sort(key=lambda item: (-abs(float(item["amount"])), str(item.get("counterparty") or "")))
    return {
        "findings": findings,
        "claimed": claimed,
        "covered": covered,
        "tie_gap": tie_gap,
        # Labeled set always foots the compared counterparty deltas (not the full GL
        # line when the journal sample is partial — that gap stays in tie_gap).
        "foots": abs(claimed - covered) < 0.005,
    }


def _txn_money(amount: float) -> str:
    abs_amt = abs(amount)
    if abs_amt >= 1_000_000:
        return "$" + "{:.2f}".format(abs_amt / 1_000_000) + "m"
    if abs_amt >= 1_000:
        return "$" + "{:.2f}".format(abs_amt / 1_000) + "k"
    if abs_amt < 100:
        return "$" + "{:.2f}".format(abs_amt)
    return "$" + "{:.0f}".format(abs_amt)


def txn_comparison_bit(finding: dict[str, Any]) -> str:
    """Short prose chip for one txn finding (Campfire-style label)."""
    party = str(finding.get("counterparty") or "").strip() or "activity"
    kind = str(finding.get("kind") or finding.get("label") or "").casefold()
    amount = _num(finding.get("amount")) or 0.0
    money = _txn_money(amount)
    count = finding.get("tx_count")
    prior_count = finding.get("prior_tx_count")
    count_bit = ""
    if count is not None and prior_count is not None and int(count) != int(prior_count):
        count_bit = f" ({int(prior_count)}→{int(count)} txns)"
    elif count is not None:
        count_bit = f" ({int(count)} txns)"
    tag = str(finding.get("tag") or "").strip()
    # Chip itself stays unbracketed; the writer nests chips in [] under the driver (m1-g5).
    # Do not treat a tag that is merely a substring of the payee name as already stated.
    tag_bit = f", {tag}" if tag and tag.casefold() != party.casefold() else ""
    if kind == TXN_NEW:
        return f"{party} new {money}{count_bit}{tag_bit}"
    if kind == TXN_GONE:
        return f"{party} gone {money}{count_bit}{tag_bit}"
    if kind == TXN_CREDIT:
        return f"{party} credit {money}{count_bit}{tag_bit}"
    if kind == TXN_DOWN:
        return f"{party} down {money}{count_bit}{tag_bit}"
    if kind == TXN_OTHER:
        return f"other counterparties {money}"
    return f"{party} up {money}{count_bit}{tag_bit}"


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
