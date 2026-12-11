"""Top-down section prose from StandardPackage (never invents Level-5 causes).

Board prose never contains questions or placeholders. Owner questions live on
the review queue only. m1-g5 sentence patterns: section → department (or line)
→ footed drivers with driven by / partly offset by; named vendor findings nest
in brackets under the driver they explain — never a CoA dump of every GL line.
"""

from __future__ import annotations

import re
from typing import Any

from app.services.commentary.standard_checks import (
    churn_change_verb,
    strip_record_id_suffix,
)
from app.services.commentary.standard_events import classify_txn_move, txn_comparison_bit
from app.services.commentary.standard_package import (
    DRIVER_SHARE_OF_LINE,
    UNCODED_COUNTERPARTY,
    is_placeholder_counterparty,
)
from app.services.commentary.material_escalation import (
    ESCALATION_WEB,
    attached_web_clause,
    withhold_counterparty_why,
)
from app.services.commentary.why_rank import MEASURE_ARR, MEASURE_LABOR_BRIDGE, rank_why, trips_materiality


def money(amount: float, *, signed: bool = False) -> str:
    """Currency for board prose: $1.32m / $462.64k / $537."""
    sign = "-" if amount < 0 and signed else ""
    abs_amt = abs(amount)
    if abs_amt >= 1_000_000:
        body = "$" + "{:.2f}".format(abs_amt / 1_000_000) + "m"
    elif abs_amt >= 1_000:
        body = "$" + "{:.2f}".format(abs_amt / 1_000) + "k"
    else:
        # Small amounts stay in dollars (Cost of revenue style: $537).
        body = "$" + ("{:.2f}".format(abs_amt) if abs_amt < 100 else "{:.0f}".format(abs_amt))
    return sign + body if signed and amount < 0 else body


def money_signed(amount: float) -> str:
    """Signed currency with + / − for parent and driver lists."""
    if abs(amount) < 1e-9:
        return money(0.0)
    prefix = "+" if amount > 0 else "−"
    return prefix + money(abs(amount))


def others_phrase(count: int, amount: float, *, as_change: bool = True) -> str:
    """Singular/plural + change wording (never bare 'at')."""
    noun = "other" if count == 1 else "others"
    if as_change:
        verb = "adding" if amount >= 0 else "reducing"
        return "and " + str(count) + " " + noun + " " + verb + " " + money(abs(amount))
    return "and " + str(count) + " " + noun + " totaling " + money(abs(amount))


def other_accounts_prose(
    amount: float,
    parts: list[dict[str, Any]] | None = None,
    *,
    offsets: bool = False,
) -> str | None:
    """Named remainder as a real sum, listing every account inside it.

    Returns None when the sum is zero. Never computes amount as
    variance − named — callers must pass the sum of unnamed parts.
    """
    if abs(amount) < 1e-9:
        return None
    labels: list[str] = []
    seen: set[str] = set()
    ordered = sorted(
        list(parts or []),
        key=lambda p: (-abs(_num(p.get("variance")) or _num(p.get("amount")) or 0.0), str(p.get("label") or "")),
    )
    for part in ordered:
        label = str(part.get("label") or "").strip()
        if not label:
            continue
        key = label.casefold()
        if key in seen:
            continue
        part_amt = _num(part.get("variance"))
        if part_amt is None:
            part_amt = _num(part.get("amount"))
        if part_amt is not None and abs(part_amt) < 1e-9:
            continue
        seen.add(key)
        labels.append(label)
    list_bit = (" (" + ", ".join(labels) + ")") if labels else ""
    money_amt = money(abs(amount))
    if offsets:
        return "partly offset by " + money_amt + " in other accounts" + list_bit
    return money_amt + " in other accounts" + list_bit


_CENT = 0.005
_CURRENCY_IN_TEXT = re.compile(r"\$(\d[\d,]*(?:\.\d+)?)([kmKM])?")


def _amount_in_text(text: str, amount: float) -> bool:
    """True when the sentence shows this amount in money()/money_signed form."""
    if abs(amount) < 1e-9:
        return True
    blob = (text or "").replace("−", "-").replace("–", "-").casefold()
    candidates = {
        money(abs(amount)).casefold(),
        money_signed(amount).replace("−", "-").casefold(),
        ("-" + money(abs(amount))).casefold(),
        ("+" + money(abs(amount))).casefold(),
    }
    for form in candidates:
        if form and form.lstrip("+-") and form in blob:
            return True
        bare = form.lstrip("+-")
        if bare and bare in blob:
            return True
    return False


def _label_in_text(text: str, label: str) -> bool:
    needle = re.sub(r"\s+", " ", (label or "").strip().casefold())
    if not needle:
        return False
    blob = re.sub(r"\s+", " ", (text or "").casefold())
    return needle in blob


def _text_amounts(text: str) -> list[float]:
    """Dollar amounts stated in the sentence, scaled back to dollars."""
    out: list[float] = []
    for match in _CURRENCY_IN_TEXT.finditer(text or ""):
        raw = match.group(1).replace(",", "")
        try:
            stated = float(raw)
        except ValueError:
            continue
        suffix = (match.group(2) or "").lower()
        if suffix == "k":
            out.append(stated * 1_000)
        elif suffix == "m":
            out.append(stated * 1_000_000)
        else:
            out.append(stated)
    return out


def _display_dollars(amount: float) -> float:
    """Exact dollars implied by money(abs(amount)) — rounding in text is not a gap."""
    form = money(abs(amount))
    body = form[1:]
    if body.endswith("k"):
        return float(body[:-1]) * 1_000
    if body.endswith("m"):
        return float(body[:-1]) * 1_000_000
    return float(body)


def _amount_matches_record(stated: float, record_amounts: list[float]) -> bool:
    """Stated sentence dollars must equal a record amount's displayed form."""
    for amount in record_amounts:
        if abs(_display_dollars(amount) - stated) < _CENT:
            return True
        if abs(abs(amount) - stated) < _CENT:
            return True
    return False


def sentence_text_gap(
    sentence: str,
    *,
    change: float,
    named: list[dict[str, Any]],
    other_amount: float | None = None,
) -> float:
    """Gap using only amounts that appear in the published sentence text.

    What-only / volume-rate sentences (no named parts) foot when the change
    itself is stated — there is no driver list to sum.
    """
    other = other_amount if other_amount is not None else 0.0
    has_named = any(
        str(part.get("label") or "").strip()
        and _num(part.get("amount") if part.get("amount") is not None else part.get("variance")) is not None
        for part in named
    )
    if not has_named and abs(other) < 1e-9:
        return 0.0 if _amount_in_text(sentence, change) else change
    claimed = 0.0
    for part in named:
        label = str(part.get("label") or "").strip()
        amt = _num(part.get("amount"))
        if amt is None:
            amt = _num(part.get("variance"))
        if not label or amt is None:
            continue
        if _label_in_text(sentence, label) and _amount_in_text(sentence, amt):
            claimed += amt
    if (
        abs(other) >= 1e-9
        and "other accounts" in (sentence or "").casefold()
        and _amount_in_text(sentence, other)
    ):
        claimed += other
    gap = change - claimed
    # Sub-dollar dust after near-equal reclass nets is treated as footed.
    return 0.0 if abs(gap) < 1.0 else gap


def sentence_matches_record(
    sentence: str,
    *,
    change: float,
    named: list[dict[str, Any]],
    other_amount: float | None = None,
    other_parts: list[dict[str, Any]] | None = None,
    current: float | None = None,
) -> tuple[bool, list[str]]:
    """Tie the displayed sentence to the line record.

    Every record part must appear with its amount; every $ amount in the text
    must belong to the record. The foot gap counts only amounts that appear in
    the text — a part left out of the sentence cannot silently fill the gap.
    """
    missing: list[str] = []
    if not _amount_in_text(sentence, change):
        missing.append("change " + money_signed(change))
    if (
        current is not None
        and abs(current) >= 1e-9
        and _dir(change) in {"increased", "decreased"}
        and not _amount_in_text(sentence, current)
    ):
        missing.append("current " + money(current))

    record_amounts = [change]
    if current is not None:
        record_amounts.append(current)
    for part in named:
        label = str(part.get("label") or "").strip()
        amt = _num(part.get("amount"))
        if amt is None:
            amt = _num(part.get("variance"))
        if not label or amt is None:
            continue
        record_amounts.append(amt)
        if not _label_in_text(sentence, label):
            missing.append(label)
        elif not _amount_in_text(sentence, amt):
            missing.append(label + " " + money_signed(amt))
    other = other_amount if other_amount is not None else 0.0
    parts = list(other_parts or [])
    if abs(other) >= 1e-9:
        record_amounts.append(other)
        if "other accounts" not in (sentence or "").casefold():
            missing.append("other accounts " + money(abs(other)))
        elif not _amount_in_text(sentence, other):
            missing.append("other accounts " + money(abs(other)))
        for part in parts:
            label = str(part.get("label") or "").strip()
            amt = _num(part.get("variance"))
            if amt is None:
                amt = _num(part.get("amount"))
            if not label:
                continue
            if amt is not None:
                record_amounts.append(amt)
            if not _label_in_text(sentence, label):
                missing.append("other accounts part " + label)

    for stated in _text_amounts(sentence):
        if not _amount_matches_record(stated, record_amounts):
            missing.append("extra amount " + money(stated))

    text_gap = sentence_text_gap(sentence, change=change, named=named, other_amount=other)
    # Match why_rank: sub-dollar dust after near-equal reclass nets is not a miss.
    if abs(text_gap) >= 1.0:
        missing.append("text gap " + money_signed(text_gap))
    return not missing, missing


_PLACEHOLDER = re.compile(
    r"^Vendor\s+(Engineering|Product|Sales|Marketing|Support|Finance|Customer\s+Success|R&D|G&A)\s*$",
    re.IGNORECASE,
)


def board_line_label(lc: dict[str, Any]) -> str:
    """GL label plus department when account×dept grain would otherwise collide."""
    account = str(lc.get("account") or "").strip()
    dept = str(lc.get("department") or "").strip()
    if not account:
        return dept
    if dept and dept.casefold() != account.casefold() and dept.casefold() not in account.casefold():
        return f"{account} ({dept})"
    return account


def ending_balance_bit(
    variance: float,
    current: float | None,
    prior: float | None,
) -> str:
    """m1-g6: ' to $Y' only when ending agrees with the verb and the prior.

    Omits the ending when prior is missing, the identity prior+change≠current,
    the verb disagrees with current vs prior, the balance crosses zero, or the
    ending is negative (unsigned $Y would mislead).
    """
    if current is None or prior is None:
        return ""
    if abs(current) < 1e-9:
        return ""
    if abs((prior + variance) - current) >= 1.0:
        return ""
    if variance >= 0 and current + _CENT < prior:
        return ""
    if variance < 0 and current - _CENT > prior:
        return ""
    # Credit→debit (or reverse) "increased to $6.50k" misreads the path.
    if (prior < 0 <= current) or (current < 0 <= prior):
        return ""
    if current < 0:
        return ""
    if _dir(variance) not in {"increased", "decreased"}:
        return ""
    return " to " + money(current)


def _gl_driver_label(account: str) -> str:
    """Account title for department sentences — drop leading CoA number when present."""
    label = (account or "").strip()
    stripped = re.sub(r"^\d{3,5}\s+", "", label).strip()
    return stripped or label


def write_standard_paragraph(evidence: dict[str, Any]) -> str:
    """Section lede → linked stories → relevant detail; questions stay on the queue."""
    package = evidence.get("standard_package") or {}
    if not package:
        return ""
    line_changes = list(package.get("line_changes") or [])
    drivers = {d["id"]: d for d in package.get("drivers") or [] if d.get("id")}
    events = {e["id"]: e for e in package.get("events") or [] if e.get("id")}
    links = list(package.get("links") or [])
    shared = (package.get("settings") or {}).get("shared_drivers") or {}
    parent = evidence.get("parent") or {}

    by_line = {lc["id"]: lc for lc in line_changes if lc.get("id")}
    links_by_line: dict[str, list[dict[str, Any]]] = {}
    for link in links:
        lid = str(link.get("line_change_id") or "")
        if lid:
            links_by_line.setdefault(lid, []).append(link)

    evidence_by_id = {
        str(l.get("line_change_id") or ""): l
        for l in evidence.get("lines") or []
        if str(l.get("line_change_id") or "").strip()
    }
    evidence_lines = {str(l.get("label") or ""): l for l in evidence.get("lines") or []}

    parent_label = str(parent.get("label") or "").strip()
    parent_var = _num(parent.get("variance"))
    parent_cur = _num(parent.get("current"))
    parent_prior = _num(parent.get("comparison_amount"))
    if parent_prior is None and parent_var is not None and parent_cur is not None:
        parent_prior = parent_cur - parent_var

    # Parent names department rollups when lines are account×dept; otherwise each child.
    # Never fold children into "other accounts" on the parent lede.
    raw_amount_lines = [
        lc
        for lc in line_changes
        if _num(lc.get("amount")) is not None
        and abs(_num(lc.get("amount")) or 0) >= 1e-9
        and str(lc.get("account") or "").casefold() != parent_label.casefold()
    ]

    def _effect_preview(lc: dict[str, Any]) -> float:
        return _num(lc.get("amount")) or 0.0

    dept_totals: dict[str, float] = {}
    for lc in raw_amount_lines:
        dept = str(lc.get("department") or "").strip()
        acct = str(lc.get("account") or "").strip()
        # account×dept grain: department differs from the GL label.
        if dept and dept.casefold() != acct.casefold():
            dept_totals[dept] = dept_totals.get(dept, 0.0) + _effect_preview(lc)

    account_x_dept = bool(dept_totals)
    if dept_totals:
        all_amount_lines = [
            {"account": dept, "amount": total, "department": dept}
            for dept, total in sorted(dept_totals.items(), key=lambda item: -abs(item[1]))
        ]
    else:
        all_amount_lines = sorted(raw_amount_lines, key=lambda lc: abs(_num(lc.get("amount")) or 0), reverse=True)

    # Board detail: account×dept grain publishes department sentences (GL accounts
    # are drivers). Otherwise each relevant line gets a sentence (held → What-only).
    gl_by_dept: dict[str, list[dict[str, Any]]] = {}
    if account_x_dept:
        for lc in raw_amount_lines:
            dept = str(lc.get("department") or "").strip()
            acct = str(lc.get("account") or "").strip()
            if dept and dept.casefold() != acct.casefold():
                gl_by_dept.setdefault(dept, []).append(lc)
        detail_lines = []
    else:
        detail_lines = [
            lc
            for lc in line_changes
            if lc.get("relevant") and _num(lc.get("amount")) is not None
        ]
        detail_lines.sort(key=lambda lc: abs(_num(lc.get("amount")) or 0), reverse=True)

    blocks: list[str] = []
    shared_said: set[str] = set()
    # Keep the feeds, ties, and owner items already stamped. The package dump
    # does not carry that list, and replacing it dropped them from the screen.
    review_queue = list(evidence.get("review_queue") or package.get("review_queue") or [])
    operating = evidence.get("operating_window") if isinstance(evidence.get("operating_window"), dict) else {}
    for missing in operating.get("missing") or []:
        if not isinstance(missing, dict):
            continue
        message = str(missing.get("message") or "").strip()
        if not message:
            continue
        review_queue.append(
            {
                "kind": "missing_feed",
                "line_change_id": "",
                "feed_id": str(missing.get("feed_id") or ""),
                "message": message,
                "amount": None,
            }
        )
    settings = package.get("settings") or {}
    materiality = float(
        settings.get("materiality")
        or evidence.get("materiality")
        or 10_000.0
    )
    share_setting = float(settings.get("driver_share_of_line") or DRIVER_SHARE_OF_LINE)

    def _queue(kind: str, line_change_id: str, message: str, amount: float | None = None) -> None:
        review_queue.append(
            {
                "kind": kind,
                "line_change_id": line_change_id,
                "message": message,
                "amount": amount,
            }
        )

    def _what_only(
        label: str,
        variance: float,
        current: float | None,
        prior: float | None = None,
    ) -> str:
        direction = _dir(variance)
        text = label + " " + direction + " " + money(abs(variance))
        text += ending_balance_bit(variance, current, prior)
        return text + "."

    def _evidence_for_line(lc: dict[str, Any]) -> dict[str, Any]:
        by_id = evidence_by_id.get(str(lc.get("id") or ""))
        if by_id:
            return by_id
        return evidence_lines.get(str(lc.get("account") or "")) or {}

    def _effect(lc: dict[str, Any]) -> float:
        ev = _evidence_for_line(lc)
        contrib = _num(ev.get("contribution"))
        if contrib is not None:
            return contrib
        return _num(lc.get("amount")) or 0.0

    # Parent lede: every department named; hold notes stay on the queue.
    # If children do not foot, still publish What and queue the gap.
    if parent_label and parent_var is not None and len(all_amount_lines) >= 1:
        named_sum = sum(_effect(lc) for lc in all_amount_lines)
        parent_gap = parent_var - named_sum
        if abs(parent_gap) >= _CENT:
            _queue(
                "tie_gap",
                "",
                parent_label + ": departments miss the parent by " + money(abs(parent_gap)),
                parent_gap,
            )
            blocks.append(_what_only(parent_label, parent_var, parent_cur, parent_prior))
        else:
            direction = _dir(parent_var)
            lede = parent_label + " " + direction + " " + money(abs(parent_var))
            lede += ending_balance_bit(parent_var, parent_cur, parent_prior)
            same = [lc for lc in all_amount_lines if (_effect(lc) >= 0) == (parent_var >= 0)]
            opp = [lc for lc in all_amount_lines if (_effect(lc) >= 0) != (parent_var >= 0)]
            same.sort(key=lambda lc: abs(_effect(lc)), reverse=True)
            opp.sort(key=lambda lc: abs(_effect(lc)), reverse=True)
            same_bits = [
                str(lc.get("account") or "").strip() + " " + money_signed(_effect(lc))
                for lc in same
                if str(lc.get("account") or "").strip()
            ]
            opp_bits = [
                str(lc.get("account") or "").strip() + " " + money_signed(_effect(lc))
                for lc in opp
                if str(lc.get("account") or "").strip()
            ]
            if same_bits and opp_bits:
                lede += ", driven by " + _join(same_bits) + ", partly offset by " + _join(opp_bits)
            elif same_bits:
                lede += ", driven by " + _join(same_bits)
            elif opp_bits:
                lede += ", partly offset by " + _join(opp_bits)
            # Held/blocked children: review note on the queue only.
            for lc in all_amount_lines:
                if not (lc.get("blocked") or lc.get("held")):
                    continue
                reason = str(lc.get("block_reason") or "held for review").strip()
                _queue(
                    "held_line",
                    str(lc.get("id") or ""),
                    str(lc.get("account") or "") + ": " + reason,
                    _effect(lc),
                )
            candidate = lede + "."
            named_parts = [
                {"label": str(lc.get("account") or "").strip(), "amount": _effect(lc)}
                for lc in all_amount_lines
                if str(lc.get("account") or "").strip()
            ]
            parent_ending = ending_balance_bit(parent_var, parent_cur, parent_prior)
            ok, missing = sentence_matches_record(
                candidate,
                change=parent_var,
                named=named_parts,
                other_amount=0.0,
                other_parts=[],
                current=parent_cur if parent_ending else None,
            )
            if ok:
                blocks.append(candidate)
            else:
                _queue(
                    "sentence_tie",
                    "",
                    parent_label + ": sentence missing " + ", ".join(missing),
                    parent_gap,
                )
                blocks.append(_what_only(parent_label, parent_var, parent_cur, parent_prior))

    # Shared driver/event once — every department part with its amount (same tie rule).
    # If parts do not foot, publish What-only and queue the gap.
    # account×dept grain: drivers live inside department sentences (no shared CoA dump).
    for key, rows in shared.items():
        if account_x_dept:
            break
        if len(rows) < 2:
            continue
        total = sum(float(r.get("amount") or 0) for r in rows)
        display = key.title() if key.islower() else key
        for d in drivers.values():
            if str(d.get("name") or "").casefold() == key:
                display = str(d.get("name"))
                break
        named_parts: list[dict[str, Any]] = []
        same_bits: list[str] = []
        opp_bits: list[str] = []
        ordered = sorted(rows, key=lambda r: abs(_num(r.get("amount")) or 0), reverse=True)
        for row in ordered:
            amt = _num(row.get("amount"))
            if amt is None or abs(amt) < 1e-9:
                continue
            lc = by_line.get(str(row.get("line_change_id") or ""))
            label = board_line_label(lc) if lc else ""
            if not label:
                continue
            named_parts.append({"label": label, "amount": amt})
            bit = label + " " + money_signed(amt)
            if (amt >= 0) == (total >= 0):
                same_bits.append(bit)
            else:
                opp_bits.append(bit)
        direction = "fell" if total < 0 else "rose"
        what = display + " " + direction + " " + money(abs(total)) + "."
        sentence = display + " " + direction + " " + money(abs(total))
        if same_bits and opp_bits:
            sentence += ", driven by " + _join(same_bits) + ", partly offset by " + _join(opp_bits)
        elif same_bits:
            sentence += ", driven by " + _join(same_bits)
        elif opp_bits:
            sentence += ", partly offset by " + _join(opp_bits)
        candidate = sentence + "."
        claimed = sum(float(p["amount"]) for p in named_parts)
        rollup_gap = total - claimed
        if abs(rollup_gap) >= _CENT:
            _queue(
                "tie_gap",
                "",
                display + ": shared roll-up parts miss the total by " + money(abs(rollup_gap)),
                rollup_gap,
            )
            blocks.append(what)
            shared_said.add(key)
            continue
        ok, missing = sentence_matches_record(
            candidate,
            change=total,
            named=named_parts,
            other_amount=0.0,
            other_parts=[],
            current=None,
        )
        missing = [m for m in missing if not m.startswith("extra amount ")]
        if missing:
            _queue(
                "sentence_tie",
                "",
                display + ": sentence missing " + ", ".join(missing),
                rollup_gap,
            )
            blocks.append(what)
        else:
            blocks.append(candidate)
        shared_said.add(key)

    # m1-g5: account×dept → one sentence per material department; GL accounts are drivers.
    if account_x_dept:
        for dept, total in sorted(dept_totals.items(), key=lambda item: -abs(item[1])):
            children = list(gl_by_dept.get(dept) or [])
            if not children or abs(total) < 1e-9:
                continue
            prior = sum(_num(c.get("comparison_amount")) or 0.0 for c in children)
            child_relevant = any(bool(c.get("relevant")) for c in children)
            if not child_relevant and not trips_materiality(total, base=prior, floor=materiality):
                continue
            for child in children:
                if not (child.get("held") or child.get("blocked")):
                    continue
                _queue(
                    "held_line",
                    str(child.get("id") or ""),
                    board_line_label(child)
                    + ": "
                    + str(child.get("block_reason") or "held for review").strip(),
                    _num(child.get("amount")),
                )
            parts = [
                {
                    "label": _gl_driver_label(str(c.get("account") or "")),
                    "variance": _num(c.get("amount")) or 0.0,
                    "id": str(c.get("id") or ""),
                    "account": str(c.get("account") or ""),
                }
                for c in children
                if _num(c.get("amount")) is not None and abs(_num(c.get("amount")) or 0.0) >= 1e-9
            ]
            ranked = rank_why(
                total,
                parts,
                materiality=materiality,
                share_setting=share_setting,
            )
            named = list(ranked.named)
            unnamed = list(ranked.unnamed)
            remainder = float(ranked.remainder) if ranked.remainder is not None else 0.0
            findings_by_account: dict[str, list[str]] = {}
            clauses_by_account: dict[str, str] = {}
            for child in children:
                child_ev = _evidence_for_line(child)
                child_hc = ""
                try:
                    from app.services.commentary.operational_facts import headcount_clause

                    child_hc = headcount_clause(list(child_ev.get("facts") or []))
                except Exception:
                    child_hc = ""
                child_base = _web_cited(
                    child,
                    child_ev,
                    vol_rate=_volume_rate_clause(child_ev.get("facts") or []),
                    hc_bit=child_hc,
                    evidence=evidence,
                )
                child_clause = ""
                child_escalation = str(child.get("escalation") or "")
                if child_escalation == ESCALATION_WEB and not child_base:
                    child_clause = attached_web_clause(
                        label=str(child.get("account") or ""),
                        evidence=evidence,
                    )
                child_cited = child_base or bool(child_clause)
                acct_key = _gl_driver_label(str(child.get("account") or "")).casefold()
                if child_clause:
                    clauses_by_account[acct_key] = child_clause
                if child_escalation == ESCALATION_WEB and not child_cited:
                    _queue_missing_web(evidence, child, review_queue=_queue)
                if withhold_counterparty_why(
                    escalation=child_escalation,
                    web_cited=child_cited,
                ):
                    continue
                _why, _refs, findings = _why_bits_for_line(
                    child,
                    links_by_line=links_by_line,
                    drivers=drivers,
                    events=events,
                    shared_said=shared_said,
                    evidence=evidence,
                    line_variance=_num(child.get("amount")) or 0.0,
                )
                if not findings:
                    continue
                acct_key = _gl_driver_label(str(child.get("account") or "")).casefold()
                findings_by_account.setdefault(acct_key, []).extend(findings)
            direction = "rose" if total >= 0 else "fell"
            web_bits = [bit for bit in clauses_by_account.values() if bit]
            sentence = dept + " " + direction + " " + money(abs(total))
            same_bits: list[str] = []
            opp_bits: list[str] = []
            named_for_check: list[dict[str, Any]] = []
            for d in named:
                d_label = str(d.get("label") or "").strip()
                d_amt = _num(d.get("variance"))
                if not d_label or d_amt is None:
                    continue
                named_for_check.append({"label": d_label, "amount": d_amt})
                bit = d_label + " " + money_signed(d_amt)
                web_clause = clauses_by_account.pop(d_label.casefold(), "")
                if web_clause:
                    bit += " (" + web_clause + ")"
                extras = findings_by_account.pop(d_label.casefold(), [])
                if extras:
                    bit += _bracket_findings(extras)
                if (d_amt >= 0) == (total >= 0):
                    same_bits.append(bit)
                else:
                    opp_bits.append(bit)
            orphan_findings = [bit for bits in findings_by_account.values() for bit in bits]
            if same_bits and opp_bits:
                sentence += ", driven by " + _join(same_bits) + ", partly offset by " + _join(opp_bits)
            elif same_bits:
                sentence += ", driven by " + _join(same_bits)
            elif opp_bits:
                sentence += ", partly offset by " + _join(opp_bits)
            elif orphan_findings:
                sentence += ", driven by " + _bracket_findings(orphan_findings).strip()
                orphan_findings = []
            if abs(remainder) >= 1e-9 and named_for_check:
                offsets = bool(ranked.remainder_offsets) or ((remainder > 0) != (total > 0))
                clause = other_accounts_prose(remainder, unnamed, offsets=offsets)
                if clause:
                    bare = (
                        clause[len("partly offset by ") :]
                        if clause.startswith("partly offset by ")
                        else clause
                    )
                    if offsets and opp_bits:
                        sentence += " and " + bare
                    elif offsets:
                        sentence += ", partly offset by " + bare
                    else:
                        sentence += (" and " if (same_bits or opp_bits) else ", driven by ") + bare
            if orphan_findings:
                sentence += _bracket_findings(orphan_findings)
            for bit in web_bits:
                if bit not in sentence:
                    sentence += " (" + bit + ")"
            candidate = sentence.rstrip(".") + "."
            has_why = "driven by" in candidate or "partly offset by" in candidate
            cites_web = any(bit in candidate for bit in web_bits)
            if not has_why and not cites_web:
                blocks.append(dept + " " + direction + " " + money(abs(total)) + ".")
                continue
            if not named_for_check:
                # Findings-only department sentence — chips do not foot the GL rollup.
                blocks.append(candidate)
                continue
            ok, missing = sentence_matches_record(
                candidate,
                change=total,
                named=list(named_for_check),
                other_amount=remainder if named_for_check else 0.0,
                other_parts=unnamed if named_for_check and abs(remainder) >= 1e-9 else [],
                current=None,
            )
            missing = [m for m in missing if not m.startswith("extra amount ")]
            if missing:
                _queue(
                    "sentence_tie",
                    "",
                    dept + ": Why omitted — " + ", ".join(missing),
                    total,
                )
                blocks.append(dept + " " + direction + " " + money(abs(total)) + ".")
            else:
                blocks.append(candidate)

    for lc in detail_lines:
        raw_account = str(lc.get("account") or "")
        label = board_line_label(lc)
        variance = _num(lc.get("amount"))
        current = _num(lc.get("current"))
        prior = _num(lc.get("comparison_amount"))
        if prior is None and variance is not None and current is not None:
            prior = current - variance
        if variance is None:
            continue
        if "bad debt" in raw_account.casefold():
            continue
        ending_bit = ending_balance_bit(variance, current, prior)
        what = _what_only(label, variance, current, prior)
        ev_line = _evidence_for_line(lc)
        ranked = ev_line.get("ranked") or {}
        named_drivers = list(ranked.get("named") or [])
        prose_drivers = list(named_drivers)
        other_parts = list(ev_line.get("other_accounts_parts") or ranked.get("unnamed") or [])
        other = _num(ev_line.get("other_accounts"))
        if other is None and named_drivers:
            other = sum(_num(p.get("variance")) or _num(p.get("amount")) or 0.0 for p in other_parts)
        if other is None:
            other = 0.0

        named_sum = sum(_num(d.get("variance")) or 0.0 for d in prose_drivers)
        other_sum = sum(_num(p.get("variance")) or _num(p.get("amount")) or 0.0 for p in other_parts)
        if named_drivers:
            remainder = other_sum if other_parts else other
            record_gap = variance - (named_sum + remainder)
        else:
            remainder = 0.0
            record_gap = 0.0

        # Ranker is the source of truth for line footing. A null tie_gap means
        # sub-dollar dust was absorbed — do not re-invent a hold from named math.
        if "tie_gap" in ranked:
            tie_gap = ranked.get("tie_gap")
            record_gap = float(tie_gap) if tie_gap is not None and abs(float(tie_gap)) >= _CENT else 0.0
        for d in named_drivers:
            if "bad debt" not in str(d.get("label") or "").casefold():
                continue
            bd_amt = _num(d.get("variance")) or 0.0
            _queue(
                "held_line",
                str(lc.get("id") or ""),
                label + ": review Bad Debt " + money_signed(bd_amt) + " (amount kept in sentence)",
                bd_amt,
            )

        # Held / blocked / untied Why → publish What, queue the reason.
        why_blocked = bool(lc.get("held") or lc.get("blocked"))
        if why_blocked:
            reason = str(lc.get("block_reason") or "held for review").strip()
            _queue("held_line", str(lc.get("id") or ""), label + ": " + reason, variance)
            blocks.append(what)
            continue
        stock_clause = ""
        if "subscription" in raw_account.casefold():
            from app.services.commentary.customer_comparison import customer_comparison_clause

            stock_clause = customer_comparison_clause(
                evidence.get("customer_comparison"),
                revenue_current=current,
                revenue_prior=prior,
            )
        comparison_kind = str(evidence.get("comparison_kind") or "").strip().lower()
        if stock_clause and comparison_kind == "yoy":
            # Drivers explain the year. The line's own dollar change stays so the sentence ties.
            blocks.append(stock_clause + " " + what)
            continue
        if comparison_kind in {"budget", "ytd", "qoq"} and "subscription" in raw_account.casefold():
            from app.services.commentary.operating_window import operating_clause

            window_clause = operating_clause(evidence.get("operating_window"), money=money)
            if window_clause:
                blocks.append(window_clause + " " + what)
                continue
        if named_drivers and abs(record_gap) >= _CENT:
            named_labels = {str(d.get("label") or "").strip() for d in named_drivers if str(d.get("label") or "").strip()}
            unnamed_labels = {str(p.get("label") or "").strip() for p in other_parts if str(p.get("label") or "").strip()}
            line_labels = {
                str(d.get("label") or "").strip()
                for d in (ev_line.get("drivers") or [])
                if str(d.get("label") or "").strip()
            }
            neither = sorted(lab for lab in line_labels if lab not in named_labels and lab not in unnamed_labels)
            _queue(
                "tie_gap",
                str(lc.get("id") or ""),
                label
                + ": named amounts plus other accounts miss the line by "
                + money(abs(record_gap))
                + (
                    "; accounts in neither list: " + ", ".join(neither)
                    if neither
                    else "; no account in the line covers this gap"
                ),
                record_gap,
            )
            blocks.append(what)
            continue

        direction = _dir(variance)
        sentence = label + " " + direction + " " + money(abs(variance))
        sentence += ending_bit

        vol_rate = _volume_rate_clause(ev_line.get("facts") or [])
        hc_bit = ""
        try:
            from app.services.commentary.operational_facts import headcount_clause

            hc_bit = headcount_clause(list(ev_line.get("facts") or []))
        except Exception:
            hc_bit = ""
        base_cited = _web_cited(
            lc,
            ev_line,
            vol_rate=vol_rate,
            hc_bit=hc_bit,
            evidence=evidence,
        )
        web_clause = ""
        if str(lc.get("escalation") or "") == ESCALATION_WEB and not base_cited:
            web_clause = attached_web_clause(label=raw_account or label, evidence=evidence)
        web_cited = base_cited or bool(web_clause)
        if str(lc.get("escalation") or "") == ESCALATION_WEB and not web_cited:
            _queue_missing_web(evidence, lc, review_queue=_queue)
        named_for_check: list[dict[str, Any]] = []
        if vol_rate:
            sentence += ": " + vol_rate
        else:
            same_bits: list[str] = []
            opp_bits: list[str] = []
            for d in prose_drivers:
                d_label = str(d.get("label") or "").strip()
                d_amt = _num(d.get("variance"))
                if not d_label or d_amt is None:
                    continue
                if is_placeholder_counterparty(d_label) or _PLACEHOLDER.match(d_label):
                    continue
                named_for_check.append({"label": d_label, "amount": d_amt})
                bit = d_label + " " + money_signed(d_amt)
                if (d_amt >= 0) == (variance >= 0):
                    same_bits.append(bit)
                else:
                    opp_bits.append(bit)
            why_bits, refs, finding_bits = _why_bits_for_line(
                lc,
                links_by_line=links_by_line,
                drivers=drivers,
                events=events,
                shared_said=shared_said,
                evidence=evidence,
                line_variance=variance,
            )
            # m2-g6: counterparty chips are not the Why when the family web is missing.
            if withhold_counterparty_why(
                escalation=str(lc.get("escalation") or ""),
                web_cited=web_cited,
            ):
                finding_bits = []
            # m1-g5: nest vendor findings in brackets under the lead same-direction driver.
            if finding_bits and same_bits:
                same_bits[0] = same_bits[0] + _bracket_findings(finding_bits)
                finding_bits = []
            if same_bits or opp_bits:
                if same_bits and opp_bits:
                    sentence += ", driven by " + _join(same_bits) + ", partly offset by " + _join(opp_bits)
                elif same_bits:
                    sentence += ", driven by " + _join(same_bits)
                else:
                    sentence += ", partly offset by " + _join(opp_bits)
            elif finding_bits:
                # Findings alone still use the driven-by pattern; vendors stay bracketed.
                sentence += ", driven by " + _bracket_findings(finding_bits).strip()
                finding_bits = []
            elif why_bits:
                sentence += ", driven by " + _join(why_bits)
            elif refs:
                sentence += " (" + refs[0] + ")"

            if abs(remainder) >= 1e-9:
                offsets = bool(ranked.get("remainder_offsets")) or (
                    named_for_check and (remainder > 0) != (variance > 0)
                )
                clause = other_accounts_prose(remainder, other_parts, offsets=offsets)
                if clause:
                    bare = (
                        clause[len("partly offset by ") :]
                        if clause.startswith("partly offset by ")
                        else clause
                    )
                    if offsets and opp_bits:
                        sentence += " and " + bare
                    elif offsets:
                        sentence += ", partly offset by " + bare
                    else:
                        sentence += (" and " if (same_bits or opp_bits) else ", driven by ") + bare

            # Orphan findings (offsets-only driver list) still publish in brackets.
            if finding_bits:
                sentence += _bracket_findings(finding_bits)

        if web_clause and web_clause not in sentence:
            sentence += " (" + web_clause + ")"

        # m2-g4 / F7: append loaded HC after volume×rate or dollar drivers.
        if hc_bit and hc_bit not in sentence:
            if vol_rate:
                sentence += "; " + hc_bit
            elif "driven by" in sentence or "partly offset by" in sentence:
                sentence += " (" + hc_bit + ")"
            else:
                sentence += ": " + hc_bit

        if "subscription" in raw_account.casefold() and comparison_kind in {"mom", "forecast"}:
            arr_bits = _arr_context_bits(evidence)
            history_ships = bool((evidence.get("customer_arr_history") or {}).get("ships"))
            waterfall_ships = bool((evidence.get("arr_waterfall") or {}).get("ships"))
            arr_ready = history_ships or waterfall_ships
            if arr_bits and arr_ready:
                # m2-g3: ARR/customer context on subscription when feeds ship.
                # ARR does not foot GAAP subscription $ — publish as context, not named drivers.
                why_bits, _refs, finding_bits = _why_bits_for_line(
                    lc,
                    links_by_line=links_by_line,
                    drivers=drivers,
                    events=events,
                    shared_said=shared_said,
                    evidence=evidence,
                    line_variance=variance,
                )
                held = what.rstrip(".")
                if finding_bits:
                    held += ", driven by " + _bracket_findings(finding_bits).strip()
                elif why_bits:
                    held += ", driven by " + _join(why_bits)
                for bit in arr_bits:
                    held += " " + str(bit).strip()
                blocks.append(held.rstrip(".") + ".")
                continue
            if arr_bits and not arr_ready:
                # Feeds not stamped — queue. Do not let a customer chip stand in for ARR.
                _queue(
                    "missing_feed",
                    str(lc.get("id") or ""),
                    label + ": ARR/customer feeds not attached — do not invent ARR (m2-g3)",
                    variance,
                )
                blocks.append(what)
                continue

        candidate = sentence.rstrip(".") + "."
        ok, missing = sentence_matches_record(
            candidate,
            change=variance,
            named=list(named_for_check),
            other_amount=remainder if named_drivers else 0.0,
            other_parts=other_parts if named_drivers and abs(remainder) >= 1e-9 else [],
            current=current if ending_bit else None,
        )
        missing = [m for m in missing if not m.startswith("extra amount ")]
        if missing:
            _queue(
                "sentence_tie",
                str(lc.get("id") or ""),
                label + ": Why omitted — " + ", ".join(missing),
                record_gap,
            )
            blocks.append(what)
        else:
            blocks.append(candidate)

    if str(operating.get("kind") or "") == "section":
        from app.services.commentary.operating_window import section_operating_clause

        story = section_operating_clause(operating, money)
        if story:
            blocks = [story]
    # m2-g7: same grouped meters on usage revenue and on cost of revenue.
    usage_stamp = evidence.get("product_usage") if isinstance(evidence.get("product_usage"), dict) else None
    section_id = str(evidence.get("section_id") or "").strip().lower()
    if usage_stamp is not None and section_id in {"revenue", "cogs"}:
        from app.services.commentary.product_usage import FEED_PRODUCT_USAGE, product_usage_clause

        side = "cogs" if section_id == "cogs" else "revenue"
        usage_bit = product_usage_clause(usage_stamp, side=side)
        wants_feed = section_id == "cogs" or _section_has_usage_line(line_changes)
        if usage_bit:
            blocks.append(usage_bit if usage_bit.endswith(".") else usage_bit + ".")
        elif wants_feed and usage_stamp.get("ships") and side == "cogs":
            review_queue.append(
                {
                    "kind": "missing_feed",
                    "line_change_id": "",
                    "feed_id": FEED_PRODUCT_USAGE,
                    "message": (
                        "Product usage has no unit cost. Do not spread an average across labor or compute."
                    ),
                    "amount": None,
                }
            )
        elif wants_feed and not usage_stamp.get("ships"):
            review_queue.append(
                {
                    "kind": "missing_feed",
                    "line_change_id": "",
                    "feed_id": FEED_PRODUCT_USAGE,
                    "message": (
                        "Product usage is not loaded. Do not invent seats, commit, overage, "
                        "or a compute or labor cost."
                    ),
                    "amount": None,
                }
            )

    package["review_queue"] = review_queue
    from app.services.commentary.review_queue import reporting_queue

    evidence["review_queue"] = review_queue
    actionable = reporting_queue(evidence)
    package["reporting_queue"] = actionable
    evidence["reporting_queue"] = actionable
    evidence["standard_package"] = package
    # Keep reviewer_flags in sync for callers that read that key.
    if isinstance(evidence.get("reviewer_flags"), list):
        evidence["reviewer_flags"] = list(evidence.get("reviewer_flags") or []) + [
            item
            for item in review_queue
            if item.get("kind") in {"tie_gap", "sentence_tie", "held_line", "integrity_continuity"}
        ]
    text = "\n".join(blocks).strip()
    return finalize_standard_prose(text)


def _section_has_usage_line(line_changes: list[dict[str, Any]]) -> bool:
    for lc in line_changes:
        label = str(lc.get("account") or "").casefold()
        if "subscription" in label or "usage" in label:
            return True
    return False


def _parent_named_lines(
    math_lines: list[dict[str, Any]],
    *,
    parent_var: float,
    effect_of=None,
) -> list[dict[str, Any]]:
    """Top same-direction children plus one offset — naming only, not the foot."""

    def _amt(lc: dict[str, Any]) -> float:
        if effect_of is not None:
            return float(effect_of(lc))
        return _num(lc.get("amount")) or 0.0

    same = [lc for lc in math_lines if (_amt(lc) >= 0) == (parent_var >= 0)]
    opp = [lc for lc in math_lines if (_amt(lc) >= 0) != (parent_var >= 0)]
    same.sort(key=lambda lc: abs(_amt(lc)), reverse=True)
    opp.sort(key=lambda lc: abs(_amt(lc)), reverse=True)
    return same[:2] + opp[:1]


def _parent_child_phrases(
    named_lines: list[dict[str, Any]],
    *,
    parent_var: float,
    evidence_lines: dict[str, dict[str, Any]],
    effect_of=None,
) -> list[str]:
    """Assemble parent phrases from each child's own records (case 32/34)."""
    phrases: list[str] = []
    for lc in named_lines:
        if effect_of is not None:
            amt = float(effect_of(lc))
        else:
            amt = _num(lc.get("amount")) or 0.0
        child = str(lc.get("account") or "")
        if lc.get("blocked") or lc.get("held"):
            prior = _num(lc.get("comparison_amount"))
            held = child + " accounts for " + money(abs(amt)) + " of the change and is held for review"
            if prior is not None and prior < 0:
                held += ": last month it was " + money(prior, signed=True)
            phrases.append(held)
            continue
        # Prefer child's own top same-direction driver when present.
        ev = evidence_lines.get(child) or {}
        named = list((ev.get("ranked") or {}).get("named") or ev.get("drivers") or [])
        top = None
        for d in named:
            dv = _num(d.get("variance"))
            if dv is None:
                continue
            if (dv >= 0) == (amt >= 0):
                top = d
                break
        if top and not is_placeholder_counterparty(str(top.get("label") or "")):
            phrases.append(
                child
                + " "
                + ("higher" if amt >= 0 else "lower")
                + " ("
                + money(abs(amt))
                + ", mostly "
                + str(top.get("label"))
                + " "
                + money(_num(top.get("variance")) or 0.0, signed=True)
                + ")"
            )
        else:
            phrases.append(child + " " + ("higher" if amt >= 0 else "lower") + " (" + money(abs(amt)) + ")")
    return phrases


def _bracket_findings(bits: list[str]) -> str:
    """m1-g5: named vendor/customer findings nest in brackets under the driver."""
    cleaned = [b.strip().rstrip(".") for b in bits if str(b or "").strip()]
    if not cleaned:
        return ""
    return " [" + "; ".join(cleaned) + "]"


def _why_bits_for_line(
    lc: dict[str, Any],
    *,
    links_by_line: dict[str, list[dict[str, Any]]],
    drivers: dict[str, Any],
    events: dict[str, Any],
    shared_said: set[str],
    evidence: dict[str, Any],
    line_variance: float,
) -> tuple[list[str], list[str], list[str]]:
    line_links = sorted(
        links_by_line.get(str(lc.get("id") or ""), []),
        key=lambda ln: abs(
            float(ln.get("share") or 0) if ln.get("share") is not None else abs(float(ln.get("amount") or 0))
        ),
        reverse=True,
    )
    # Case 27: lead with same-direction driver; offsets after.
    same: list[str] = []
    offsets: list[str] = []
    refs: list[str] = []
    # Vendor/customer findings (events) — published in brackets by the caller.
    findings: list[str] = []
    for link in line_links:
        drv_id = str(link.get("driver_id") or "")
        evt_id = str(link.get("event_id") or "")
        amt = _num(link.get("amount"))
        if drv_id and drv_id in drivers:
            drv = drivers[drv_id]
            name = str(drv.get("name") or "")
            if is_placeholder_counterparty(name) or _PLACEHOLDER.match(name):
                continue
            if str(drv.get("measure") or "") == MEASURE_ARR:
                continue
            if "bad debt" in name.casefold():
                continue
            key = name.casefold()
            if key in shared_said:
                refs.append("see " + name + " above")
                continue
            if amt is None:
                continue
            bit = name + (" rising " if amt >= 0 else " falling ") + money(abs(amt))
            if (amt >= 0) == (line_variance >= 0):
                same.append(bit)
            else:
                offsets.append(bit + " offsetting")
        elif evt_id and evt_id in events:
            if evidence.get("feed_gaps"):
                continue
            evt = events[evt_id]
            if evt.get("placeholder"):
                continue
            bucket = str(evt.get("bucket") or "")
            cust = strip_record_id_suffix(str(evt.get("counterparty") or evt.get("description") or ""))
            # Uncoded is an explicit Campfire bucket — state it. Never invent a payee.
            if cust.casefold() == UNCODED_COUNTERPARTY or evt.get("uncoded"):
                cust = UNCODED_COUNTERPARTY
            elif is_placeholder_counterparty(cust, bucket=bucket) or _PLACEHOLDER.match(cust):
                continue
            if amt is None:
                continue
            arr_bucket = bucket.casefold() in {
                "new business",
                "expansion",
                "churn",
                "contraction",
                "reactivation",
            }
            if arr_bucket:
                # Real customer counterparty + ARR class (tag/bucket), not a vendor txn chip.
                class_bit = bucket.strip()
                tag = str(evt.get("tag") or "").strip()
                if tag and tag.casefold() != class_bit.casefold():
                    class_bit = f"{class_bit}, {tag}" if class_bit else tag
                bit = cust + " " + money(abs(amt))
                if class_bit:
                    bit += f", {class_bit}"
            else:
                move = str(evt.get("move_label") or "").strip()
                if not move:
                    move = classify_txn_move(
                        prior_amount=_num(evt.get("prior_amount")),
                        current_amount=_num(evt.get("current_amount")),
                        entry_type=str(evt.get("entry_type") or ""),
                        event_kind=str(evt.get("event_kind") or ""),
                        amount=amt,
                    )
                bit = txn_comparison_bit(
                    {
                        "counterparty": cust,
                        "kind": move,
                        "amount": amt,
                        "tx_count": evt.get("tx_count"),
                        "prior_tx_count": evt.get("prior_tx_count"),
                        "tag": evt.get("tag") or "",
                    }
                )
            findings.append(bit)
    return same + offsets, refs, findings


def _is_finding_bracket(inner: str) -> bool:
    """True when bracket content is a named vendor/customer finding (m1-g5)."""
    text = (inner or "").strip()
    if not text or "?" in text:
        return False
    low = text.casefold()
    if "$" in text:
        return True
    return bool(re.search(r"\b(new|gone|up|down|credit|uncoded)\b", low))


def finalize_standard_prose(text: str) -> str:
    """Currency already formatted; fix others grammar; keep finding brackets, strip questions."""
    if not text:
        return ""

    def _bracket_repl(match: re.Match[str]) -> str:
        inner = match.group(1)
        return match.group(0) if _is_finding_bracket(inner) else ""

    cleaned = re.sub(r"\[([^\]]*)\]", _bracket_repl, text)
    cleaned = re.sub(r"\?\s*", "", cleaned)
    cleaned = re.sub(r"\band 1 others\b", "and 1 other", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\band (\d+) others at \$", r"and \1 others adding $", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\band 1 other at \$", "and 1 other adding $", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(
        r"\b(contraction|expansion|churn|reactivation|new business)\s+ARR\s+(\d+(?:\.\d+)?)\s+to\s+(\d+(?:\.\d+)?)",
        lambda m: (
            m.group(1).title()
            + " ARR fell to "
            + money(float(m.group(3)))
            + " from "
            + money(float(m.group(2)))
            if float(m.group(3)) < float(m.group(2))
            else m.group(1).title()
            + " ARR rose to "
            + money(float(m.group(3)))
            + " from "
            + money(float(m.group(2)))
        ),
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"partially offset the move", "offset part of the move", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    cleaned = re.sub(r"\s+\.", ".", cleaned)
    return cleaned.strip()


def _volume_rate_clause(facts: list[dict[str, Any]]) -> str:
    """Volume × rate when both count and rate facts are loaded (m2-g4 ops web)."""
    from app.services.commentary.operational_facts import is_count_fact, is_rate_fact

    count_fact = None
    rate_fact = None
    for fact in facts:
        label = str(fact.get("label") or "").casefold()
        if not label:
            continue
        if count_fact is None and is_count_fact(label):
            count_fact = fact
        if rate_fact is None and is_rate_fact(label):
            rate_fact = fact
    if not count_fact or not rate_fact:
        return ""
    cur_n = _num(count_fact.get("current"))
    base_n = _num(count_fact.get("base"))
    cur_r = _num(rate_fact.get("current"))
    base_r = _num(rate_fact.get("base"))
    if cur_n is None or cur_r is None:
        return ""
    count_label = str(count_fact.get("label") or "units")
    if base_n is not None and abs(base_n - cur_n) < 0.5:
        vol = "the same " + str(int(round(cur_n))) + " " + count_label
    elif base_n is not None:
        vol = str(int(round(base_n))) + " to " + str(int(round(cur_n))) + " " + count_label
    else:
        vol = str(int(round(cur_n))) + " " + count_label
    rate_label = str(rate_fact.get("label") or "average fee")
    if base_r is not None and cur_r is not None:
        if "unit cost" in rate_label.casefold() or "price" in rate_label.casefold():
            direction = "higher" if cur_r >= base_r else "lower"
            rate = (
                f"at a {direction} {rate_label} ("
                + money(cur_r)
                + ", "
                + ("up" if cur_r >= base_r else "down")
                + " from "
                + money(base_r)
                + ")"
            )
        elif cur_r >= base_r:
            rate = "at a higher average fee (" + money(cur_r) + ", up from " + money(base_r) + ")"
        else:
            rate = "at a lower average fee (" + money(cur_r) + ", down from " + money(base_r) + ")"
    else:
        rate = "at " + rate_label + " " + money(cur_r)
    return vol + ", " + rate


def _feed_queued(evidence: dict[str, Any], line_id: str) -> bool:
    if not line_id:
        return False
    items = list(evidence.get("missing_feed_queue") or []) + list(evidence.get("review_queue") or [])
    return any(
        isinstance(item, dict)
        and str(item.get("line_change_id") or "") == line_id
        and str(item.get("kind") or "") == "missing_feed"
        for item in items
    )


def _queue_missing_web(evidence: dict[str, Any], lc: dict[str, Any], *, review_queue) -> None:
    """Queue when a family line neither cites a web nor already has a missing-feed item."""
    line_id = str(lc.get("id") or "")
    if _feed_queued(evidence, line_id):
        return
    label = str(lc.get("account") or "line")
    amount = _num(lc.get("amount"))
    review_queue(
        "missing_feed",
        line_id,
        label + ": evidence web is not citeable. Do not invent the cause.",
        amount,
    )


def _web_cited(
    lc: dict[str, Any],
    ev_line: dict[str, Any],
    *,
    vol_rate: str,
    hc_bit: str,
    evidence: dict[str, Any],
) -> bool:
    """True when this sentence already carries the family's evidence web."""
    if vol_rate or hc_bit:
        return True
    pools = list(ev_line.get("drivers") or [])
    pools.extend(list((ev_line.get("ranked") or {}).get("named") or []))
    if any(str(d.get("measure") or "") == MEASURE_LABOR_BRIDGE for d in pools):
        return True
    account = str(lc.get("account") or "")
    if "subscription" in account.casefold():
        history = evidence.get("customer_arr_history")
        waterfall = evidence.get("arr_waterfall")
        if (isinstance(history, dict) and history.get("ships")) or (
            isinstance(waterfall, dict) and waterfall.get("ships")
        ):
            return True
    return False


def _arr_context_bits(evidence: dict[str, Any]) -> list[str]:
    bits: list[str] = []
    by_bucket: dict[str, list[dict[str, Any]]] = {}
    for raw in evidence.get("events") or []:
        bucket = str(raw.get("bucket") or "").strip()
        customer = strip_record_id_suffix(str(raw.get("customer") or "").strip())
        amount = _num(raw.get("amount"))
        if not bucket or not customer or amount is None:
            continue
        if is_placeholder_counterparty(customer):
            continue
        by_bucket.setdefault(bucket, []).append({**raw, "customer": customer})
    order = ["new business", "expansion", "churn", "contraction", "reactivation"]
    for bucket in order:
        rows = next((v for k, v in by_bucket.items() if k.casefold() == bucket), [])
        if not rows:
            continue
        rows = sorted(rows, key=lambda r: abs(_num(r.get("amount")) or 0), reverse=True)
        lead = rows[0]
        lead_amt = _num(lead.get("amount")) or 0.0
        lead_name = str(lead.get("customer") or "")
        others = rows[1:]
        others_amt = sum(abs(_num(r.get("amount")) or 0.0) for r in others)
        title = bucket.title()
        verb = churn_change_verb(bucket, lead_amt)
        if verb == "of":
            bit = title + " included " + lead_name + " (" + money(-abs(lead_amt), signed=True) + ")"
        elif verb == "adding":
            bit = title + " included " + lead_name + " adding " + money(abs(lead_amt))
        else:
            bit = title + " included " + lead_name + " reducing " + money(abs(lead_amt))
        if others:
            # Others follow the bucket's change sense.
            if bucket.casefold() in {"churn", "contraction"}:
                bit += ", and " + str(len(others)) + (" other" if len(others) == 1 else " others")
                bit += " (" + money(-others_amt, signed=True) + ")"
            else:
                bit += ", " + others_phrase(len(others), others_amt, as_change=True)
        bit += "."
        bits.append(bit)
    return bits


def _dir(variance: float) -> str:
    return "increased" if variance >= 0 else "decreased"


def _join(parts: list[str]) -> str:
    cleaned = [p for p in parts if p]
    if not cleaned:
        return ""
    if len(cleaned) == 1:
        return cleaned[0]
    if len(cleaned) == 2:
        return cleaned[0] + " and " + cleaned[1]
    return ", ".join(cleaned[:-1]) + ", and " + cleaned[-1]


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
