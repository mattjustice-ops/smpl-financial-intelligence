"""Executive discussion sections.

The board and the MD&A slides use these sentences. A slide does not write a second explanation.
"""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from app.services.commentary.net_new_arr_bridge import money as bridge_money
from app.services.commentary.net_new_arr_bridge import net_new_arr_bridge

_MONTHS = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)
_LABELS = {
    "sm": "Sales and marketing",
    "rd": "Research and development",
    "ga": "General and administrative",
    "sub_rev": "Subscription revenue",
    "rec_svc_rev": "Recurring services",
    "impl_rev": "Implementation and onboarding",
}
_READ = {
    "implementation and onboarding": "implementation",
    "research and development": "R&D",
    "general and administrative": "G&A",
}
_SLIDE = {
    "": "dash",
    "ARR and customers": "arr",
    "Retention": "arr",
    "Revenue": "pnl",
    "Spending and profit": "pnl",
    "Cash": "cash",
    "Go to market": "gtm",
    "Workforce": "people",
}


def _fixed(amount: Decimal, digits: int) -> str:
    quant = Decimal("1").scaleb(-digits)
    return f"{amount.quantize(quant, rounding=ROUND_HALF_UP):.{digits}f}"


def money_phrase(amount: float) -> str:
    """The discussion's dollar form: $7.40M, $96.11k, $13.09."""
    value = Decimal(str(amount))
    sign = "−" if value < 0 else ""
    absolute = abs(value)
    if absolute >= 1_000_000:
        body = "$" + _fixed(absolute / Decimal(1_000_000), 2) + "M"
    elif absolute >= 1000:
        body = "$" + _fixed(absolute / Decimal(1000), 2) + "k"
    else:
        body = "$" + _fixed(absolute, 2)
    return sign + body


def _num(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _line(lines: dict[str, Any], key: str) -> dict[str, float] | None:
    raw = lines.get(key)
    if not isinstance(raw, dict):
        return None
    current = _num(raw.get("current"))
    if current is None:
        return None
    prior = _num(raw.get("comparison"))
    variance = _num(raw.get("variance"))
    if variance is None and prior is not None:
        variance = current - prior
    out = {"current": current, "label": str(raw.get("label") or _LABELS.get(key, key))}
    if prior is not None:
        out["comparison"] = prior
    if variance is not None:
        out["variance"] = variance
    return out


def _at_point(label: str) -> str:
    text = str(label or "")
    if text.lower().startswith("the "):
        return f"in {text}"
    return f"at {text}"


def _pace_label(group: dict[str, Any]) -> str:
    """Name the parts that moved with the group. A part that moved the other way stays in its own sentence."""
    from app.services.commentary.net_new_arr_bridge import LABELS, join_labels

    change = float(group.get("change") or 0)
    moves = group.get("member_changes") or {}
    kept = []
    for key in group.get("members") or []:
        delta = float(moves.get(key) or 0)
        if abs(delta) >= 1000 and change and (delta > 0) != (change > 0):
            continue
        kept.append(LABELS[key])
    return join_labels(kept) if kept else str(group.get("label") or "")


def _percent(delta: float, prior: float) -> str:
    if prior <= 0 or not delta:
        return ""
    rate = abs(delta) / prior * 100
    if rate < 0.1 or rate >= 100:
        return ""
    if rate < 1:
        return " (" + _fixed(Decimal(str(rate)), 2) + "%)"
    return " (" + str(int(Decimal(str(rate)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))) + "%)"


def _read(label: str) -> str:
    text = label[:1].lower() + label[1:] if label[1:] == label[1:].lower() else label
    return _READ.get(text, text)


def _first_sentence(text: str) -> str:
    current = ""
    for index, mark in enumerate(text):
        current += mark
        if mark not in ".!?":
            continue
        next_char = text[index + 1] if index + 1 < len(text) else ""
        if next_char and not next_char.isspace():
            continue
        return current.strip()
    return text.strip()


def _sentences(text: str) -> list[str]:
    found: list[str] = []
    current = ""
    index = 0
    while index < len(text):
        current += text[index]
        mark = text[index]
        if mark in ".!?" and (index + 1 >= len(text) or text[index + 1].isspace()):
            if current.strip():
                found.append(current.strip())
            current = ""
            index += 1
            while index < len(text) and text[index].isspace():
                index += 1
            continue
        index += 1
    if current.strip():
        found.append(current.strip())
    return found


def _glue(head: str, tail: str) -> str:
    word = tail.split()[0].rstrip(".,;:")
    next_tail = tail if len(word) > 1 and word == word.upper() else tail[:1].lower() + tail[1:]
    return head.rstrip(".!?") + ", and " + next_tail


def _one_headline(parts: list[str]) -> str:
    heads = [_first_sentence(part) for part in parts if _first_sentence(part)]
    if not heads:
        return ""
    line = heads[0]
    for head in heads[1:]:
        line = _glue(line, head)
    return line


def _spending_headline(blocks: list[str]) -> str:
    opex = _first_sentence(blocks[0] if blocks else "")
    profit = _first_sentence(blocks[1] if len(blocks) > 1 else "")
    if not opex:
        return profit
    if not profit:
        return opex
    short = profit.split(",")[0].rstrip(".!?")
    return _glue(opex, short + ".")


def _overview(lead: str, headlines: list[str]) -> str:
    sentences = _sentences(lead)
    for bit in headlines:
        if bit and len(sentences) < 8:
            sentences.append(bit)
    return " ".join(sentences[:8])


def _largely(parent: float, offset: float) -> bool:
    return offset >= 10_000 and abs(parent) <= offset * 0.25


def _share(amount: float, whole: float) -> str:
    if not whole:
        return ""
    rate = int(Decimal(str(abs(amount) / abs(whole) * 100)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    return f" ({rate}%)"


def _customer_phrase(event: dict[str, Any] | None, part: str, whole: float, month: str) -> str:
    if not event or not event.get("customer") or event.get("amount") is None or not whole:
        return ""
    name = str(event["customer"]).rsplit(" ", 1)
    if len(name) == 2 and name[1].isdigit():
        name = name[0]
    else:
        name = str(event["customer"])
    named = abs(float(event["amount"]))
    others = int(event.get("others") or 0)
    others_amount = abs(float(event.get("others_amount") or 0)) if others else 0.0
    if abs(whole - named) < 1 and others <= 0:
        return "all of it from " + name
    verb = {"expansion": "expanded by", "contraction": "contracted by", "churn": "churned"}.get(part, "added")
    text = f"{name} {verb} {money_phrase(named)}, {round(named / whole * 100)}% of {month}'s {part}"
    if others > 0:
        text += f"; {others} other customers {verb} $10k or more each, adding {money_phrase(others_amount)}{_share(others_amount, whole)}"
    smaller = whole - named - others_amount
    if smaller >= 1:
        gerund = {"expansion": "expanding", "contraction": "contracting", "churn": "churning"}.get(part, "adding")
        by_word = " " if part in ("churn", "new business") else " by "
        text += f", and customers {gerund}{by_word}less than $10k each added the remaining {money_phrase(smaller)}{_share(smaller, whole)}"
    return text


def _offset_words(evidence: dict[str, Any]) -> str:
    relation = evidence.get("relationship") or {}
    if relation.get("kind") != "offset":
        return ""
    adds = evidence["facts"]["gross_additions"]
    losses = evidence["facts"]["gross_losses"]
    if not adds.get("label") or not losses.get("label"):
        return ""
    verb = {"more_than": "more than offset", "partly": "partly offset", "largely": "largely offset"}.get(relation.get("subtype") or "")
    if not verb:
        return ""
    if losses["change"] < 0 and adds["change"] <= 0:
        subject, subject_kind, other, other_kind = losses, "losses", adds, "adds"
    elif adds["change"] > 0 and losses["change"] >= 0:
        subject, subject_kind, other, other_kind = adds, "adds", losses, "losses"
    else:
        return ""

    def pace(group: dict[str, Any], kind: str) -> str:
        if kind == "losses":
            return "lower" if group["change"] < 0 else "higher"
        return "slower" if group["change"] < 0 else "faster"

    line = f"{pace(subject, subject_kind)} {_pace_label(subject)} {verb} {pace(other, other_kind)} {_pace_label(other)}."
    return line[:1].upper() + line[1:]


def _overview_lead(month: str, base: str, current: dict[str, float], prior: dict[str, float]) -> str:
    evidence = net_new_arr_bridge(
        {
            "comparison": {"current": month, "prior": base},
            "current": {
                "new_business": current["new_business"],
                "expansion": current["expansion"],
                "reactivation": current.get("reactivation") or 0,
                "contraction": abs(current.get("contraction") or 0),
                "churn": abs(current.get("churn") or 0),
            },
            "prior": {
                "new_business": prior["new_business"],
                "expansion": prior["expansion"],
                "reactivation": prior.get("reactivation") or 0,
                "contraction": abs(prior.get("contraction") or 0),
                "churn": abs(prior.get("churn") or 0),
            },
            "ending_arr": {"current": current["ending"], "prior": current["opening"]},
            "opening_arr_prior": prior["opening"],
            "prior_ending": prior["ending"],
        }
    )
    if evidence.get("status") != "pass":
        return ""
    net = evidence["facts"]["net_new_arr"]
    first = ""
    if net["current"] > 0 and net["prior"] > 0:
        ending = evidence["facts"]["ending_arr"]["current"]
        first = (
            f"In {month}, ARR grew {bridge_money(net['current'])} to {bridge_money(ending)}, "
            f"compared with {base}'s {bridge_money(net['prior'])} gain."
        )
    words = _offset_words(evidence)
    if not first:
        return words
    return f"{first} {words}" if words else first


def discussion_sections(
    *,
    month: str,
    base_month: str,
    point: str,
    base_point: str,
    lines: dict[str, Any],
    arr: dict[str, dict[str, float]] | None = None,
    events: list[dict[str, Any]] | None = None,
    headcount: tuple[float, float] | None = None,
    name_customers: bool = False,
) -> list[tuple[str, str]]:
    """One comparison. A missing side is left out. Nothing is invented to fill it."""
    blocks: list[tuple[str, str]] = []
    headlines: list[str] = []
    revenue = _line(lines, "revenue")
    gross = _line(lines, "gross_profit")
    opex = _line(lines, "total_opex")
    ebitda = _line(lines, "ebitda")
    current_arr = (arr or {}).get("current") or {}
    base_arr = (arr or {}).get("base") or {}
    lead = ""
    if current_arr and base_arr and current_arr.get("ending") is not None and base_arr.get("ending") is not None:
        lead = _overview_lead(month, base_month, current_arr, base_arr)

    def movement(key: str, label: str, at: bool) -> str:
        now = abs(float(current_arr.get(key) or 0))
        then = abs(float(base_arr.get(key) or 0))
        if key not in current_arr or key not in base_arr:
            return ""
        delta = now - then
        if abs(delta) < 1000 and (now >= 1000 or then >= 1000):
            tail = f" at {money_phrase(now)}" if at else ""
            return f"{label} was {money_phrase(now)}{tail}, in line with {base_month}."
        if abs(delta) < 1000:
            return ""
        if at:
            text = (
                f"{label} was {'down' if delta < 0 else 'up'} {money_phrase(abs(delta))}"
                f"{_percent(delta, then)} at {money_phrase(now)}."
            )
        else:
            text = (
                f"{label} {'decreased' if delta < 0 else 'increased'} {money_phrase(abs(delta))}"
                f"{_percent(delta, then)} from {base_month} to {money_phrase(now)}."
            )
        return text

    if current_arr and base_arr:
        customer_lines = [
            bit for bit in (
                movement("new_business", "New business ARR", False),
                movement("expansion", "Expansion ARR from existing customers", True),
                movement("reactivation", "Reactivation ARR", True),
            ) if bit
        ]
        if name_customers and customer_lines:
            event = next((item for item in events or [] if item.get("bucket") == "Expansion"), None)
            whole = abs(float(current_arr.get("expansion") or 0))
            phrase = _customer_phrase(event, "expansion", whole, month)
            if phrase and not phrase.startswith("all of it from "):
                for index, line in enumerate(customer_lines):
                    if line.startswith("Expansion ARR"):
                        customer_lines[index] = line.rstrip(".") + ". " + phrase + "."
                        break
        if customer_lines:
            headlines.append(_one_headline(customer_lines))
            blocks.append(("ARR and customers", " ".join(customer_lines)))
        retention: list[str] = []
        churn_now = abs(float(current_arr.get("churn") or 0)) if "churn" in current_arr else None
        churn_then = abs(float(base_arr.get("churn") or 0)) if "churn" in base_arr else None
        if churn_now is not None and churn_then is not None:
            delta = churn_now - churn_then
            if abs(delta) < 1000 and (churn_now >= 1000 or churn_then >= 1000):
                retention.append(f"Churn was {money_phrase(churn_now)} in {month}, in line with {base_month}")
            elif abs(delta) >= 1000:
                text = f"Churn was {money_phrase(churn_now)} in {month}"
                if name_customers:
                    event = next((item for item in events or [] if item.get("bucket") == "Churn"), None)
                    phrase = _customer_phrase(event, "churn", churn_now, month)
                    if phrase and phrase.startswith("all of it from "):
                        text += ", " + phrase
                text += f", {'down' if delta < 0 else 'up'} {money_phrase(abs(delta))} from {base_month}"
                retention.append(text)
        if "contraction" in current_arr and "contraction" in base_arr:
            now = abs(float(current_arr["contraction"]))
            then = abs(float(base_arr["contraction"]))
            delta = now - then
            if abs(delta) >= 1000:
                text = f"contraction {'decreased' if delta < 0 else 'increased'} {money_phrase(abs(delta))}"
                if now >= 1000:
                    text += f" to {money_phrase(now)}"
                retention.append(text)
        if retention:
            blocks.append(("Retention", ", and ".join(retention) + "."))

    revenue_sentences: list[str] = []
    if revenue and revenue.get("variance") is not None and abs(revenue["variance"]) >= 1000:
        variance = revenue["variance"]
        text = (
            f"Revenue {'increased' if variance > 0 else 'decreased'} {money_phrase(abs(variance))}"
            f"{_percent(variance, revenue.get('comparison') or 0)} from {base_month} to {money_phrase(revenue['current'])}"
        )
        subscription = _line(lines, "sub_rev")
        others = [row for key in ("rec_svc_rev", "impl_rev") if (row := _line(lines, key))]
        if subscription and _subscription_drives(subscription, others, variance):
            sub_variance = subscription["variance"]
            text += (
                f", driven by subscription revenue, {'up' if sub_variance > 0 else 'down'} "
                f"{money_phrase(abs(sub_variance))} at {money_phrase(subscription['current'])}"
            )
        bits = []
        for row_id, spoken, grew in (
            ("rec_svc_rev", "Recurring services", True),
            ("impl_rev", "implementation and onboarding revenue", False),
        ):
            row = _line(lines, row_id)
            if not row or row.get("variance") is None or abs(row["variance"]) < 1000:
                continue
            move = row["variance"]
            verb = ("grew " if move > 0 else "declined ") if grew else ("increased " if move > 0 else "declined ")
            bits.append(f"{spoken} {verb}{money_phrase(abs(move))} to {money_phrase(row['current'])}")
        if bits:
            text += ". " + bits[0] + (", while " + bits[1] if len(bits) > 1 else "") + "."
        else:
            text += "."
        revenue_sentences.append(text)
    if gross and gross.get("variance") is not None and abs(gross["variance"]) >= 1000:
        move = gross["variance"]
        text = f"Gross profit {'increased' if move > 0 else 'decreased'} {money_phrase(abs(move))} to {money_phrase(gross['current'])}"
        cogs = _line(lines, "cogs")
        cogs_move = cogs["variance"] if cogs and cogs.get("variance") is not None else None
        if cogs_move is None and revenue and revenue.get("variance") is not None:
            cogs_move = revenue["variance"] - move
        if cogs_move is not None and abs(cogs_move) >= 1000:
            text += f", with cost of revenue {'up' if cogs_move > 0 else 'down'} {money_phrase(abs(cogs_move))}"
        if revenue and revenue.get("comparison") and gross.get("comparison") and revenue["current"]:
            now = gross["current"] / revenue["current"] * 100
            then = gross["comparison"] / revenue["comparison"] * 100
            bps = int(Decimal(str((now - then) * 100)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
            if abs(bps) >= 10:
                text += f", and gross margin was {'up' if bps > 0 else 'down'} {abs(bps)}bps at {_fixed(Decimal(str(now)), 1)}%"
            else:
                text += f", and gross margin was {_fixed(Decimal(str(now)), 1)}%"
        revenue_sentences.append(text + ".")
    if revenue_sentences:
        headlines.append(_first_sentence(" ".join(revenue_sentences)))
        blocks.append(("Revenue", " ".join(revenue_sentences)))

    spending: list[str] = []
    if opex and opex.get("variance") is not None and abs(opex["variance"]) >= 1000:
        up = opex["variance"] > 0
        text = (
            f"Operating expenses {'grew' if up else 'decreased'} {money_phrase(abs(opex['variance']))} "
            f"from {base_month} to {money_phrase(opex['current'])}."
        )
        functions = []
        for key in ("rd", "sm", "ga"):
            row = _line(lines, key)
            if row and row.get("variance") is not None and abs(row["variance"]) >= 1000 and (row["variance"] > 0) == up:
                functions.append(row)
        functions.sort(key=lambda row: abs(row["variance"]), reverse=True)
        if functions:
            lead_row = functions[0]
            share = ""
            if revenue and revenue.get("comparison") and lead_row.get("comparison") and revenue["current"]:
                share = (
                    f", or {_fixed(Decimal(str(lead_row['current'] / revenue['current'] * 100)), 1)}% of revenue against "
                    f"{_fixed(Decimal(str(lead_row['comparison'] / revenue['comparison'] * 100)), 1)}% in {base_month}"
                )
            rest_verb = "added" if up else "accounted for"
            rest = " and ".join(f"{_read(row['label'])} {rest_verb} {money_phrase(abs(row['variance']))}" for row in functions[1:])
            text += (
                f" {_read(lead_row['label'])} accounted for {money_phrase(abs(lead_row['variance']))} of the "
                f"{'increase' if up else 'decrease'}, reaching {money_phrase(lead_row['current'])}{share}"
                + (f"; {rest}" if rest else "")
                + "."
            )
        spending.append(text)
    if ebitda and revenue and revenue.get("current"):
        move = ebitda.get("variance") or 0
        text = f"EBITDA was {money_phrase(ebitda['current'])}"
        if abs(move) >= 1:
            text += f", {'up' if move > 0 else 'down'} {money_phrase(abs(move))}"
        if gross and opex and (gross.get("variance") or 0) > 0 and (opex.get("variance") or 0) > 0 and _largely(move, abs(opex["variance"])):
            text += ", as higher operating expenses largely offset the gain in gross profit"
        margin_now = ebitda["current"] / revenue["current"] * 100
        text += f". EBITDA margin was {_fixed(Decimal(str(margin_now)), 1)}%"
        if ebitda.get("comparison") is not None and revenue.get("comparison"):
            margin_then = ebitda["comparison"] / revenue["comparison"] * 100
            text += f", {'up' if margin_now >= margin_then else 'down'} from {_fixed(Decimal(str(margin_then)), 1)}%"
        net = _line(lines, "net_income")
        if net:
            net_move = net.get("variance") or 0
            if abs(net_move) < 10_000:
                text += f", and net income was little changed at {money_phrase(net['current'])}"
            else:
                text += (
                    f", and net income {'increased' if net_move > 0 else 'decreased'} "
                    f"{money_phrase(abs(net_move))} to {money_phrase(net['current'])}"
                )
        spending.append(text + ".")
    if spending:
        headlines.append(_spending_headline(spending))
        blocks.append(("Spending and profit", " ".join(spending)))

    cash = _line(lines, "cash")
    cfo = _line(lines, "cfo")
    cfi = _line(lines, "cfi")
    cff = _line(lines, "cff")
    cash_bits: list[str] = []
    if cash and cash.get("variance") is not None and cfo and cfi and cff and all(row.get("current") is not None for row in (cfo, cfi, cff)):
        cash_variance = cash["variance"]
        flow_total = cfo["current"] + cfi["current"] + cff["current"]
        if abs(cash_variance) >= 10_000 and abs(flow_total - cash_variance) < 10_000:
            same = []
            against = []
            for label, row, with_prior in (
                ("operating cash flow", cfo, True),
                ("investment", cfi, False),
                ("financing", cff, False),
            ):
                if abs(row["current"]) < 10_000:
                    continue
                (same if (row["current"] > 0) == (cash_variance > 0) else against).append((label, row, with_prior))
            if same:
                parts = []
                for label, row, with_prior in same:
                    bit = f"{money_phrase(abs(row['current']))} of {label}"
                    if with_prior and row.get("comparison") is not None and base_month:
                        bit += f", {'up from' if row['current'] >= row['comparison'] else 'down from'} {money_phrase(row['comparison'])} in {base_month}"
                    parts.append(bit)
                text = (
                    f"Cash at {point} was {money_phrase(cash['current'])}, "
                    f"{'up' if cash_variance > 0 else 'down'} {money_phrase(abs(cash_variance))} from {base_point}, with "
                    + " and ".join(parts)
                )
                if against:
                    offset = sum(abs(row["current"]) for _, row, _prior in against)
                    text += (", largely offset by " if _largely(cash_variance, offset) else ", partly offset by ")
                    text += " and ".join(f"{money_phrase(abs(row['current']))} of {label}" for label, row, _prior in against)
                if ebitda and ebitda.get("current"):
                    text += f". Operating cash flow was {_fixed(Decimal(str(cfo['current'] / ebitda['current'])), 1)} times EBITDA"
                    if cfo.get("comparison") is not None and ebitda.get("comparison"):
                        text += f", against {_fixed(Decimal(str(cfo['comparison'] / ebitda['comparison'])), 1)} times in {base_month}"
                cash_bits.append(text + ".")
    balance_bits = []
    receivables = _line(lines, "ar")
    if receivables:
        text = f"Receivables at {point} were {money_phrase(receivables['current'])}"
        if receivables.get("comparison") is not None and receivables.get("variance") and round(receivables["variance"]):
            text += (
                f", {'down' if receivables['variance'] < 0 else 'up'} {money_phrase(abs(receivables['variance']))} "
                f"from {money_phrase(receivables['comparison'])} {_at_point(base_point)}"
            )
        if revenue and revenue.get("current"):
            text += f", or {round(receivables['current'] / revenue['current'] * 30)} days of revenue"
            if receivables.get("comparison") is not None and revenue.get("comparison"):
                text += f" against {round(receivables['comparison'] / revenue['comparison'] * 30)} in {base_month}"
        balance_bits.append(text)
    deferred = _line(lines, "deferred_rev")
    if deferred and deferred.get("variance") is not None and abs(deferred["variance"]) >= 1000:
        text = f"deferred revenue at {point} was {money_phrase(deferred['current'])}"
        if deferred.get("comparison") is not None:
            text += (
                f", {'down' if deferred['variance'] < 0 else 'up'} {money_phrase(abs(deferred['variance']))} "
                f"from {money_phrase(deferred['comparison'])} {_at_point(base_point)}"
            )
        balance_bits.append(text)
    if balance_bits:
        cash_bits.append(", and ".join(balance_bits) + ".")
    if cash_bits:
        headlines.append(_first_sentence(" ".join(cash_bits)))
        blocks.append(("Cash", " ".join(cash_bits)))

    if headcount and headcount[0] is not None and headcount[1] is not None and headcount[0] != headcount[1]:
        current, prior = headcount
        delta = current - prior
        text = (
            f"Headcount {'grew by ' + str(int(delta)) if delta > 0 else 'was down by ' + str(int(abs(delta)))} "
            f"from {int(prior)} in {base_point} to {int(current)} in {point}."
        )
        headlines.append(_first_sentence(text))
        blocks.append(("Workforce", text))

    overview = _overview(lead, headlines)
    if overview:
        blocks.insert(0, ("", overview))
    return blocks


def _subscription_drives(row: dict[str, float], classes: list[dict[str, float]], parent: float) -> bool:
    same_direction = ((row.get("variance") or 0) > 0) == (parent > 0)
    if not parent or not same_direction:
        return False
    net = 0.0
    for other in classes:
        if other is row:
            continue
        variance = other.get("variance") or 0
        if abs(variance) >= 10_000:
            return False
        net += variance
    return abs(net) <= abs(parent) * 0.1


def engine_notes(sections: list[tuple[str, str]]) -> dict[str, list[str]]:
    """Slide name to the discussion sentences for that slide."""
    notes: dict[str, list[str]] = {}
    for title, text in sections:
        slide = _SLIDE.get(title)
        if not slide or not text:
            continue
        notes.setdefault(slide, []).append(text)
    return notes


def notes_from_payload(payload: dict[str, Any]) -> dict[str, list[str]]:
    """Budget comparison already on the deck input. A side that is not loaded is left out."""
    month = ((payload.get("pnl") or {}).get("month") or {})
    actual = month.get("actual") or {}
    plan = month.get("plan") or {}
    if not actual or not plan:
        return {}
    close = str(payload.get("close") or "")
    month_name = _MONTHS[int(close[5:7]) - 1] if len(close) >= 7 else ""
    year = close[:4]
    point = f"{month_name} {year}".strip()

    def pair(key: str) -> dict[str, float] | None:
        if key not in actual or key not in plan:
            return None
        return {"current": float(actual[key]), "comparison": float(plan[key])}

    lines: dict[str, Any] = {}
    for key in ("revenue", "cogs", "gross_profit", "sm", "rd", "ga", "ebitda", "net_income"):
        row = pair(key)
        if row:
            lines[key] = row
    if "sm" in lines or "rd" in lines or "ga" in lines:
        current = sum(lines[key]["current"] for key in ("sm", "rd", "ga") if key in lines)
        prior = sum(lines[key]["comparison"] for key in ("sm", "rd", "ga") if key in lines)
        lines["total_opex"] = {"current": current, "comparison": prior}
    arr_block = payload.get("arr") or {}
    arr = None
    if arr_block.get("actual") and arr_block.get("plan"):
        def side(block: dict[str, Any]) -> dict[str, float]:
            copied = dict(block)
            if copied.get("opening") is None and copied.get("beginning") is not None:
                copied["opening"] = copied["beginning"]
            return copied
        arr = {"current": side(arr_block["actual"]), "base": side(arr_block["plan"])}
    people = payload.get("people") or {}
    headcount = None
    departments = people.get("departments") or []
    if departments and all(item.get("heads_plan") is not None for item in departments):
        headcount = (
            sum(float(item.get("heads_close") or 0) for item in departments),
            sum(float(item.get("heads_plan") or 0) for item in departments),
        )
    sections = discussion_sections(
        month=month_name,
        base_month="the budget",
        point=point,
        base_point="the budget",
        lines=lines,
        arr=arr,
        headcount=headcount,
    )
    return engine_notes(sections)
