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
    if kind == "budget":
        return _budget_clause(stamp, money)
    if kind in {"ytd", "qoq"}:
        return _trend_clause(stamp, money)
    return ""


def _budget_clause(stamp: dict[str, Any], money: Money) -> str:
    materiality = float(stamp.get("materiality") or 0.0)
    bits: list[str] = []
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
        word = "above" if actual > budget else "below"
        bits.append(f"{label} of {money(actual)} is {word} the budget of {money(budget)}")
    if inline:
        verb = "is" if len(inline) == 1 else "are"
        bits.append(_join(inline) + f" {verb} in line with budget")
    retention = _retention_versus_budget(stamp.get("retention"))
    if retention:
        bits.append(retention)
    marketing = _marketing_versus_budget(stamp.get("marketing"), money, materiality)
    if marketing:
        bits.append(marketing)
    for item in stamp.get("lines") or []:
        sentence = _line_versus_budget(item, money, materiality)
        if sentence:
            bits.append(sentence)
    season = seasonality_sentence(stamp.get("seasonality"))
    if season:
        bits.append(season)
    if not bits:
        return ""
    return ". ".join(bits) + "."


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
    season = seasonality_sentence(stamp.get("seasonality"))
    if season:
        bits.append(season)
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
        parts.append(
            f"{label}, new business is {money(new)} and expansion is {money(expansion)}, "
            f"against new business of {money(new_prior)} and expansion of {money(expansion_prior)} {compared_with}"
        )
    if net is not None and net_prior is not None:
        parts.append(f"Net new ARR is {money(net)}, against {money(net_prior)} {compared_with}")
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
    bits: list[str] = []
    pipeline = _num(raw.get("pipeline_actual"))
    pipeline_budget = _num(raw.get("pipeline_budget"))
    if pipeline is not None and pipeline_budget is not None:
        if _in_line(pipeline, pipeline_budget, materiality):
            bits.append("Pipeline created is in line with budget")
        else:
            word = "above" if pipeline > pipeline_budget else "below"
            bits.append(
                f"Pipeline created of {money(pipeline)} is {word} the budget of {money(pipeline_budget)}"
            )
    conversion = _conversion(raw.get("sql_actual"), raw.get("mql_actual"))
    conversion_budget = _conversion(raw.get("sql_budget"), raw.get("mql_budget"))
    if conversion is not None and conversion_budget is not None:
        if abs(conversion - conversion_budget) < 1:
            bits.append(f"MQL conversion is in line with the budget of {conversion_budget:.0f}%")
        else:
            word = "above" if conversion > conversion_budget else "below"
            bits.append(
                f"MQL conversion of {conversion:.0f}% is {word} the budget of {conversion_budget:.0f}%"
            )
    return ". ".join(bits)


def _retention_versus_budget(raw: Any) -> str:
    if not isinstance(raw, dict):
        return ""
    current = _as_percent(_num(raw.get("current")))
    budget = _as_percent(_num(raw.get("budget")))
    if current is None or budget is None:
        return ""
    if abs(current - budget) < 0.05:
        return f"Net dollar retention is in line with the budget of {budget:.1f}%"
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
    point_limit: float = 3.0,
) -> dict[str, Any] | None:
    """Whether the monthly share of the window matches the comparison shape.

    A month is named only when its share of the window is at least ``point_limit``
    percentage points away from the comparison share. Fewer than three months is
    not a seasonal pattern.
    """
    if len(current) < 3 or len(current) != len(baseline) or len(current) != len(labels):
        return None
    if any(value <= 0 for value in current + baseline):
        return None
    current_total = sum(current)
    baseline_total = sum(baseline)
    worst_index = 0
    worst_gap = 0.0
    shares: list[tuple[float, float]] = []
    for index, (now, then) in enumerate(zip(current, baseline)):
        current_share = now / current_total * 100
        baseline_share = then / baseline_total * 100
        shares.append((current_share, baseline_share))
        gap = abs(current_share - baseline_share)
        if gap > worst_gap:
            worst_gap = gap
            worst_index = index
    current_share, baseline_share = shares[worst_index]
    if worst_gap < point_limit:
        return {"similar": True, "compared_with": compared_with}
    return {
        "similar": False,
        "month": labels[worst_index],
        "current_share": round(current_share, 1),
        "baseline_share": round(baseline_share, 1),
        "compared_with": compared_with,
    }


def seasonality_sentence(raw: Any) -> str:
    if not isinstance(raw, dict):
        return ""
    compared = str(raw.get("compared_with") or "").strip()
    if raw.get("similar"):
        if compared == "in the budget":
            return "Revenue is following the budget's seasonal pattern"
        return "Revenue is following last year's seasonal pattern"
    month = str(raw.get("month") or "").strip()
    current = _num(raw.get("current_share"))
    baseline = _num(raw.get("baseline_share"))
    if not month or current is None or baseline is None or not compared:
        return ""
    return (
        f"{month} is {current:.1f}% of year-to-date revenue, against {baseline:.1f}% {compared}"
    )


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
