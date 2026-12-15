"""Budget, year-to-date, and closed-quarter operating commentary.

Customer names stay off these windows. A sentence is written only from amounts
already on the stamp. An open quarter has no quarter-over-quarter story.
"""

from __future__ import annotations

from typing import Any, Callable

from app.services.commentary.why_rank import trips_materiality

Money = Callable[[float], str]


def closed_quarter_months(period: str) -> list[str]:
    """The three months of the close's quarter, when the close is the quarter end."""
    text = (period or "").strip()[:7]
    if len(text) != 7 or text[4] != "-":
        return []
    year, month_text = text.split("-")
    month = int(month_text)
    if month % 3 != 0:
        return []
    return [f"{year}-{index:02d}" for index in range(month - 2, month + 1)]


def complete_quarters(period: str) -> list[tuple[int, list[str]]]:
    """Quarters fully inside the year-to-date window. The open quarter is omitted."""
    text = (period or "").strip()[:7]
    if len(text) != 7 or text[4] != "-":
        return []
    year, month_text = text.split("-")
    month = int(month_text)
    quarters: list[tuple[int, list[str]]] = []
    for quarter in range(1, 5):
        end = quarter * 3
        if month < end:
            break
        quarters.append((quarter, [f"{year}-{index:02d}" for index in range(end - 2, end + 1)]))
    return quarters


def year_to_date_months(period: str) -> list[str]:
    text = (period or "").strip()[:7]
    if len(text) != 7 or text[4] != "-":
        return []
    year, month_text = text.split("-")
    month = int(month_text)
    return [f"{year}-{index:02d}" for index in range(1, month + 1)]


def operating_clause(stamp: dict[str, Any] | None, *, money: Money) -> str:
    if not isinstance(stamp, dict) or not stamp.get("ships"):
        return ""
    kind = str(stamp.get("kind") or "")
    if kind == "section":
        return section_operating_clause(stamp, money)
    if kind == "budget":
        return _budget_clause(stamp, money)
    if kind in {"ytd", "qoq"}:
        return _trend_clause(stamp, money)
    return ""


SECTION_SUBJECTS = {
    "cogs": "Cost of revenue",
    "sm": "Sales and marketing",
    "rd": "Research and development",
    "ga": "General and administrative",
}
SECTION_COMPARED = {
    "budget": "the budget",
    "yoy": "last year",
    "ytd": "last year",
    "qoq": "the prior quarter",
}


def build_section_stamp(
    *,
    section_id: str,
    comparison: str,
    parent_actual: float | None,
    parent_compared: float | None,
    lines: list[dict[str, Any]],
    heads: list[dict[str, Any]],
    materiality: float,
) -> dict[str, Any] | None:
    """One cost section against the comparison already on its lines. No customer names."""
    subject = SECTION_SUBJECTS.get(section_id)
    compared_with = SECTION_COMPARED.get(comparison)
    if not subject or not compared_with:
        return None
    ready = [
        item
        for item in lines
        if _num(item.get("actual")) is not None and _num(item.get("compared")) is not None and str(item.get("label") or "").strip()
    ]
    if parent_actual is None and parent_compared is None and not ready and not heads:
        return None
    return {
        "ships": True,
        "kind": "section",
        "comparison": comparison,
        "subject": subject,
        "compared_with": compared_with,
        "actual": parent_actual,
        "compared": parent_compared,
        "materiality": materiality,
        "lines": ready,
        "heads": [head for head in heads if _num(head.get("current")) is not None and _num(head.get("compared")) is not None],
    }


def section_operating_clause(stamp: dict[str, Any] | None, money: Money) -> str:
    """The cost conversation: the section, the lines that moved, headcount, then marketing on sales."""
    if not isinstance(stamp, dict) or stamp.get("kind") != "section":
        return ""
    subject = str(stamp.get("subject") or "").strip()
    compared = str(stamp.get("compared_with") or "").strip()
    if not subject or not compared:
        return ""
    materiality = float(stamp.get("materiality") or 0.0)
    actual = _num(stamp.get("actual"))
    other = _num(stamp.get("compared"))
    gaps: list[tuple[float, str, dict[str, Any]]] = []
    inline: list[str] = []
    for item in stamp.get("lines") or []:
        if not isinstance(item, dict):
            continue
        label = _plain_label(str(item.get("label") or ""))
        now = _num(item.get("actual"))
        then = _num(item.get("compared"))
        if not label or now is None or then is None:
            continue
        if _in_line(now, then, materiality):
            inline.append(label)
            continue
        gaps.append((abs(now - then), label, item))
    gaps.sort(key=lambda row: (-row[0], row[1].casefold()))
    parent_inline = actual is not None and other is not None and _in_line(actual, other, materiality)
    bits: list[str] = []
    if actual is not None and other is not None and parent_inline and not gaps:
        bits.append(f"{subject} is in line with {compared}")
    elif actual is not None and other is not None:
        bits.append(f"{subject} is {money(actual)} {_against_value(money(other), compared)}")
    used_heads: set[str] = set()
    for _, label, item in gaps[:4]:
        now = _num(item.get("actual"))
        then = _num(item.get("compared"))
        if now is None or then is None:
            continue
        sentence = f"{label} is {money(now)} {_against_value(money(then), compared)}"
        head = _matching_head(stamp.get("heads") or [], label)
        phrase = _head_phrase(head, compared) if head is not None else ""
        if head is not None and phrase:
            used_heads.add(str(head.get("department") or "").casefold())
            sentence += ", and " + phrase[0].lower() + phrase[1:]
        bits.append(sentence)
    for head in stamp.get("heads") or []:
        if not isinstance(head, dict):
            continue
        if str(head.get("department") or "").casefold() in used_heads:
            continue
        phrase = _head_phrase(head, compared)
        if phrase:
            bits.append(phrase)
    if not gaps and inline and not parent_inline:
        verb = "is" if len(inline) == 1 else "are"
        bits.append(_join(inline[:3]) + f" {verb} in line with {compared}")
    marketing = stamp.get("marketing")
    if isinstance(marketing, dict):
        if marketing.get("compared_with"):
            efficiency = marketing_efficiency_sentence(marketing, money)
        else:
            efficiency = _marketing_versus_budget(marketing, money, materiality)
        if efficiency:
            bits.append(efficiency.rstrip("."))
    if not bits:
        return ""
    return ". ".join(bits) + "."


def _plain_label(label: str) -> str:
    text = label.strip()
    parts = text.split()
    if parts and parts[0].isdigit():
        text = " ".join(parts[1:]).strip()
    return text or label.strip()


def _matching_head(heads: list[Any], label: str) -> dict[str, Any] | None:
    folded = label.casefold()
    for head in heads:
        if not isinstance(head, dict):
            continue
        department = str(head.get("department") or "").strip()
        if department and department.casefold() in folded:
            return head
    return None


def _head_phrase(head: dict[str, Any], compared: str) -> str:
    department = str(head.get("department") or "Headcount").strip() or "Headcount"
    current = _num(head.get("current"))
    other = _num(head.get("compared"))
    if current is None or other is None:
        return ""
    now = int(round(current))
    then = int(round(other))
    if abs(now - then) < 1:
        return f"{department} headcount was unchanged at {now}"
    return f"{department} headcount is {now} {_against_value(str(then), compared)}"


def _budget_clause(stamp: dict[str, Any], money: Money) -> str:
    """One story: where the ARR plan was missed or beaten, then the funnel, then the path."""
    materiality = float(stamp.get("materiality") or 0.0)
    short_gain: list[tuple[str, float, float]] = []
    high_gain: list[tuple[str, float, float]] = []
    high_loss: list[tuple[str, float, float]] = []
    low_loss: list[tuple[str, float, float]] = []
    inline: list[str] = []
    for item in stamp.get("movements") or []:
        label = str(item.get("label") or "").strip()
        actual = _num(item.get("actual"))
        budget = _num(item.get("budget"))
        if not label or actual is None or budget is None:
            continue
        if _in_line(actual, budget, materiality):
            inline.append(label)
            continue
        loss = label.casefold() in {"contraction", "churn"}
        if actual < budget:
            (low_loss if loss else short_gain).append((label, actual, budget))
        else:
            (high_loss if loss else high_gain).append((label, actual, budget))
    bits: list[str] = []
    story = _arr_budget_story(short_gain, high_gain, high_loss, low_loss, money)
    if story:
        bits.append(story)
    mix = _budget_loss_share(stamp.get("movements"))
    if mix:
        bits.append(mix)
    retention = _retention_versus_budget(stamp.get("retention"), linked=bool(story))
    if retention:
        bits.append(retention)
    marketing = _marketing_versus_budget(stamp.get("marketing"), money, materiality)
    if marketing:
        bits.append(marketing)
    for item in stamp.get("lines") or []:
        sentence = _line_versus_budget(item, money, materiality)
        if sentence:
            bits.append(sentence)
    if inline:
        verb = "is" if len(inline) == 1 else "are"
        bits.append(_join(inline) + f" {verb} in line with budget")
    _append_paths(bits, stamp.get("seasonality"), money)
    if not bits:
        return ""
    return ". ".join(bits) + "."


def _arr_budget_story(
    short_gain: list[tuple[str, float, float]],
    high_gain: list[tuple[str, float, float]],
    high_loss: list[tuple[str, float, float]],
    low_loss: list[tuple[str, float, float]],
    money: Money,
) -> str:
    parts: list[str] = []
    if short_gain:
        parts.append(_gain_phrase(short_gain, "short of the budget", money))
    if high_gain:
        parts.append(_gain_phrase(high_gain, "ahead of the budget", money))
    higher = _loss_phrase(high_loss, "higher than budget", money) if high_loss else ""
    lower = _loss_phrase(low_loss, "lower than budget", money) if low_loss else ""
    if higher and lower:
        parts.append(higher + ", while " + lower[0].lower() + lower[1:])
    elif higher or lower:
        parts.append(higher or lower)
    return ". ".join(parts)


def _gain_phrase(rows: list[tuple[str, float, float]], how: str, money: Money) -> str:
    if len(rows) == 1:
        label, actual, budget = rows[0]
        return f"{label} is {how}, {money(actual)} against {money(budget)}"
    names = _join([label.lower() for label, _, _ in rows])
    return f"{names.capitalize()} are {how}, " + _against(rows, money)


def _against(rows: list[tuple[str, float, float]], money: Money) -> str:
    return _join([f"{label.lower()} {money(actual)} against {money(budget)}" for label, actual, budget in rows])


def _loss_phrase(rows: list[tuple[str, float, float]], how: str, money: Money) -> str:
    if len(rows) == 1:
        label, actual, budget = rows[0]
        return f"{label} is {how}, {money(actual)} against {money(budget)}"
    return _join([label.lower() for label, _, _ in rows]) + " are " + how + ", " + _against(rows, money)


def _trend_clause(stamp: dict[str, Any], money: Money) -> str:
    """This window against the comparison window, then any complete quarters and pipeline."""
    bits: list[str] = []
    current = stamp.get("current") if isinstance(stamp.get("current"), dict) else {}
    prior = stamp.get("prior") if isinstance(stamp.get("prior"), dict) else {}
    lead = _growth_pair(
        current,
        prior,
        money,
        label=str(stamp.get("lead") or "Year to date"),
        compared_with=str(stamp.get("compared_with") or "last year"),
    )
    if lead:
        bits.append(lead)
    for quarter in stamp.get("quarters") or []:
        if not isinstance(quarter, dict):
            continue
        name = str(quarter.get("name") or "").strip()
        now = _num(quarter.get("net_new"))
        then = _num(quarter.get("net_new_prior"))
        if not name or now is None or then is None:
            continue
        floor = float(quarter.get("materiality") or stamp.get("materiality") or 0.0)
        if _in_line(now, then, floor):
            bits.append(f"{name} net new ARR is in line with last year")
            continue
        bits.append(f"{name} net new ARR is {money(now)}, against {money(then)} last year")
    pipeline = stamp.get("pipeline") if isinstance(stamp.get("pipeline"), dict) else None
    if pipeline:
        month = str(pipeline.get("month") or "").strip()
        now = _num(pipeline.get("current"))
        then = _num(pipeline.get("prior"))
        if month and now is not None and then is not None:
            bits.append(f"Ending pipeline in {month} is {money(now)}, against {money(then)} in {month} last year")
    _append_paths(bits, stamp.get("seasonality"), money)
    efficiency = marketing_efficiency_sentence(stamp.get("marketing"), money)
    if efficiency:
        bits.append(efficiency.rstrip("."))
    if not bits:
        return ""
    return ". ".join(bits) + "."


def _growth_pair(
    current: dict[str, Any],
    prior: dict[str, Any],
    money: Money,
    *,
    label: str,
    compared_with: str,
) -> str:
    new = _num(current.get("new_business"))
    expansion = _num(current.get("expansion"))
    new_prior = _num(prior.get("new_business"))
    expansion_prior = _num(prior.get("expansion"))
    net = _num(current.get("net_new"))
    net_prior = _num(prior.get("net_new"))
    parts: list[str] = []
    if None not in (new, expansion, new_prior, expansion_prior):
        gained = new + expansion
        gained_prior = new_prior + expansion_prior
        if gained > gained_prior + 1:
            standing = "ahead of"
        elif gained < gained_prior - 1:
            standing = "behind"
        else:
            standing = "in line with"
        parts.append(
            f"{label} is {standing} {compared_with}. "
            f"New business is {money(new)} against {money(new_prior)}, "
            f"and expansion is {money(expansion)} against {money(expansion_prior)}"
        )
    if net is not None and net_prior is not None:
        parts.append(f"Net new ARR is {money(net)} against {money(net_prior)}")
    return ". ".join(parts)


def _line_versus_budget(item: dict[str, Any], money: Money, materiality: float) -> str:
    label = str(item.get("label") or "").strip()
    actual = _num(item.get("actual"))
    budget = _num(item.get("budget"))
    if not label or actual is None or budget is None:
        return ""
    if _in_line(actual, budget, materiality):
        return f"{label} is in line with budget"
    word = "above" if actual > budget else "below"
    return f"{label} of {money(actual)} is {word} the budget of {money(budget)}"


def _marketing_versus_budget(raw: Any, money: Money, materiality: float) -> str:
    if not isinstance(raw, dict):
        return ""
    pipeline = _num(raw.get("pipeline_actual"))
    pipeline_budget = _num(raw.get("pipeline_budget"))
    conversion = _conversion(raw.get("sql_actual"), raw.get("mql_actual"))
    conversion_budget = _conversion(raw.get("sql_budget"), raw.get("mql_budget"))
    pipeline_bit = ""
    conversion_bit = ""
    if pipeline is not None and pipeline_budget is not None:
        if _in_line(pipeline, pipeline_budget, materiality):
            pipeline_bit = "Pipeline created is in line with budget"
        else:
            pipeline_bit = f"Pipeline created is {money(pipeline)} against a budget of {money(pipeline_budget)}"
    if conversion is not None and conversion_budget is not None:
        if abs(conversion - conversion_budget) < 1:
            conversion_bit = f"MQL conversion is in line with the budget of {conversion_budget:.0f}%"
        else:
            conversion_bit = f"MQL conversion is {conversion:.0f}% against {conversion_budget:.0f}%"
    if pipeline_bit and conversion_bit and "in line" not in pipeline_bit and "in line" not in conversion_bit:
        head = pipeline_bit + ", while " + conversion_bit
    else:
        head = ". ".join(bit for bit in (pipeline_bit, conversion_bit) if bit)
    tail: list[str] = []
    spend = _num(raw.get("spend_actual"))
    spend_budget = _num(raw.get("spend_budget"))
    if spend is not None and spend_budget is not None:
        tail.append(f"Marketing spend is {money(spend)} against a budget of {money(spend_budget)}")
    pipeline = _num(raw.get("pipeline_actual"))
    pipeline_budget = _num(raw.get("pipeline_budget"))
    if (
        spend is not None
        and spend_budget is not None
        and pipeline is not None
        and pipeline_budget is not None
        and spend > 0
        and spend_budget > 0
    ):
        tail.append(
            f"Each dollar of marketing spend created {money(pipeline / spend)} of pipeline, "
            f"against {money(pipeline_budget / spend_budget)} in the budget"
        )
    channel = _channel_sentence(raw.get("channel"), "the budget")
    if channel:
        tail.append(channel)
    if head and tail:
        return head + ". " + ". ".join(tail)
    return head or ". ".join(tail)


def _budget_loss_share(movements: Any) -> str:
    """Churn and contraction as a share of what was sold, actual against budget."""
    by: dict[str, tuple[float, float]] = {}
    for item in movements or []:
        if not isinstance(item, dict):
            continue
        label = str(item.get("label") or "").strip().casefold()
        actual = _num(item.get("actual"))
        budget = _num(item.get("budget"))
        if label and actual is not None and budget is not None:
            by[label] = (actual, budget)
    needed = ("new business", "expansion", "contraction", "churn")
    if any(label not in by for label in needed):
        return ""

    def share(side: int) -> float | None:
        gross = by["new business"][side] + by["expansion"][side]
        if gross < 1:
            return None
        return (by["contraction"][side] + by["churn"][side]) / gross

    current = share(0)
    budget = share(1)
    if current is None or budget is None or abs(current - budget) < 0.005:
        return ""
    return (
        f"Churn and contraction were {current:.0%} of new business and expansion, "
        f"against {budget:.0%} in the budget"
    )


def marketing_efficiency_sentence(raw: Any, money: Money) -> str:
    """Pipeline, conversion, spend, and the channel close rate. Both sides are already loaded."""
    if not isinstance(raw, dict):
        return ""
    compared = str(raw.get("compared_with") or "").strip()
    if not compared:
        return ""
    bits: list[str] = []
    pipeline = _num(raw.get("pipeline"))
    pipeline_compared = _num(raw.get("pipeline_compared"))
    if pipeline is not None and pipeline_compared is not None:
        bits.append(f"Pipeline created is {money(pipeline)} {_against_value(money(pipeline_compared), compared)}")
    conversion = _conversion(raw.get("sql"), raw.get("mql"))
    conversion_compared = _conversion(raw.get("sql_compared"), raw.get("mql_compared"))
    if conversion is not None and conversion_compared is not None:
        bits.append(f"MQL conversion is {conversion:.0f}% {_against_value(f'{conversion_compared:.0f}%', compared)}")
    spend = _num(raw.get("spend"))
    spend_compared = _num(raw.get("spend_compared"))
    if spend is not None and spend_compared is not None:
        bits.append(f"Marketing spend is {money(spend)} {_against_value(money(spend_compared), compared)}")
    if (
        pipeline is not None
        and pipeline_compared is not None
        and spend is not None
        and spend_compared is not None
        and spend > 0
        and spend_compared > 0
    ):
        bits.append(
            f"Each dollar of marketing spend created {money(pipeline / spend)} of pipeline, "
            f"{_against_value(money(pipeline_compared / spend_compared), compared)}"
        )
    channel = _channel_sentence(raw.get("channel"), compared)
    if channel:
        bits.append(channel)
    if not bits:
        return ""
    return ". ".join(bits) + "."


def _channel_sentence(raw: Any, compared: str) -> str:
    if not isinstance(raw, dict):
        return ""
    name = str(raw.get("name") or "").strip()
    rate = _num(raw.get("rate"))
    rate_compared = _num(raw.get("rate_compared"))
    if not name or rate is None or rate_compared is None:
        return ""
    return (
        f"{name} closed {rate:.0%} of the pipeline it created, "
        f"{_against_value(f'{rate_compared:.0%}', compared)}"
    )


def _against_value(shown: str, compared: str) -> str:
    if compared == "last year":
        return f"against {shown} last year"
    if compared in {"the budget", "in the budget"}:
        return f"against {shown} in the budget"
    return f"against {shown} in {compared}"


def _retention_versus_budget(raw: Any, *, linked: bool = False) -> str:
    if not isinstance(raw, dict):
        return ""
    current = _as_percent(_num(raw.get("current")))
    budget = _as_percent(_num(raw.get("budget")))
    if current is None or budget is None:
        return ""
    if abs(current - budget) < 0.05:
        return f"Net dollar retention is in line with the budget of {budget:.1f}%"
    if linked:
        return f"That leaves net dollar retention at {current:.1f}% against a budget of {budget:.1f}%"
    word = "above" if current > budget else "below"
    return f"Net dollar retention of {current:.1f}% is {word} the budget of {budget:.1f}%"


def _conversion(part: Any, whole: Any) -> float | None:
    numerator = _num(part)
    denominator = _num(whole)
    if numerator is None or denominator is None or denominator <= 0:
        return None
    return numerator / denominator * 100


def describe_seasonality(
    current: list[float],
    baseline: list[float],
    labels: list[str],
    *,
    compared_with: str,
    subject: str = "Revenue",
    point_limit: float = 5.0,
) -> dict[str, Any] | None:
    """Whether the monthly path matches the comparison, measured from each series' start.

    Each month is indexed to the first month. The path matches only when every
    later month stays within ``point_limit`` index points. A steeper climb does
    not match, even when each month is a similar share of the year-to-date total.
    """
    if len(current) < 3 or len(current) != len(baseline) or len(current) != len(labels):
        return None
    return {
        "similar": _path_aligns(current, baseline, point_limit),
        "subject": subject,
        "compared_with": compared_with,
        "labels": list(labels),
        "current": list(current),
        "baseline": list(baseline),
    }


def _board_level(subject: str, level: str, compared: str) -> str:
    """The discussion already states the period total. This line is only the shape."""
    than = "the budget" if compared == "in the budget" else "last year"
    if level.startswith("It is running higher"):
        return f"{subject} is running higher than {than}{level[len('It is running higher'):]}"
    if level.startswith("It is running lower"):
        return f"{subject} is running lower than {than}{level[len('It is running lower'):]}"
    if level.startswith("It is "):
        return f"{subject} is {level[len('It is '):]}"
    return ""


def board_path_sentence(raw: Any, money: Money) -> str:
    """Quarters and the month shape for the discussion.

    When the period total is within 10% of the comparison, the lead says the
    period is in line and names both totals. Otherwise the lead is only whether
    the months are running higher or lower, because the section already states
    the period total.
    """
    if not isinstance(raw, dict):
        return ""
    subject = str(raw.get("subject") or "Revenue").strip() or "Revenue"
    compared = str(raw.get("compared_with") or "last year").strip()
    whose = "the budget's path" if compared == "in the budget" else "last year's path"
    if raw.get("similar"):
        return f"{subject} is following {whose}"
    current = [_num(value) for value in raw.get("current") or []]
    baseline = [_num(value) for value in raw.get("baseline") or []]
    labels = [str(label) for label in raw.get("labels") or []]
    if (
        any(value is None for value in current + baseline)
        or not labels
        or len(current) != len(baseline)
        or len(current) != len(labels)
    ):
        return ""
    amounts = [value for value in current if value is not None]
    bases = [value for value in baseline if value is not None]
    total = sum(amounts)
    base_total = sum(bases)
    if _side(total, base_total) == "with":
        than = "the budget" if compared == "in the budget" else "last year"
        lead = (
            f"{subject} is in line with {than} over the period, "
            f"{money(total)} {_against_value(money(base_total), compared)}"
        )
    else:
        lead = _board_level(subject, _level_sentence(labels, amounts, bases), compared)
    bits = [lead]
    bits.extend(_quarter_bits(labels, amounts, bases, compared, money))
    shape = _shape_detail(labels, amounts, bases, compared, money)
    if shape:
        bits.append(shape)
    return ". ".join(bit for bit in bits if bit)


def seasonality_sentence(raw: Any, money: Money) -> str:
    if not isinstance(raw, dict):
        return ""
    subject = str(raw.get("subject") or "Revenue").strip() or "Revenue"
    compared = str(raw.get("compared_with") or "last year").strip()
    whose = "the budget's path" if compared == "in the budget" else "last year's path"
    if raw.get("similar"):
        return f"{subject} is following {whose}"
    current = [_num(value) for value in raw.get("current") or []]
    baseline = [_num(value) for value in raw.get("baseline") or []]
    labels = [str(label) for label in raw.get("labels") or []]
    if (
        any(value is None for value in current + baseline)
        or not labels
        or len(current) != len(baseline)
        or len(current) != len(labels)
    ):
        return ""
    amounts = [value for value in current if value is not None]
    bases = [value for value in baseline if value is not None]
    bits = [f"{subject} is not following {whose}"]
    level = _level_sentence(labels, amounts, bases)
    if level:
        bits.append(level)
    bits.append(_period_sentence(sum(amounts), sum(bases), compared, money))
    bits.extend(_quarter_bits(labels, amounts, bases, compared, money))
    drivers = _driver_sentence(raw.get("drivers"), compared, money)
    if drivers:
        bits.append(drivers)
    shape = _shape_detail(labels, amounts, bases, compared, money)
    if shape:
        bits.append(shape)
    return ". ".join(bits)


def _append_paths(bits: list[str], raw: Any, money: Money) -> None:
    items = raw if isinstance(raw, list) else ([raw] if isinstance(raw, dict) else [])
    for item in items:
        sentence = seasonality_sentence(item, money)
        if sentence:
            bits.append(sentence)


def _standing(now: float, then: float) -> str:
    side = _side(now, then)
    if side == "above":
        return "higher"
    if side == "below":
        return "lower"
    return "in line"


def _level_sentence(labels: list[str], current: list[float], baseline: list[float]) -> str:
    sides = [_side(now, then) for now, then in zip(current, baseline)]
    above = [labels[index] for index, side in enumerate(sides) if side == "above"]
    below = [labels[index] for index, side in enumerate(sides) if side == "below"]
    if above and not below:
        return "It is running higher"
    if below and not above:
        return "It is running lower"
    if not above and not below:
        return ""
    if len(below) <= 2 and len(above) > len(below):
        return f"It is running higher except in {_join(below)}"
    if len(above) <= 2 and len(below) > len(above):
        return f"It is running lower except in {_join(above)}"
    if len(above) <= 3 and len(below) <= 3:
        return f"It is higher in {_join(above)}, and lower in {_join(below)}"
    return f"It is higher in {len(above)} of the {len(sides)} months and lower in {len(below)}"


def _period_sentence(total: float, baseline: float, compared: str, money: Money) -> str:
    return (
        f"Over the period it is {_standing(total, baseline)}, "
        f"{money(total)} {_against_value(money(baseline), compared)}"
    )


def _quarter_bits(
    labels: list[str],
    current: list[float],
    baseline: list[float],
    compared: str,
    money: Money,
) -> list[str]:
    import calendar

    month_index = {name: index for index, name in enumerate(calendar.month_name) if name}
    groups: dict[int, list[int]] = {1: [], 2: [], 3: [], 4: []}
    for index, label in enumerate(labels):
        month = month_index.get(label)
        if month is None:
            return []
        groups[(month - 1) // 3 + 1].append(index)
    names = {1: "First quarter", 2: "Second quarter", 3: "Third quarter", 4: "Fourth quarter"}
    bits: list[str] = []
    for quarter in range(1, 5):
        indexes = groups[quarter]
        if len(indexes) != 3:
            continue
        now = sum(current[index] for index in indexes)
        then = sum(baseline[index] for index in indexes)
        bits.append(
            f"{names[quarter]} is {_standing(now, then)}, "
            f"{money(now)} {_against_value(money(then), compared)}"
        )
    return bits


def _driver_sentence(raw: Any, compared: str, money: Money) -> str:
    ranked: list[tuple[float, str]] = []
    for item in raw or []:
        if not isinstance(item, dict):
            continue
        label = str(item.get("label") or "").strip()
        now = _num(item.get("current"))
        then = _num(item.get("baseline"))
        if not label or now is None or then is None:
            continue
        standing = _standing(now, then)
        if standing == "in line":
            continue
        ranked.append((abs(now - then), f"{label} is {standing}, {money(now)} against {money(then)}"))
    if not ranked:
        return ""
    ranked.sort(key=lambda row: row[0], reverse=True)
    phrases = [phrase if index == 0 else phrase[:1].lower() + phrase[1:] for index, (_, phrase) in enumerate(ranked)]
    if compared == "last year":
        tail = "last year"
    elif compared == "in the budget":
        tail = "in the budget"
    else:
        tail = f"in {compared}"
    return _join(phrases) + " " + tail


def _shape_detail(
    labels: list[str],
    current: list[float],
    baseline: list[float],
    compared: str,
    money: Money,
) -> str:
    peak = max(range(len(current)), key=lambda index: current[index])
    if peak not in (0, len(current) - 1) and current[peak] > current[0] and current[peak] > current[-1]:
        return _hump_detail(labels, current, baseline, compared, peak, money)
    verb = "rose" if current[-1] > current[0] else "fell" if current[-1] < current[0] else "moved"
    if compared == "in the budget":
        tail = f"against a budget of {money(baseline[0])} to {money(baseline[-1])}"
    else:
        tail = f"against {money(baseline[0])} to {money(baseline[-1])} last year"
    return f"It {verb} from {money(current[0])} in {labels[0]} to {money(current[-1])} in {labels[-1]}, {tail}"


def _path_aligns(current: list[float], baseline: list[float], point_limit: float) -> bool:
    if current[0] <= 0 or baseline[0] <= 0:
        return False
    if any(value <= 0 for value in current + baseline):
        return False
    gaps = [abs(now / current[0] - then / baseline[0]) * 100 for now, then in zip(current, baseline)]
    return max(gaps) < point_limit


def _side(now: float, then: float) -> str:
    if abs(then) < 1:
        if abs(now) < 1:
            return "with"
        return "above" if now > 0 else "below"
    gap = (now - then) / abs(then)
    if abs(gap) < 0.10:
        return "with"
    return "above" if now > then else "below"


def _hump_detail(
    labels: list[str],
    current: list[float],
    baseline: list[float],
    compared: str,
    peak: int,
    money: Money,
) -> str:
    sides = [_side(now, then) for now, then in zip(current, baseline)]
    end_high = peak
    while end_high + 1 < len(current) and sides[end_high + 1] != "below":
        end_high += 1
    high = list(range(peak, end_high + 1))
    while len(high) > 1 and sides[high[-1]] != "above":
        high.pop()
    parts = [_month_against(labels[0], current[0], baseline[0], compared, money, opening=True)]
    if len(high) == 1:
        parts.append(_month_against(labels[high[0]], current[high[0]], baseline[high[0]], compared, money))
    else:
        names = _join([labels[index] for index in high])
        now = _join([money(current[index]) for index in high])
        then = _join([money(baseline[index]) for index in high])
        parts.append(f"{names} are {now}, against {then} {_against_tail(compared)}")
    if sides[-1] == "below":
        parts.append(_month_against(labels[-1], current[-1], baseline[-1], compared, money))
    return ". ".join(parts)


def _month_against(
    label: str,
    now: float,
    then: float,
    compared: str,
    money: Money,
    *,
    opening: bool = False,
) -> str:
    if compared == "in the budget":
        return f"{label} is {money(now)} against a budget of {money(then)}"
    if opening:
        return f"{label} is {money(now)} against {money(then)} last {label}"
    return f"{label} is {money(now)} against {money(then)} last {label}"


def _against_tail(compared: str) -> str:
    if compared == "in the budget":
        return "in the budget"
    return "last year"


def _in_line(actual: float, plan: float, materiality: float) -> bool:
    return not trips_materiality(actual - plan, base=plan, floor=materiality)


def _as_percent(value: float | None) -> float | None:
    if value is None:
        return None
    if abs(value) <= 3:
        return value * 100
    return value


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number


def _join(parts: list[str]) -> str:
    if not parts:
        return ""
    if len(parts) == 1:
        return parts[0]
    if len(parts) == 2:
        return f"{parts[0]} and {parts[1]}"
    return ", ".join(parts[:-1]) + f", and {parts[-1]}"
