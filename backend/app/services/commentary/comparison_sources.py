"""Sources for one discussion comparison.

The executive tabs read this block. It is built from the same statement books,
waterfall series, and year-over-year customer stamp the reporting engine uses.
A missing customer stock is left off. The waterfall is not written in its place.
"""

from __future__ import annotations

from typing import Any

from app.services.commentary.operating_window import board_path_sentence, describe_seasonality, year_to_date_months
from app.services.reporting.statement_commentary import comparison_windows


def arr_window(series: dict | None, periods: list[str]) -> dict[str, float] | None:
    """Sum one waterfall series. Opening is the first beginning; ending is the last ending."""
    if not series or not periods:
        return None
    opening = None
    ending = None
    totals = {"new_business": 0.0, "expansion": 0.0, "reactivation": 0.0, "contraction": 0.0, "churn": 0.0}
    sources = {
        "new_business": "arr_nb",
        "expansion": "arr_exp",
        "reactivation": "arr_react",
        "contraction": "arr_cont",
        "churn": "arr_churn",
    }
    for index, period in enumerate(periods):
        row = series.get(period)
        if not isinstance(row, dict):
            return None
        beginning = _amount(row, "arr_bop")
        end = _amount(row, "arr_eop")
        if beginning is None or end is None:
            return None
        parts: dict[str, float] = {}
        for name, key in sources.items():
            amount = _amount(row, key)
            if amount is None:
                if name == "reactivation":
                    amount = 0.0
                else:
                    return None
            parts[name] = abs(amount) if name in ("contraction", "churn") else amount
        if index == 0:
            opening = beginning
        ending = end
        for name, amount in parts.items():
            totals[name] += amount
    if opening is None or ending is None:
        return None
    window = {"opening": round(opening, 2), "ending": round(ending, 2)}
    window.update({name: round(amount, 2) for name, amount in totals.items()})
    return window


def attach_comparison_sources(
    commentary: dict[str, Any],
    *,
    ts: dict | None,
    history: dict | None,
    workforce: dict | None = None,
    waterfalls: dict[str, dict] | None = None,
    customer_story: str | None = None,
    load_customer_story: bool = True,
    db: Any = None,
    organization_id: Any = None,
) -> None:
    """Stamp each comparison with the sources already built for that window."""
    close = str(commentary.get("close") or "")
    if len(close) < 7:
        return
    books = ts or {}
    prior_books = history or {}
    heads = prior_books.get("heads") if isinstance(prior_books.get("heads"), dict) else {}
    for comparison in commentary.get("comparisons") or []:
        kind = str(comparison.get("id") or "")
        window = next((item for item in comparison_windows(close) if item[0] == kind), None)
        if window is None:
            continue
        _, current_periods, base_periods, scenario, _detail = window
        sources: dict[str, Any] = {}
        if waterfalls is not None:
            current = arr_window(waterfalls.get("Actual"), current_periods)
            base = arr_window(waterfalls.get(scenario), base_periods)
            if current is not None or base is not None:
                sources["arr"] = {"current": current, "base": base}
        if kind == "yoy":
            story = customer_story
            if story is None and load_customer_story and db is not None and organization_id is not None:
                story = _customer_story(db, organization_id, close, comparison)
            if story:
                sources["customer_story"] = story
        elif kind in {"mom", "ytd"} and db is not None and organization_id is not None:
            kept = _retention_composition(db, organization_id, close, kind)
            if kept:
                sources["retention_story"] = kept
        revenue_path, arr_path = _path_parts(
            books,
            prior_books,
            kind,
            close,
            current=sources.get("arr", {}).get("current") if sources.get("arr") else None,
            base=sources.get("arr", {}).get("base") if sources.get("arr") else None,
            waterfalls=waterfalls,
        )
        if revenue_path:
            sources["revenue_path"] = revenue_path
        if arr_path:
            sources["arr_path"] = arr_path
        path = " ".join(part for part in (revenue_path, arr_path) if part)
        if path:
            sources["path_story"] = path
        counted = _headcount(workforce or {}, heads, kind, current_periods, base_periods)
        if counted:
            sources["headcount"] = counted
        if sources:
            comparison["sources"] = sources


def _retention_composition(db: Any, organization_id: Any, close: str, kind: str) -> str:
    """Ending-ARR stock for this comparison. A book that does not foot is left off."""
    from app.services.commentary.customer_comparison import compare_customer_stocks, composition_clause
    from app.services.commentary.revenue_rollup import _subscription_book_rows

    period = (close or "").strip()[:7]
    if kind == "mom":
        prior = _shift_month(period, -1)
    elif kind == "ytd":
        prior = f"{int(period[:4]) - 1:04d}-12" if len(period) == 7 else None
    else:
        prior = None
    if not prior:
        return ""
    current = _subscription_book_rows(db, organization_id, period)
    earlier = _subscription_book_rows(db, organization_id, prior)
    if not current or not earlier:
        return ""
    stamp = compare_customer_stocks(current, earlier, materiality=1)
    return composition_clause(stamp, _discussion_money)


def _customer_story(db: Any, organization_id: Any, close: str, comparison: dict[str, Any]) -> str:
    from app.services.commentary.customer_comparison import customer_comparison_clause
    from app.services.commentary.revenue_rollup import yoy_customer_stamp

    stamp = yoy_customer_stamp(db, organization_id, close, 10_000)
    if not stamp:
        return ""
    revenue = _statement_line(comparison, "revenue")
    return customer_comparison_clause(
        stamp,
        revenue_current=revenue.get("current"),
        revenue_prior=revenue.get("comparison_amount"),
        money_fn=_discussion_money,
    )


def _statement_line(comparison: dict[str, Any], line_id: str) -> dict[str, Any]:
    for statement in comparison.get("statements") or []:
        if statement.get("id") != "income_statement":
            continue
        for line in statement.get("lines") or []:
            if line.get("id") == line_id:
                return line
    return {}


def _monthly(ts: dict, history: dict, periods: list[str], scenario: str) -> list[float] | None:
    amounts: list[float] = []
    for period in periods:
        block = ((ts.get(scenario) or {}).get("is") or {}) if isinstance(ts.get(scenario), dict) else {}
        row = block.get(period) if isinstance(block, dict) else None
        if (not isinstance(row, dict) or row.get("revenue") is None) and scenario == "Actual":
            row = (history.get("is") or {}).get(period)
        if not isinstance(row, dict) or row.get("revenue") is None:
            return None
        amounts.append(float(row["revenue"]))
    return amounts


def _net_new_months(series: dict | None, periods: list[str]) -> list[float] | None:
    if not series:
        return None
    amounts: list[float] = []
    for period in periods:
        row = series.get(period)
        if not isinstance(row, dict):
            return None
        parts = []
        for key in ("arr_nb", "arr_exp", "arr_cont", "arr_churn"):
            amount = _amount(row, key)
            if amount is None:
                return None
            parts.append(amount)
        react = _amount(row, "arr_react") or 0.0
        amounts.append(round(parts[0] + parts[1] + react - abs(parts[2]) - abs(parts[3]), 2))
    return amounts


def _discussion_money(amount: float) -> str:
    """Same dollar voice as the executive discussion: $11.07M / $734.67k."""
    absolute = abs(float(amount))
    if absolute >= 1_000_000:
        body = f"${absolute / 1_000_000:,.2f}M"
    elif absolute >= 1000:
        body = f"${absolute / 1000:,.2f}k"
    else:
        body = f"${absolute:,.2f}"
    return body


def _closed(text: str) -> str:
    text = text.strip().rstrip(".")
    return f"{text}." if text else ""


def _path_parts(
    ts: dict,
    history: dict,
    kind: str,
    close: str,
    *,
    current: dict | None,
    base: dict | None,
    waterfalls: dict | None,
) -> tuple[str, str]:
    """Revenue path and net-new path as separate sentences, in the discussion's dollar voice."""
    if kind not in {"ytd", "budget"}:
        return "", ""
    months = year_to_date_months(close)
    if kind == "budget":
        baseline_months = list(months)
        baseline_scenario = "Budget"
        compared = "in the budget"
        net_new_series = (waterfalls or {}).get("Budget")
    else:
        baseline_months = [f"{int(month[:4]) - 1}{month[4:]}" for month in months]
        baseline_scenario = "Actual"
        compared = "last year"
        net_new_series = (waterfalls or {}).get("Actual")
    revenue = ""
    revenue_now = _monthly(ts, history, months, "Actual")
    revenue_then = _monthly(ts, history, baseline_months, baseline_scenario)
    if revenue_now and revenue_then:
        described = describe_seasonality(
            revenue_now,
            revenue_then,
            [_month_name(month) for month in months],
            compared_with=compared,
            subject="Revenue",
        )
        revenue = _closed(board_path_sentence(described, _discussion_money))
    arr = ""
    if net_new_series is not None:
        now = _net_new_months((waterfalls or {}).get("Actual"), months)
        then = _net_new_months(net_new_series, baseline_months)
        if now and then:
            described = describe_seasonality(
                now,
                then,
                [_month_name(month) for month in months],
                compared_with=compared,
                subject="Net new ARR",
            )
            arr = _closed(board_path_sentence(described, _discussion_money))
    return revenue, arr


def _path_story(
    ts: dict,
    history: dict,
    kind: str,
    close: str,
    *,
    current: dict | None,
    base: dict | None,
    waterfalls: dict | None,
) -> str:
    revenue, arr = _path_parts(
        ts,
        history,
        kind,
        close,
        current=current,
        base=base,
        waterfalls=waterfalls,
    )
    return " ".join(part for part in (revenue, arr) if part)


def _shift_month(period: str, delta: int) -> str | None:
    if len(period) < 7:
        return None
    year = int(period[:4])
    month = int(period[5:7]) + delta
    while month < 1:
        month += 12
        year -= 1
    while month > 12:
        month -= 12
        year += 1
    return f"{year:04d}-{month:02d}"


def _headcount(
    workforce: dict,
    history_heads: dict,
    kind: str,
    current_periods: list[str],
    base_periods: list[str],
) -> dict[str, Any] | None:
    if not current_periods or not base_periods:
        return None
    if kind == "ytd":
        return _ytd_headcount_source(workforce)
    current_period = current_periods[-1]
    base_period = base_periods[-1]
    current = _register_count(workforce, history_heads, current_period)
    if kind == "budget":
        prior = _series_count(workforce, "heads_budget_total", base_period)
        source = "budget"
    elif kind == "forecast":
        prior = None
        source = "payroll_register"
    else:
        prior = _register_count(workforce, history_heads, base_period)
        source = "payroll_register"
    if current is None and prior is None:
        return None
    return {"current": current, "prior": prior, "source": source}


def _ytd_headcount_source(workforce: dict) -> dict[str, Any] | None:
    """Same months this year against last year. December is not the comparison."""
    span = workforce.get("ytd_headcount") if isinstance(workforce, dict) else None
    if not isinstance(span, dict):
        return None
    months = span.get("months")
    current_sum = span.get("current_sum")
    prior_sum = span.get("prior_sum")
    if not months or current_sum is None or prior_sum is None:
        return None
    return {
        "current": current_sum / months,
        "prior": prior_sum / months,
        "current_sum": current_sum,
        "prior_sum": prior_sum,
        "months": months,
        "current_from": span.get("current_from"),
        "current_to": span.get("current_to"),
        "prior_from": span.get("prior_from"),
        "prior_to": span.get("prior_to"),
        "source": "payroll_register",
    }


def _register_count(workforce: dict, history_heads: dict, period: str) -> int | None:
    counted = _series_count(workforce, "heads_total", period)
    if counted is not None:
        return counted
    if history_heads.get(period) is None:
        return None
    return int(history_heads[period])


def _series_count(workforce: dict, key: str, period: str) -> int | None:
    months = workforce.get("months") or []
    totals = workforce.get(key) or []
    if period not in months:
        return None
    index = months.index(period)
    if index >= len(totals) or totals[index] is None:
        return None
    return int(totals[index])


def _month_name(period: str) -> str:
    import calendar

    month = int(period[5:7])
    return calendar.month_name[month] if 1 <= month <= 12 else period


def _amount(row: dict, key: str) -> float | None:
    value = row.get(key)
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
