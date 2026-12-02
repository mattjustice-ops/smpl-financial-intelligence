"""Top-down section prose from StandardPackage records (never invents Level-5 causes)."""

from __future__ import annotations

import re
from typing import Any

from app.services.commentary.standard_package import is_placeholder_counterparty
from app.services.commentary.why_rank import MEASURE_ARR, MEASURE_VARIANCE_DOLLARS


def money(amount: float, *, signed: bool = False) -> str:
    """Currency for board prose: $1.32M / $462.64k / $42."""
    sign = "-" if amount < 0 and signed else ""
    abs_amt = abs(amount)
    if abs_amt >= 1_000_000:
        body = f"${abs_amt / 1_000_000:.2f}m"
    elif abs_amt >= 1_000:
        body = f"${abs_amt / 1_000:.2f}k"
    else:
        body = f"${abs_amt:.2f}" if abs_amt < 100 else f"${abs_amt:.0f}"
    return f"{sign}{body}" if signed and amount < 0 else body


def others_phrase(count: int, amount: float, *, as_change: bool = True) -> str:
    """Singular/plural + change wording (never bare 'at')."""
    noun = "other" if count == 1 else "others"
    if as_change:
        verb = "adding" if amount >= 0 else "reducing"
        return f"and {count} {noun} {verb} {money(abs(amount))}"
    return f"and {count} {noun} totaling {money(abs(amount))}"


def write_standard_paragraph(evidence: dict[str, Any]) -> str:
    """Section lede → linked stories → relevant detail; skip blocked/immaterial lines."""
    package = evidence.get("standard_package") or {}
    if not package:
        return ""
    line_changes = list(package.get("line_changes") or [])
    drivers = {d["id"]: d for d in package.get("drivers") or [] if d.get("id")}
    events = {e["id"]: e for e in package.get("events") or [] if e.get("id")}
    links = list(package.get("links") or [])
    questions = list(package.get("owner_questions") or [])
    shared = (package.get("settings") or {}).get("shared_drivers") or {}
    parent = evidence.get("parent") or {}
    section_id = str(evidence.get("section_id") or "")
    comparison_kind = str(evidence.get("comparison_kind") or "")

    by_line = {lc["id"]: lc for lc in line_changes if lc.get("id")}
    links_by_line: dict[str, list[dict[str, Any]]] = {}
    for link in links:
        lid = str(link.get("line_change_id") or "")
        if not lid:
            continue
        links_by_line.setdefault(lid, []).append(link)

    questions_by_line: dict[str, list[dict[str, Any]]] = {}
    for q in questions:
        questions_by_line.setdefault(str(q.get("line_change_id") or ""), []).append(q)

    # Shared compensation (etc.): one top sentence, then references.
    shared_said: set[str] = set()
    blocks: list[str] = []
    for key, rows in shared.items():
        if len(rows) < 2:
            continue
        total = sum(float(r.get("amount") or 0) for r in rows)
        # Rank by |amount|
        ranked_rows = sorted(rows, key=lambda r: abs(float(r.get("amount") or 0)), reverse=True)
        leaders = []
        for row in ranked_rows[:2]:
            lc = by_line.get(str(row.get("line_change_id") or ""))
            if not lc:
                continue
            leaders.append(f"{lc.get('account')} ({money(float(row.get('amount') or 0), signed=True)})")
        display = key.title() if key.islower() else key
        # Prefer canonical casing from a driver name.
        for d in drivers.values():
            if str(d.get("name") or "").casefold() == key:
                display = str(d.get("name"))
                break
        direction = "fell" if total < 0 else "rose"
        n_depts = len(rows)
        sentence = (
            f"{display} {direction} {money(abs(total))} across {n_depts} departments"
        )
        if leaders:
            sentence += ", led by " + " and ".join(leaders)
        # Owner question for shared story.
        qtext = ""
        for q in questions:
            if display.casefold() in str(q.get("question") or "").casefold() or "payroll" in str(
                q.get("question") or ""
            ).casefold():
                qtext = str(q.get("question") or "")
                break
        if not qtext:
            qtext = (
                f"What happened last month for {display}: a third payroll, "
                "or a bonus or commission accrual?"
            )
        sentence += f". [{qtext}]"
        blocks.append(sentence)
        shared_said.add(key)

    # Parent lede (top-down): largest relevant children only.
    parent_label = str(parent.get("label") or "").strip()
    parent_var = _num(parent.get("variance"))
    parent_cur = _num(parent.get("current"))
    relevant_lines = [
        lc
        for lc in line_changes
        if lc.get("relevant") and not lc.get("blocked") and _num(lc.get("amount")) is not None
    ]
    relevant_lines.sort(key=lambda lc: abs(_num(lc.get("amount")) or 0), reverse=True)

    if parent_label and parent_var is not None and (
        len(relevant_lines) >= 2
        or (len(relevant_lines) == 1 and str(relevant_lines[0].get("account") or "").casefold() != parent_label.casefold())
    ):
        direction = _dir(parent_var, comparison_kind=comparison_kind, section_id=section_id, label=parent_label)
        lede = f"{parent_label} {direction} {money(abs(parent_var))}"
        if parent_cur is not None and direction in {"increased", "decreased"}:
            lede += f" to {money(parent_cur)}"
        # One or two largest drivers/children by share.
        phrases: list[str] = []
        for lc in relevant_lines[:2]:
            amt = _num(lc.get("amount")) or 0.0
            child = str(lc.get("account") or "")
            phrases.append(f"{child} {'higher' if amt >= 0 else 'lower'} ({money(abs(amt))})")
        if phrases:
            lede += ", with " + _join(phrases)
        blocks.append(lede + ".")

    # Per-line detail (relevant only); reference shared drivers.
    line_by_account = {str(lc.get("account") or ""): lc for lc in line_changes}
    evidence_lines = {str(l.get("label") or ""): l for l in evidence.get("lines") or []}

    for lc in relevant_lines:
        label = str(lc.get("account") or "")
        variance = _num(lc.get("amount"))
        current = _num(lc.get("current"))
        if variance is None:
            continue
        direction = _dir(variance, comparison_kind=comparison_kind, section_id=section_id, label=label)
        sentence = f"{label} {direction} {money(abs(variance))}"
        if current is not None and direction in {"increased", "decreased"}:
            sentence += f" to {money(current)}"

        ev_line = evidence_lines.get(label) or {}
        # Volume × rate facts (case 10).
        vol_rate = _volume_rate_clause(ev_line.get("facts") or [])
        if vol_rate:
            sentence += ": " + vol_rate
        else:
            # Drivers for this line, ordered by share; skip shared already said / placeholders / ARR remainder.
            line_links = sorted(
                links_by_line.get(str(lc.get("id") or ""), []),
                key=lambda ln: abs(float(ln.get("share") or 0) if ln.get("share") is not None else abs(float(ln.get("amount") or 0))),
                reverse=True,
            )
            why_bits: list[str] = []
            refs: list[str] = []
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
                        continue  # ARR never as remainder-reducing Why
                    key = name.casefold()
                    if key in shared_said:
                        refs.append(f"see {name} above")
                        continue
                    if amt is None:
                        continue
                    verb = "rising" if amt >= 0 else "falling"
                    why_bits.append(f"{name} {verb} {money(abs(amt))}")
                elif evt_id and evt_id in events:
                    # Soft feed gaps: omit flux grain (same as legacy suppress_feed_grain).
                    if evidence.get("feed_gaps"):
                        continue
                    evt = events[evt_id]
                    if evt.get("placeholder"):
                        continue
                    # ARR context events: attach as context later, not as Why that foots.
                    bucket = str(evt.get("bucket") or "")
                    if bucket.casefold() in {
                        "new business",
                        "expansion",
                        "churn",
                        "contraction",
                        "reactivation",
                    }:
                        continue
                    cust = str(evt.get("counterparty") or evt.get("description") or "")
                    if is_placeholder_counterparty(cust, bucket=bucket) or _PLACEHOLDER.match(cust):
                        continue
                    if amt is None:
                        continue
                    verb = "up" if amt >= 0 else "down"
                    why_bits.append(f"{cust} {verb} {money(abs(amt))}")
            if why_bits:
                sentence += ", with " + _join(why_bits)
            elif refs:
                sentence += " (" + refs[0] + ")"

            # Same-measure remainder (ties): keep legacy other-accounts wording.
            other = _num(ev_line.get("other_accounts"))
            ranked = ev_line.get("ranked") or {}
            materiality = _num(ev_line.get("materiality")) or _num(evidence.get("materiality")) or 10000.0
            omit = bool(ranked.get("omit_remainder_in_prose"))
            if other is not None and abs(other) >= materiality and not omit and not ranked.get("low_coverage"):
                money_amt = money(abs(other))
                if ranked.get("remainder_offsets"):
                    sentence += f", partly offset by {money_amt} in other accounts"
                elif why_bits:
                    sentence += f", with {money_amt} in other accounts"
                else:
                    sentence += f", with {money_amt} in other accounts"

        # ARR context (case 8): name as context after What, never as explanation that closes remainder.
        if "subscription" in label.casefold():
            arr_bits = _arr_context_bits(evidence, events)
            if arr_bits:
                sentence += ". " + " ".join(arr_bits)

        # Owner questions for this line (one).
        qs = questions_by_line.get(str(lc.get("id") or ""), [])
        # Prefer ARR / why questions over recurrence for the board sentence.
        board_q = None
        for q in qs:
            qid = str(q.get("id") or "")
            if qid.startswith("oq_arr_") or qid.startswith("oq_why_") or qid.startswith("oq_what_"):
                board_q = q
                break
        if board_q is None and qs:
            board_q = qs[0]
        if board_q and str(board_q.get("status") or "open") == "open":
            # Trailing period required so separate_lines keeps department sentences apart.
            sentence = sentence.rstrip(".") + ". [" + str(board_q.get("question") or "").rstrip(".") + "]."
        else:
            sentence = sentence.rstrip(".") + "."
        blocks.append(sentence)

    # Format / grammar cleanup on the whole paragraph.
    text = "\n".join(blocks).strip()
    return finalize_standard_prose(text)


_PLACEHOLDER = re.compile(
    r"^Vendor\s+(Engineering|Product|Sales|Marketing|Support|Finance|Customer\s+Success|R&D|G&A)\s*$",
    re.IGNORECASE,
)


def finalize_standard_prose(text: str) -> str:
    """Currency already formatted; fix others grammar and ban 'at $' for change clauses."""
    if not text:
        return ""
    cleaned = re.sub(r"\band 1 others\b", "and 1 other", text, flags=re.IGNORECASE)
    cleaned = re.sub(r"\band (\d+) others at \$", r"and \1 others adding $", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\band 1 other at \$", "and 1 other adding $", cleaned, flags=re.IGNORECASE)
    # Bare ARR ranges like "contraction ARR 574071 to 236121"
    cleaned = re.sub(
        r"\b(contraction|expansion|churn|reactivation|new business)\s+ARR\s+(\d+(?:\.\d+)?)\s+to\s+(\d+(?:\.\d+)?)",
        lambda m: (
            f"{m.group(1).title()} ARR fell to {money(float(m.group(3)))} from {money(float(m.group(2)))}"
            if float(m.group(3)) < float(m.group(2))
            else f"{m.group(1).title()} ARR rose to {money(float(m.group(3)))} from {money(float(m.group(2)))}"
        ),
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"partially offset the move", "offset part of the move", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    return cleaned.strip()


def _volume_rate_clause(facts: list[dict[str, Any]]) -> str:
    count_fact = None
    rate_fact = None
    for fact in facts:
        label = str(fact.get("label") or "").casefold()
        if not label:
            continue
        if count_fact is None and (
            label in {"implementations", "customers", "users"}
            or ("implementation" in label and "fee" not in label and "average" not in label)
        ):
            count_fact = fact
        if rate_fact is None and ("average" in label or "fee" in label or "rate" in label):
            rate_fact = fact
    if not count_fact or not rate_fact:
        return ""
    cur_n = _num(count_fact.get("current"))
    base_n = _num(count_fact.get("base"))
    cur_r = _num(rate_fact.get("current"))
    base_r = _num(rate_fact.get("base"))
    if cur_n is None or cur_r is None:
        return ""
    if base_n is not None and abs(base_n - cur_n) < 0.5:
        vol = f"the same {int(round(cur_n))} {str(count_fact.get('label') or 'units')}"
    elif base_n is not None:
        vol = f"{int(round(base_n))} to {int(round(cur_n))} {str(count_fact.get('label') or 'units')}"
    else:
        vol = f"{int(round(cur_n))} {str(count_fact.get('label') or 'units')}"
    rate_label = str(rate_fact.get("label") or "average fee")
    if base_r is not None and cur_r is not None:
        cmp = "up from" if cur_r >= base_r else "down from"
        rate = f"at a higher average fee ({money(cur_r)}, {cmp} {money(base_r)})" if cur_r >= base_r else (
            f"at a lower average fee ({money(cur_r)}, {cmp} {money(base_r)})"
        )
        if "higher" not in rate and cur_r >= (base_r or 0):
            rate = f"at a higher average fee ({money(cur_r)}, up from {money(base_r)})"
        elif cur_r < (base_r or 0):
            rate = f"at a lower average fee ({money(cur_r)}, down from {money(base_r)})"
    else:
        rate = f"at {rate_label} {money(cur_r)}"
    return f"{vol}, {rate}"


def _arr_context_bits(evidence: dict[str, Any], events: dict[str, Any]) -> list[str]:
    bits: list[str] = []
    # Prefer evidence events (raw) for bucket grouping.
    by_bucket: dict[str, list[dict[str, Any]]] = {}
    for raw in evidence.get("events") or []:
        bucket = str(raw.get("bucket") or "").strip()
        customer = str(raw.get("customer") or "").strip()
        amount = _num(raw.get("amount"))
        if not bucket or not customer or amount is None:
            continue
        if is_placeholder_counterparty(customer):
            continue
        by_bucket.setdefault(bucket, []).append(raw)
    order = ["new business", "expansion", "churn", "contraction", "reactivation"]
    for bucket in order:
        rows = by_bucket.get(bucket) or by_bucket.get(bucket.title()) or []
        if not rows:
            # case-insensitive key hunt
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
        bit = f"{title} included {lead_name} adding {money(abs(lead_amt))}"
        if others:
            bit += f", {others_phrase(len(others), others_amt, as_change=True)}"
        bit += "."
        bits.append(bit)
    # Run-rate compare from owner question / driver if present.
    for q in evidence.get("owner_questions") or []:
        if str(q.get("id") or "").startswith("oq_arr_"):
            # Already appended on the line via question bracket; also surface run-rate in context.
            break
    return bits


def _dir(variance: float, *, comparison_kind: str, section_id: str, label: str) -> str:
    del comparison_kind, section_id, label
    return "increased" if variance >= 0 else "decreased"


def _join(parts: list[str]) -> str:
    cleaned = [p for p in parts if p]
    if not cleaned:
        return ""
    if len(cleaned) == 1:
        return cleaned[0]
    if len(cleaned) == 2:
        return f"{cleaned[0]} and {cleaned[1]}"
    return ", ".join(cleaned[:-1]) + f", and {cleaned[-1]}"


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
