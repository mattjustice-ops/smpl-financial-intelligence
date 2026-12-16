"""Year-over-year and year-to-date customer story from ending ARR stocks.

The comparison is each customer's ending ARR this period against that customer's
ending ARR in the same month last year. Monthly movement rows are a different
grain and are not used here. Ending ARR is not recognized revenue: the sentence
names it as ending ARR so it is not read as the GAAP variance.
"""

from __future__ import annotations

from typing import Any

from app.services.commentary.standard_checks import strip_record_id_suffix


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number:
        return None
    return number


def _cents(value: float) -> float:
    return round(float(value), 2)


def _stocks(rows: list[dict[str, Any]] | None) -> tuple[dict[str, float], dict[str, str], dict[str, dict[str, Any]]]:
    totals: dict[str, float] = {}
    display: dict[str, str] = {}
    products: dict[str, dict[str, Any]] = {}
    for raw in rows or []:
        if not isinstance(raw, dict):
            continue
        name = strip_record_id_suffix(str(raw.get("customer") or "").strip())
        if not name:
            continue
        amount = _num(raw.get("ending_arr"))
        if amount is None:
            continue
        key = name.casefold()
        display.setdefault(key, name)
        totals[key] = totals.get(key, 0.0) + amount
        product = str(raw.get("product") or "").strip()
        if not product:
            continue
        pkey = product.casefold()
        slot = products.setdefault(
            pkey,
            {"product": product, "amount": 0.0, "customers": set()},
        )
        slot["amount"] = slot["amount"] + amount
        if amount >= 0.5:
            slot["customers"].add(key)
    for slot in products.values():
        slot["amount"] = _cents(slot["amount"])
    active = {key: _cents(amount) for key, amount in totals.items() if amount >= 0.5}
    return active, display, products


def _lead(pairs: list[tuple[str, float]], display: dict[str, str]) -> tuple[str, float]:
    if not pairs:
        return "", 0.0
    ordered = sorted(pairs, key=lambda item: (-abs(item[1]), display.get(item[0], item[0]).casefold()))
    key, amount = ordered[0]
    return display.get(key, key), _cents(amount)


def compare_customer_stocks(
    current: list[dict[str, Any]] | None,
    prior: list[dict[str, Any]] | None,
    *,
    materiality: float,
) -> dict[str, Any] | None:
    """Both periods are required. A missing side is an empty feed, not a guess."""
    now, now_names, now_products = _stocks(current)
    then, then_names, then_products = _stocks(prior)
    if not now or not then:
        return None
    names = {**then_names, **now_names}
    ending = _cents(sum(now.values()))
    ending_prior = _cents(sum(then.values()))
    count = len(now)
    count_prior = len(then)
    expansion: list[tuple[str, float]] = []
    contraction: list[tuple[str, float]] = []
    for key in set(now) & set(then):
        delta = _cents(now[key] - then[key])
        if delta >= 0.01:
            expansion.append((key, delta))
        elif delta <= -0.01:
            contraction.append((key, abs(delta)))
    new_customers = [(key, now[key]) for key in now if key not in then]
    churn = [(key, then[key]) for key in then if key not in now]
    buckets = {
        "expansion": expansion,
        "new_customers": new_customers,
        "contraction": contraction,
        "churn": churn,
    }
    packed: dict[str, dict[str, Any]] = {}
    for label, pairs in buckets.items():
        total = _cents(sum(amount for _, amount in pairs))
        lead, lead_amount = _lead(pairs, names)
        packed[label] = {
            "amount": total,
            "count": len(pairs),
            "lead": lead,
            "lead_amount": lead_amount,
        }
    bridge = _cents(
        packed["new_customers"]["amount"]
        + packed["expansion"]["amount"]
        - packed["contraction"]["amount"]
        - packed["churn"]["amount"]
    )
    delta = _cents(ending - ending_prior)
    new_products: list[dict[str, Any]] = []
    for key, slot in now_products.items():
        prior_amount = then_products.get(key, {}).get("amount") or 0.0
        if prior_amount >= 1:
            continue
        if slot["amount"] < max(float(materiality or 0.0), 1.0):
            continue
        new_products.append(
            {
                "product": slot["product"],
                "ending_arr": slot["amount"],
                "customers": len(slot["customers"]),
            }
        )
    new_products.sort(key=lambda item: (-abs(item["ending_arr"]), str(item["product"]).casefold()))
    stayed = set(now) & set(then)
    quantity = _shared_quantity(current, prior, set(now), set(then))
    stamp = {
        "ships": True,
        "status": "pass",
        "source": "ending_arr_stock",
        "customers": count,
        "customers_prior": count_prior,
        "ending_arr": ending,
        "ending_arr_prior": ending_prior,
        "average_arr": _cents(ending / count),
        "average_arr_prior": _cents(ending_prior / count_prior),
        "stayers": len(stayed),
        "stayer_arr": _cents(sum(now[key] for key in stayed)),
        "stayer_arr_prior": _cents(sum(then[key] for key in stayed)),
        "joined": len(new_customers),
        "left": len(churn),
        "buckets": packed,
        "bridge_foots": abs(delta - bridge) < 1,
        "materiality": float(materiality or 0.0),
        "new_products": new_products[:2],
    }
    if quantity:
        stamp["quantity"] = quantity
    return stamp


def customer_comparison_clause(
    stamp: dict[str, Any] | None,
    *,
    revenue_current: float | None = None,
    revenue_prior: float | None = None,
    money_fn: Any = None,
) -> str:
    """Board sentences for how the business operated versus last year.

    Customer names stay off this comparison. Count, average revenue, what lifted
    the book, quantity, and retention are the drivers. When the subscription book
    foots ending ARR, the why is who stayed, who left, and who joined. A renewal
    step is expansion or contraction. A price initiative is not added.
    """
    if not isinstance(stamp, dict) or not stamp.get("ships"):
        return ""
    from app.services.commentary.standard_writer import money as standard_money

    money = money_fn or standard_money

    count = int(stamp.get("customers") or 0)
    count_prior = int(stamp.get("customers_prior") or 0)
    book = str(stamp.get("source") or "") == "subscription_book"
    bits: list[str] = []
    if count >= 1 and count_prior >= 1:
        bits.append(
            _driver_sentence(
                stamp,
                count=count,
                count_prior=count_prior,
                revenue_current=_num(revenue_current),
                revenue_prior=_num(revenue_prior),
                money=money,
            )
        )
    if book and count >= 1 and count_prior >= 1 and _num(revenue_current) is not None and _num(revenue_prior) is not None:
        arr_average = _arr_average_sentence(stamp, money)
        if arr_average:
            bits.append(arr_average)
    quantity = _quantity_sentence(stamp)
    if quantity:
        bits.append(quantity)
    if book:
        composition = _composition_sentence(stamp, money)
        if composition:
            bits.append(composition)
    elif stamp.get("bridge_foots"):
        lift = _lift_sentence(stamp, money)
        if lift:
            bits.append(lift)
        shift = _mix_shift_sentence(stamp)
        if shift:
            bits.append(shift)
    retention = _retention_sentence(stamp)
    if retention:
        bits.append(retention)
    for product in stamp.get("new_products") or []:
        name = str(product.get("product") or "").strip()
        amount = _num(product.get("ending_arr"))
        customers = int(product.get("customers") or 0)
        if not name or amount is None:
            continue
        noun = "customer" if customers == 1 else "customers"
        bits.append(
            f"{name} is new versus last year, ending ARR {money(amount)} across {customers:,} {noun}."
        )
    compared = _new_business_sentence(stamp, money)
    if compared:
        bits.append(compared)
    renewed = _renewal_sentence(stamp, money)
    if renewed:
        bits.append(renewed)
    from app.services.commentary.operating_window import marketing_efficiency_sentence

    efficiency = marketing_efficiency_sentence(stamp.get("marketing"), money)
    if efficiency:
        bits.append(efficiency)
    return " ".join(bit for bit in bits if bit)


def _arr_average_sentence(stamp: dict[str, Any], money) -> str:
    """Ending ARR per customer. Separate from recognized revenue per customer."""
    current = _num(stamp.get("average_arr"))
    prior = _num(stamp.get("average_arr_prior"))
    if current is None or prior is None:
        return ""
    if current > prior + 0.5:
        return f"Average ending ARR increased from {money(prior)} to {money(current)}."
    if current < prior - 0.5:
        return f"Average ending ARR decreased from {money(prior)} to {money(current)}."
    return f"Average ending ARR was unchanged at {money(current)}."


def _stayer_move(stamp: dict[str, Any], current: float, prior: float, money) -> str:
    """The customers in both months, split into who expanded and who contracted."""
    buckets = stamp.get("buckets") or {}
    bits: list[str] = []
    expanded = int((buckets.get("expansion") or {}).get("count") or 0)
    contracted = int((buckets.get("contraction") or {}).get("count") or 0)
    expansion = _bucket_amount(buckets, "expansion")
    contraction = _bucket_amount(buckets, "contraction")
    if expanded >= 1 and expansion >= 1:
        noun = "customer" if expanded == 1 else "customers"
        bits.append(f"{expanded:,} {noun} expanded by {money(expansion)}")
    if contracted >= 1 and contraction >= 1:
        noun = "customer" if contracted == 1 else "customers"
        bits.append(f"{contracted:,} {noun} contracted by {money(contraction)}")
    if current > prior + 0.5:
        ending = f"their ending ARR rose from {money(prior)} to {money(current)}"
    elif current < prior - 0.5:
        ending = f"their ending ARR fell from {money(prior)} to {money(current)}"
    else:
        ending = f"their ending ARR was unchanged at {money(current)}"
    if bits:
        return _join(bits) + ", so " + ending + "."
    return ending[:1].upper() + ending[1:] + "."


def composition_clause(stamp: dict[str, Any] | None, money) -> str:
    """Who stayed, left, and joined. Names stay off. A stock that does not foot is omitted."""
    if not isinstance(stamp, dict) or not stamp.get("bridge_foots"):
        return ""
    return _composition_sentence(stamp, money)


def _composition_sentence(stamp: dict[str, Any], money) -> str:
    """Why the book average moved. Customers are not named."""
    stayers = int(stamp.get("stayers") or 0)
    if stayers < 1:
        return ""
    current = _num(stamp.get("stayer_arr"))
    prior = _num(stamp.get("stayer_arr_prior"))
    if current is None or prior is None:
        return ""
    noun = "customer" if stayers == 1 else "customers"
    sentence = f"{stayers:,} {noun} were in both months. {_stayer_move(stamp, current, prior, money)}"
    left = int(stamp.get("left") or 0)
    joined = int(stamp.get("joined") or 0)
    buckets = stamp.get("buckets") or {}
    left_arr = _bucket_amount(buckets, "churn")
    joined_arr = _bucket_amount(buckets, "new_customers")
    if left < 1 or joined < 1 or left_arr < 1 or joined_arr < 1:
        return sentence
    left_noun = "customer" if left == 1 else "customers"
    return (
        sentence
        + f" {left:,} {left_noun} left, averaging {money(left_arr / left)} of ending ARR,"
        + f" and {joined:,} joined, averaging {money(joined_arr / joined)}."
    )


def _new_business_sentence(stamp: dict[str, Any], money) -> str:
    """Closed new business against the same month last year. Both sides already foot the waterfall."""
    raw = stamp.get("new_business_compare")
    if not isinstance(raw, dict):
        return ""
    customers = int(raw.get("customers") or 0)
    prior_customers = int(raw.get("customers_prior") or 0)
    amount = _num(raw.get("amount"))
    prior_amount = _num(raw.get("amount_prior"))
    prior_month = str(raw.get("prior_month") or "last year").strip()
    if customers < 1 or prior_customers < 1 or amount is None or prior_amount is None:
        return ""
    return (
        f"New business was {customers:,} customers and {money(amount)}, "
        f"against {prior_customers:,} customers and {money(prior_amount)} in {prior_month}."
    )


def _renewal_sentence(stamp: dict[str, Any], _money) -> str:
    """Anniversary cohort. A missing renewal month is absent from the stamp, not reported as zero."""
    raw = stamp.get("renewal_cohort")
    if not isinstance(raw, dict):
        return ""
    started = int(raw.get("started") or 0)
    renewed = int(raw.get("renewed") or 0)
    flat = int(raw.get("flat") or 0)
    stepped = int(raw.get("stepped") or 0)
    start_month = str(raw.get("started_month") or "").strip()
    renew_month = str(raw.get("renewed_month") or "").strip()
    if started < 1 or renewed < 1 or not start_month or not renew_month:
        return ""
    noun = "customer" if started == 1 else "customers"
    if flat > 0:
        flat_noun = "renewal was" if flat == 1 else "renewals were"
        sentence = (
            f"Of the {started:,} {noun} who started in {start_month}, "
            f"{renewed:,} renewed in {renew_month} and {flat:,} of those {flat_noun} flat."
        )
    else:
        sentence = (
            f"Of the {started:,} {noun} who started in {start_month}, "
            f"{renewed:,} renewed in {renew_month}."
        )
    if stepped < 1:
        return sentence
    step = f"{stepped:,} renewed with expansion or contraction"
    average = _num(raw.get("average_step"))
    if average is not None:
        step += f", averaging {average:.1f}% of the renewed ARR"
    return sentence + " " + step + "."


def _driver_sentence(
    stamp: dict[str, Any],
    *,
    count: int,
    count_prior: int,
    revenue_current: float | None,
    revenue_prior: float | None,
    money,
) -> str:
    """Where the year moved: how many customers, and what each one contributes."""
    if revenue_current is None or revenue_prior is None:
        average = float(stamp.get("average_arr") or 0)
        average_prior = float(stamp.get("average_arr_prior") or 0)
        label = "average ending ARR"
    else:
        average = _cents(revenue_current / count)
        average_prior = _cents(revenue_prior / count_prior)
        label = "average revenue per customer"
    if count > count_prior:
        count_bit = f"Customers increased from {count_prior:,} to {count:,}"
    elif count < count_prior:
        count_bit = f"Customers decreased from {count_prior:,} to {count:,}"
    else:
        count_bit = f"Customers were unchanged at {count:,}"
    if average > average_prior + 0.5:
        average_bit = f"{label} increased from {money(average_prior)} to {money(average)}"
    elif average < average_prior - 0.5:
        average_bit = f"{label} decreased from {money(average_prior)} to {money(average)}"
    else:
        average_bit = f"{label} was unchanged at {money(average)}"
    return count_bit + ", and " + average_bit + "."


def _quantity_sentence(stamp: dict[str, Any]) -> str:
    """Average quantity per customer when both periods carry one unit for every customer."""
    raw = stamp.get("quantity")
    if not isinstance(raw, dict):
        return ""
    current = _num(raw.get("average"))
    prior = _num(raw.get("average_prior"))
    unit = str(raw.get("unit") or "").strip()
    if current is None or prior is None or not unit:
        return ""
    delta = current - prior
    if abs(delta) < 0.05:
        return f"Average {unit} per customer are unchanged at {_qty(current)}."
    word = "up" if delta > 0 else "down"
    return (
        f"Average {unit} per customer are {word} {_qty(abs(delta))}, "
        f"from {_qty(prior)} to {_qty(current)}."
    )


def _bucket_amount(buckets: dict[str, Any], key: str) -> float:
    raw = buckets.get(key) or {}
    return abs(_num(raw.get("amount")) or 0.0)


def _lift_sentence(stamp: dict[str, Any], money) -> str:
    """What lifted or reduced the book. No customer names."""
    buckets = stamp.get("buckets") or {}
    new = _bucket_amount(buckets, "new_customers")
    expansion = _bucket_amount(buckets, "expansion")
    contraction = _bucket_amount(buckets, "contraction")
    churn = _bucket_amount(buckets, "churn")
    gained = _cents(new + expansion)
    if gained < 1 and contraction < 1 and churn < 1:
        return ""
    if new >= expansion and new >= gained * 0.5 and new >= 1:
        lead = "New business is the majority of the increase"
    elif expansion > new and expansion >= gained * 0.5 and expansion >= 1:
        lead = "Expansion is the majority of the increase"
    elif gained >= 1:
        lead = "New business and expansion both added to the book"
    else:
        lead = "The book change is in contraction and churn"
    parts = []
    if new >= 1:
        parts.append(f"new business {money(new)}")
    if expansion >= 1:
        parts.append(f"expansion {money(expansion)}")
    sentence = lead
    if parts:
        sentence += " (" + _join(parts) + ")"
    offsets = []
    if contraction >= 1:
        offsets.append(f"contraction {money(contraction)}")
    if churn >= 1:
        offsets.append(f"churn {money(churn)}")
    if offsets:
        sentence += ", partly offset by " + _join(offsets)
    return sentence + "."


def _growth_share(buckets: dict[str, Any], key: str) -> float | None:
    new = _bucket_amount(buckets, "new_customers")
    expansion = _bucket_amount(buckets, "expansion")
    total = new + expansion
    if total < 1:
        return None
    return _bucket_amount(buckets, key) / total


def _mix_shift_sentence(stamp: dict[str, Any]) -> str:
    """This year's growth mix against last year's, when the earlier book is loaded."""
    prior = stamp.get("prior_growth")
    if not isinstance(prior, dict):
        return ""
    current = stamp.get("buckets") or {}
    this_new = _growth_share(current, "new_customers")
    this_exp = _growth_share(current, "expansion")
    prior_new = _growth_share(prior, "new_customers")
    prior_exp = _growth_share(prior, "expansion")
    if None in (this_new, this_exp, prior_new, prior_exp):
        return ""
    last_name, last_share = ("new business", prior_new) if prior_new >= prior_exp else ("expansion", prior_exp)
    this_name, this_share = ("new business", this_new) if this_new >= this_exp else ("expansion", this_exp)
    if last_name == this_name:
        return (
            f"{this_name.capitalize()} was the larger share of growth last year ({last_share:.0%}) "
            f"and again this year ({this_share:.0%})."
        )
    return (
        f"Last year {last_name} was {last_share:.0%} of growth. "
        f"This year {this_name} is {this_share:.0%}."
    )


def _retention_sentence(stamp: dict[str, Any]) -> str:
    raw = stamp.get("retention")
    if not isinstance(raw, dict):
        return ""
    current = _as_percent(_num(raw.get("current")))
    prior = _as_percent(_num(raw.get("prior")))
    if current is None or prior is None:
        return ""
    if abs(current - prior) < 0.05:
        return f"Net dollar retention was unchanged at {current:.1f}%."
    word = "decreased" if current < prior else "increased"
    points = abs(round((current - prior) * 100))
    unit = "basis point" if points == 1 else "basis points"
    sentence = f"Net dollar retention {word} from {prior:.1f}% to {current:.1f}%, {points} {unit}."
    why = _retention_why(stamp)
    if why:
        return sentence + " " + why
    return sentence


def _mix_amount(raw: Any, key: str) -> float | None:
    if not isinstance(raw, dict) or key not in raw:
        return None
    slot = raw.get(key)
    if isinstance(slot, dict):
        return _num(slot.get("amount"))
    return _num(slot)


def _retention_why(stamp: dict[str, Any]) -> str:
    """Why the rate moved. Both months need the same components. A missing side is omitted."""
    mix = stamp.get("retention_mix")
    if not isinstance(mix, dict):
        return ""
    current = mix.get("current")
    prior = mix.get("prior")
    if not isinstance(current, dict) or not isinstance(prior, dict):
        return ""
    parts: list[str] = []
    sales_now = _sales_loss_share(current)
    sales_then = _sales_loss_share(prior)
    label = str(mix.get("prior_label") or "last year").strip() or "last year"
    if sales_now is not None and sales_then is not None and abs(sales_now - sales_then) >= 0.005:
        parts.append(
            f"Churn and contraction were {sales_now:.0%} of new business and expansion, "
            f"against {sales_then:.0%} in {label}"
        )
    book_now = _book_rate(current, "expansion")
    book_then = _book_rate(prior, "expansion")
    if book_now is not None and book_then is not None and abs(book_now - book_then) >= 0.005:
        parts.append(
            f"expansion was {book_now:.1%} of the starting book, against {book_then:.1%}"
        )
    if not parts:
        loss_now = _book_rate(current, "loss")
        loss_then = _book_rate(prior, "loss")
        if loss_now is not None and loss_then is not None and abs(loss_now - loss_then) >= 0.005:
            parts.append(
                f"churn and contraction were {loss_now:.1%} of the starting book, against {loss_then:.1%}"
            )
    if not parts:
        return ""
    return ". ".join(part[:1].upper() + part[1:] for part in parts) + "."


def _sales_loss_share(raw: dict[str, Any]) -> float | None:
    new = _mix_amount(raw, "new_customers")
    expansion = _mix_amount(raw, "expansion")
    contraction = _mix_amount(raw, "contraction")
    churn = _mix_amount(raw, "churn")
    if None in (new, expansion, contraction, churn):
        return None
    gross = new + expansion
    if gross < 1:
        return None
    return (contraction + churn) / gross


def _book_rate(raw: dict[str, Any], key: str) -> float | None:
    beginning = _mix_amount(raw, "beginning")
    if beginning is None or beginning < 1:
        return None
    if key == "loss":
        contraction = _mix_amount(raw, "contraction")
        churn = _mix_amount(raw, "churn")
        if contraction is None or churn is None:
            return None
        return (contraction + churn) / beginning
    amount = _mix_amount(raw, key)
    if amount is None:
        return None
    return amount / beginning


def _as_percent(value: float | None) -> float | None:
    if value is None:
        return None
    if abs(value) <= 3:
        return value * 100
    return value


def _qty(value: float) -> str:
    if abs(value - round(value)) < 0.05:
        return f"{int(round(value)):,}"
    return f"{value:,.1f}"


def _shared_quantity(
    current: list[dict[str, Any]] | None,
    prior: list[dict[str, Any]] | None,
    now_keys: set[str],
    then_keys: set[str],
) -> dict[str, Any] | None:
    left = _one_quantity(current, now_keys)
    right = _one_quantity(prior, then_keys)
    if not left or not right or left["unit"].casefold() != right["unit"].casefold():
        return None
    return {"unit": left["unit"], "average": left["average"], "average_prior": right["average"]}


def _one_quantity(rows: list[dict[str, Any]] | None, active: set[str]) -> dict[str, Any] | None:
    if not active:
        return None
    totals: dict[str, float] = {}
    units: dict[str, str] = {}
    for raw in rows or []:
        if not isinstance(raw, dict):
            continue
        qty = _num(raw.get("qty"))
        if qty is None:
            continue
        name = strip_record_id_suffix(str(raw.get("customer") or "").strip())
        key = name.casefold()
        if not name or key not in active:
            continue
        unit = str(raw.get("uom") or "").strip() or "units"
        units[unit.casefold()] = _plural_unit(unit)
        totals[key] = totals.get(key, 0.0) + qty
    if len(units) != 1 or set(totals) != active:
        return None
    unit = next(iter(units.values()))
    return {"unit": unit, "average": sum(totals.values()) / len(active)}


def _plural_unit(unit: str) -> str:
    text = unit.strip()
    if text.casefold().endswith("s"):
        return text
    return text + "s"


def _bridge_sentence(stamp: dict[str, Any], money) -> str:
    delta = _cents(float(stamp.get("ending_arr") or 0) - float(stamp.get("ending_arr_prior") or 0))
    if abs(delta) < 1:
        ending = money(float(stamp.get("ending_arr") or 0))
        count = int(stamp.get("customers") or 0)
        noun = "customer" if count == 1 else "customers"
        return f"Ending ARR is unchanged at {ending} across {count:,} {noun}."
    materiality = float(stamp.get("materiality") or 0.0)
    buckets = stamp.get("buckets") or {}
    same_labels = ("expansion", "new_customers") if delta > 0 else ("contraction", "churn")
    opp_labels = ("contraction", "churn") if delta > 0 else ("expansion", "new_customers")
    titles = {
        "expansion": "expansion",
        "new_customers": "new customers",
        "contraction": "contraction",
        "churn": "churn",
    }
    same = [_bucket_phrase(titles[label], buckets.get(label) or {}, materiality, money) for label in same_labels]
    opp = [_bucket_phrase(titles[label], buckets.get(label) or {}, materiality, money) for label in opp_labels]
    same = [bit for bit in same if bit]
    opp = [bit for bit in opp if bit]
    if same and opp:
        return "Ending ARR mix: " + _join(same) + ", partly offset by " + _join(opp) + "."
    if same:
        return "Ending ARR mix: " + _join(same) + "."
    return "Ending ARR mix: partly offset by " + _join(opp) + "."


def _bucket_phrase(title: str, bucket: dict[str, Any], materiality: float, money) -> str:
    amount = _num(bucket.get("amount")) or 0.0
    if abs(amount) < 1:
        return ""
    phrase = f"{title} {money(abs(amount))}"
    lead = str(bucket.get("lead") or "").strip()
    lead_amount = _num(bucket.get("lead_amount")) or 0.0
    if not lead or abs(lead_amount) < max(materiality, 1.0):
        return phrase
    if abs(abs(lead_amount) - abs(amount)) < 1:
        return phrase + " led by " + lead
    return phrase + " led by " + lead + " " + money(abs(lead_amount))


def _join(parts: list[str]) -> str:
    if len(parts) == 1:
        return parts[0]
    if len(parts) == 2:
        return parts[0] + " and " + parts[1]
    return ", ".join(parts[:-1]) + ", and " + parts[-1]
