"""Top-down section prose from StandardPackage (never invents Level-5 causes).

Board prose never contains questions, brackets, or placeholders — those live
only on the review queue.
"""

from __future__ import annotations

import re
from typing import Any

from app.services.commentary.standard_checks import (
    churn_change_verb,
    strip_record_id_suffix,
)
from app.services.commentary.standard_package import is_placeholder_counterparty
from app.services.commentary.why_rank import MEASURE_ARR


def money(amount: float, *, signed: bool = False) -> str:
    """Currency for board prose: $1.32M / $462.64k / $42."""
    sign = "-" if amount < 0 and signed else ""
    abs_amt = abs(amount)
    if abs_amt >= 1_000_000:
        body = "$" + "{:.2f}".format(abs_amt / 1_000_000) + "m"
    elif abs_amt >= 1_000:
        body = "$" + "{:.2f}".format(abs_amt / 1_000) + "k"
    else:
        body = "$" + ("{:.2f}".format(abs_amt) if abs_amt < 100 else "{:.0f}".format(abs_amt))
    return sign + body if signed and amount < 0 else body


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
    """Named remainder as a real sum, listing the accounts inside it.

    Returns None when the sum is zero (to the dollar). Never computes
    amount as variance − named — callers must pass the sum of unnamed parts.
    """
    if abs(amount) < 1:
        return None
    labels: list[str] = []
    seen: set[str] = set()
    ordered = sorted(
        list(parts or []),
        key=lambda p: (-abs(_num(p.get("variance")) or 0.0), str(p.get("label") or "")),
    )
    for part in ordered:
        label = str(part.get("label") or "").strip()
        if not label:
            continue
        key = label.casefold()
        if key in seen:
            continue
        part_amt = _num(part.get("variance"))
        if part_amt is not None and abs(part_amt) < 1e-9:
            continue
        seen.add(key)
        labels.append(label)
    from_bit = (" from " + _join(labels)) if labels else ""
    money_amt = money(abs(amount))
    if offsets:
        return "partly offset by " + money_amt + " in other accounts" + from_bit
    return money_amt + " in other accounts" + from_bit


_PLACEHOLDER = re.compile(
    r"^Vendor\s+(Engineering|Product|Sales|Marketing|Support|Finance|Customer\s+Success|R&D|G&A)\s*$",
    re.IGNORECASE,
)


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
    section_id = str(evidence.get("section_id") or "")
    comparison_kind = str(evidence.get("comparison_kind") or "")

    by_line = {lc["id"]: lc for lc in line_changes if lc.get("id")}
    links_by_line: dict[str, list[dict[str, Any]]] = {}
    for link in links:
        lid = str(link.get("line_change_id") or "")
        if lid:
            links_by_line.setdefault(lid, []).append(link)

    evidence_lines = {str(l.get("label") or ""): l for l in evidence.get("lines") or []}

    parent_label = str(parent.get("label") or "").strip()
    parent_var = _num(parent.get("variance"))
    parent_cur = _num(parent.get("current"))

    # Every child with an amount stays in parent foot math (incl. immaterial / held).
    all_amount_lines = [
        lc
        for lc in line_changes
        if _num(lc.get("amount")) is not None
        and abs(_num(lc.get("amount")) or 0) >= 1e-9
        and str(lc.get("account") or "").casefold() != parent_label.casefold()
    ]
    all_amount_lines.sort(key=lambda lc: abs(_num(lc.get("amount")) or 0), reverse=True)

    # Naming selection: materiality/share decides which children are named in the
    # parent sentence. Held/blocked always stay. Tiny relevant-for-detail lines
    # (story link only) move into other accounts — math still includes them.
    materiality = _num(evidence.get("materiality")) or 10000.0
    settings = (package.get("settings") or {}) if isinstance(package, dict) else {}
    line_share = float(settings.get("line_share_of_parent") or 0.10)

    def _abs_amount(lc: dict[str, Any]) -> float:
        ev = evidence_lines.get(str(lc.get("account") or "")) or {}
        contrib = _num(ev.get("contribution"))
        if contrib is not None:
            return abs(contrib)
        return abs(_num(lc.get("amount")) or 0.0)

    def _worthy_of_parent_name(lc: dict[str, Any]) -> bool:
        if lc.get("blocked") or lc.get("held"):
            return True
        amt = _abs_amount(lc)
        if parent_var is not None and abs(parent_var) >= 1:
            return amt >= abs(parent_var) * line_share or amt >= materiality
        return amt >= materiality

    math_lines = [lc for lc in all_amount_lines if _worthy_of_parent_name(lc)]
    math_lines.sort(key=lambda lc: _abs_amount(lc), reverse=True)

    # Board detail: relevant and not held/blocked.
    detail_lines = [
        lc
        for lc in line_changes
        if lc.get("relevant") and not lc.get("blocked") and not lc.get("held") and _num(lc.get("amount")) is not None
    ]
    detail_lines.sort(key=lambda lc: abs(_num(lc.get("amount")) or 0), reverse=True)

    blocks: list[str] = []
    shared_said: set[str] = set()
    review_queue = list(package.get("review_queue") or [])

    # Parent lede first (top-down), built from child records.
    if parent_label and parent_var is not None and len(all_amount_lines) >= 1:
        if not (
            len(math_lines) == 1
            and str(math_lines[0].get("account") or "").casefold() == parent_label.casefold()
            and len(all_amount_lines) == 1
        ):
            def _effect(lc: dict[str, Any]) -> float:
                """Child effect on parent: contribution when present, else variance."""
                ev = evidence_lines.get(str(lc.get("account") or "")) or {}
                contrib = _num(ev.get("contribution"))
                if contrib is not None:
                    return contrib
                return _num(lc.get("amount")) or 0.0

            named_lcs = _parent_named_lines(math_lines, parent_var=parent_var, effect_of=_effect)
            named_ids = {str(lc.get("id") or "") for lc in named_lcs}
            unnamed_lcs = [lc for lc in all_amount_lines if str(lc.get("id") or "") not in named_ids]
            named_sum = sum(_effect(lc) for lc in named_lcs)
            other_amt = sum(_effect(lc) for lc in unnamed_lcs)
            claimed = named_sum + other_amt
            parent_gap = parent_var - claimed
            if abs(parent_gap) >= 1:
                # Don't publish: named + other_accounts must equal the line exactly.
                neither = [
                    str(lc.get("account") or "")
                    for lc in all_amount_lines
                    if str(lc.get("id") or "") not in named_ids
                    and lc not in unnamed_lcs
                ]
                review_queue.append(
                    {
                        "kind": "tie_gap",
                        "line_change_id": "",
                        "message": (
                            parent_label
                            + ": named amounts plus other accounts miss the line by "
                            + money(abs(parent_gap))
                            + (
                                "; accounts in neither list: " + ", ".join(neither)
                                if neither
                                else "; children do not foot to the parent"
                            )
                        ),
                        "amount": parent_gap,
                    }
                )
            else:
                direction = _dir(parent_var)
                lede = parent_label + " " + direction + " " + money(abs(parent_var))
                if parent_cur is not None and direction in {"increased", "decreased"}:
                    lede += " to " + money(parent_cur)
                phrases = _parent_child_phrases(
                    named_lcs,
                    parent_var=parent_var,
                    evidence_lines=evidence_lines,
                    effect_of=_effect,
                )
                if phrases:
                    lede += ", with " + _join(phrases)
                other_parts = []
                for lc in unnamed_lcs:
                    child = str(lc.get("account") or "").strip()
                    if not child:
                        continue
                    acct = str(lc.get("account_number") or "").strip()
                    if acct and acct not in child:
                        child = acct + " " + child
                    other_parts.append({"label": child, "variance": _effect(lc)})
                offsets = bool(other_amt and named_lcs and (other_amt > 0) != (parent_var > 0))
                clause = other_accounts_prose(other_amt, other_parts, offsets=offsets)
                if clause:
                    if offsets:
                        lede += ", " + clause
                    else:
                        lede += ", with " + clause
                blocks.append(lede + ".")

    # Shared driver/event once — same-direction leaders only (case 29).
    for key, rows in shared.items():
        if len(rows) < 2:
            continue
        total = sum(float(r.get("amount") or 0) for r in rows)
        same_dir = [
            r for r in rows if (_num(r.get("amount")) or 0) == 0 or ((_num(r.get("amount")) or 0) >= 0) == (total >= 0)
        ]
        same_dir = [r for r in same_dir if abs(_num(r.get("amount")) or 0) >= 1]
        same_dir.sort(key=lambda r: abs(_num(r.get("amount")) or 0), reverse=True)
        leaders = []
        for row in same_dir[:2]:
            lc = by_line.get(str(row.get("line_change_id") or ""))
            if not lc:
                continue
            leaders.append(str(lc.get("account")) + " (" + money(float(row.get("amount") or 0), signed=True) + ")")
        display = key.title() if key.islower() else key
        for d in drivers.values():
            if str(d.get("name") or "").casefold() == key:
                display = str(d.get("name"))
                break
        direction = "fell" if total < 0 else "rose"
        sentence = display + " " + direction + " " + money(abs(total)) + " across " + str(len(rows)) + " departments"
        if leaders:
            sentence += ", led by " + " and ".join(leaders)
        # Offsets that move against the total.
        offsets = [
            r for r in rows if abs(_num(r.get("amount")) or 0) >= 1 and ((_num(r.get("amount")) or 0) >= 0) != (total >= 0)
        ]
        if offsets:
            offsets.sort(key=lambda r: abs(_num(r.get("amount")) or 0), reverse=True)
            off_bits = []
            for row in offsets[:2]:
                lc = by_line.get(str(row.get("line_change_id") or ""))
                if lc:
                    off_bits.append(
                        str(lc.get("account")) + " (" + money(float(row.get("amount") or 0), signed=True) + ")"
                    )
            if off_bits:
                sentence += ", offset by " + " and ".join(off_bits)
        blocks.append(sentence + ".")
        shared_said.add(key)

    for lc in detail_lines:
        label = str(lc.get("account") or "")
        variance = _num(lc.get("amount"))
        current = _num(lc.get("current"))
        if variance is None:
            continue
        # Company-level items (bad debt) never netted inside a department paragraph.
        if "bad debt" in label.casefold():
            continue
        ev_line = evidence_lines.get(label) or {}
        ranked = ev_line.get("ranked") or {}
        tie_gap = ranked.get("tie_gap")
        if tie_gap is not None and abs(float(tie_gap)) >= 1:
            # Sentence does not publish when named + other_accounts ≠ change.
            named_labels = {
                str(d.get("label") or "").strip()
                for d in (ranked.get("named") or [])
                if str(d.get("label") or "").strip()
            }
            unnamed_labels = {
                str(p.get("label") or "").strip()
                for p in (ev_line.get("other_accounts_parts") or ranked.get("unnamed") or [])
                if str(p.get("label") or "").strip()
            }
            line_labels = {
                str(d.get("label") or "").strip()
                for d in (ev_line.get("drivers") or [])
                if str(d.get("label") or "").strip()
            }
            neither = sorted(lab for lab in line_labels if lab not in named_labels and lab not in unnamed_labels)
            review_queue.append(
                {
                    "kind": "tie_gap",
                    "line_change_id": str(lc.get("id") or ""),
                    "message": (
                        label
                        + ": named amounts plus other accounts miss the line by "
                        + money(abs(float(tie_gap)))
                        + (
                            "; accounts in neither list: " + ", ".join(neither)
                            if neither
                            else "; no account in the line covers this gap"
                        )
                    ),
                    "amount": float(tie_gap),
                }
            )
            continue

        direction = _dir(variance)
        sentence = label + " " + direction + " " + money(abs(variance))
        if current is not None and direction in {"increased", "decreased"}:
            sentence += " to " + money(current)

        vol_rate = _volume_rate_clause(ev_line.get("facts") or [])
        if vol_rate:
            sentence += ": " + vol_rate
        else:
            why_bits, refs = _why_bits_for_line(
                lc,
                links_by_line=links_by_line,
                drivers=drivers,
                events=events,
                shared_said=shared_said,
                evidence=evidence,
                line_variance=variance,
            )
            if why_bits:
                sentence += ", with " + _join(why_bits)
            elif refs:
                sentence += " (" + refs[0] + ")"

            other = _num(ev_line.get("other_accounts"))
            omit = bool(ranked.get("omit_remainder_in_prose"))
            # State whenever non-zero (materiality changes words, not math).
            if other is not None and abs(other) >= 1 and not omit:
                parts = list(ev_line.get("other_accounts_parts") or ranked.get("unnamed") or [])
                offsets = bool(ranked.get("remainder_offsets"))
                clause = other_accounts_prose(other, parts, offsets=offsets)
                if clause:
                    if offsets:
                        sentence += ", " + clause
                    else:
                        sentence += ", with " + clause

        if "subscription" in label.casefold():
            arr_bits = _arr_context_bits(evidence)
            if arr_bits:
                sentence += ". " + " ".join(arr_bits)

        blocks.append(sentence.rstrip(".") + ".")

    if review_queue:
        package["review_queue"] = review_queue
        evidence["standard_package"] = package

    text = "\n".join(blocks).strip()
    return finalize_standard_prose(text)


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


def _why_bits_for_line(
    lc: dict[str, Any],
    *,
    links_by_line: dict[str, list[dict[str, Any]]],
    drivers: dict[str, Any],
    events: dict[str, Any],
    shared_said: set[str],
    evidence: dict[str, Any],
    line_variance: float,
) -> tuple[list[str], list[str]]:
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
            if bucket.casefold() in {"new business", "expansion", "churn", "contraction", "reactivation"}:
                continue
            cust = strip_record_id_suffix(str(evt.get("counterparty") or evt.get("description") or ""))
            if is_placeholder_counterparty(cust, bucket=bucket) or _PLACEHOLDER.match(cust):
                continue
            if amt is None:
                continue
            bit = cust + (" up " if amt >= 0 else " down ") + money(abs(amt))
            if (amt >= 0) == (line_variance >= 0):
                same.append(bit)
            else:
                offsets.append(bit + " offsetting")
    return same + offsets, refs


def finalize_standard_prose(text: str) -> str:
    """Currency already formatted; fix others grammar; strip any leaked brackets/questions."""
    if not text:
        return ""
    cleaned = re.sub(r"\[[^\]]*\]", "", text)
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
        vol = "the same " + str(int(round(cur_n))) + " " + str(count_fact.get("label") or "units")
    elif base_n is not None:
        vol = str(int(round(base_n))) + " to " + str(int(round(cur_n))) + " " + str(count_fact.get("label") or "units")
    else:
        vol = str(int(round(cur_n))) + " " + str(count_fact.get("label") or "units")
    if base_r is not None and cur_r is not None:
        if cur_r >= base_r:
            rate = "at a higher average fee (" + money(cur_r) + ", up from " + money(base_r) + ")"
        else:
            rate = "at a lower average fee (" + money(cur_r) + ", down from " + money(base_r) + ")"
    else:
        rate = "at " + str(rate_fact.get("label") or "average fee") + " " + money(cur_r)
    return vol + ", " + rate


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
