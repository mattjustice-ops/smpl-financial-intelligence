"""Refresh SMPL_MDA_Package Excel tabs from board_platform_metrics / TS_DATA."""

from __future__ import annotations

import calendar
import re
from copy import copy
from decimal import Decimal
from typing import Any

from app.services.reporting.export.board_period_ytd import _wf_by_period
from app.services.reporting.export.deck_payload_enriched import build_pl_detail_block
from app.services.reporting.export.mda_excel_values import (
    FMT_MONEY_M,
    FMT_PCT,
    FMT_VAR_M,
    budget_qtd_waterfall,
    extend_title_merge,
    numeric_block_from_formatted,
    numeric_horizon_block,
)
from app.services.reporting.export.schemas import ReportingBundle
from app.services.reporting.period_utils import to_period

ZERO = Decimal("0")
MONTH_COL = 2  # column B = Jan

try:
    from openpyxl.cell.cell import MergedCell
except ImportError:  # pragma: no cover
    MergedCell = type(None)  # type: ignore[misc,assignment]


def _resolve_write_cell(ws, row: int, col: int) -> tuple[int, int]:
    cell = ws.cell(row, col)
    if not isinstance(cell, MergedCell):
        return row, col
    for merged in ws.merged_cells.ranges:
        if merged.min_row <= row <= merged.max_row and merged.min_col <= col <= merged.max_col:
            return merged.min_row, merged.min_col
    return row, col


def _set_cell(ws, row: int, col: int, value: Any, *, number_format: str | None = None) -> None:
    row, col = _resolve_write_cell(ws, row, col)
    cell = ws.cell(row, col, value)
    if number_format is not None:
        cell.number_format = number_format


def _company_prefix(bundle: ReportingBundle | None) -> str:
    """The company's name and a separator for a sheet title; blank when the company has no name on record."""
    from app.services.company_profile import company_name

    name = company_name(bundle.company_profile if bundle is not None else None) or (bundle.organization_name if bundle else "")
    return f"{name} · " if name else ""


def _norm_label(text: str) -> str:
    return re.sub(r"^[\s+\-]+", "", str(text or "").strip().lower())


def _to_m(val: Decimal | float | int | None) -> float | None:
    if val is None:
        return None
    v = float(val)
    if v == 0:
        return 0.0
    return round(v / 1_000_000, 6)


# Subtotal blocks in column order: name, first month, last month.
SPANS = (("q1", 0, 3), ("q2", 3, 6), ("h1", 0, 6), ("q3", 6, 9), ("q4", 9, 12), ("fy", 0, 12))
# Column N on: every span for Actual, then Budget, then the dollar variance, then the percent variance.
SUBTOTAL_COLS = {
    f"{name}_{block}": 14 + b * len(SPANS) + i
    for b, block in enumerate(("actual", "budget", "var", "var_pct"))
    for i, (name, _lo, _hi) in enumerate(SPANS)
}
Series = list[Any]


def _year_months(as_of: str) -> list[str]:
    return [f"{as_of[:4]}-{month:02d}" for month in range(1, 13)]


def _on_grid(actual: dict, forecast: dict, budget: dict, as_of: str) -> tuple[Series, Series]:
    """Actual through the close then forecast, beside budget. A month that is not loaded is None, never zero."""
    months = _year_months(as_of)
    return [(actual if p <= as_of else forecast).get(p) for p in months], [budget.get(p) for p in months]


def _arr_series(bundle: ReportingBundle, as_of: str, *types: str, loss: bool = False) -> tuple[Series, Series]:
    books = []
    for scenario in ("Actual", "Forecast", "Budget"):
        found = next((rows for t in types if (rows := _wf_by_period(bundle, "arr", t, scenario))), {})
        books.append({p: (-abs(v) if loss and v is not None else v) for p, v in found.items()})
    return _on_grid(*books, as_of=as_of)


def _book_series(data: dict[str, Any] | None, statement: str | None, field: str, as_of: str) -> tuple[Series, Series]:
    books = []
    for scenario in ("Actual", "Forecast", "Budget"):
        block = (data or {}).get(scenario) or {}
        rows = (block.get(statement) or {}) if statement else block
        books.append({to_period(p): (row or {}).get(field) for p, row in rows.items() if isinstance(row, dict)})
    return _on_grid(*books, as_of=as_of)


def _combine(parts: list[Series], calc) -> Series:
    """Line-by-line arithmetic that stays blank when any part is missing."""
    return [None if any(v is None for v in values) else calc(*values) for values in zip(*parts)]


def _subtotals(values: Series, how: str) -> dict[str, Any]:
    """Each block needs the months it reads. A partial quarter or year is blank, not a smaller total."""
    out: dict[str, Any] = {}
    for name, lo, hi in SPANS:
        part = values[lo:hi]
        if any(v is None for v in part):
            out[name] = None
        elif how == "first":
            out[name] = part[0]
        elif how == "last":
            out[name] = part[-1]
        else:
            out[name] = sum(part)
    return out


def _write_line(
    ws,
    row: int | None,
    series: tuple[Series, Series],
    how: str = "sum",
    *,
    ratio: tuple[dict[str, Any], dict[str, Any]] | None = None,
) -> None:
    """January to December, then the Actual, Budget and variance blocks. ``ratio`` holds a percent line's own subtotals."""
    if not row:
        return
    actual, budget = series
    scale = (lambda v: None if v is None else round(float(v), 6)) if ratio else _to_m
    fmt = FMT_PCT if ratio else FMT_MONEY_M
    for i, value in enumerate(actual):
        _put(ws, row, MONTH_COL + i, scale(value), fmt)
    act_subs, bud_subs = ratio or (_subtotals(actual, how), _subtotals(budget, how))
    for name, _lo, _hi in SPANS:
        act, bud = scale(act_subs[name]), scale(bud_subs[name])
        var = None if act is None or bud is None else act - bud
        _put(ws, row, SUBTOTAL_COLS[f"{name}_actual"], act, fmt)
        _put(ws, row, SUBTOTAL_COLS[f"{name}_budget"], bud, fmt)
        _put(ws, row, SUBTOTAL_COLS[f"{name}_var"], var, FMT_PCT if ratio else FMT_VAR_M)
        _put(ws, row, SUBTOTAL_COLS[f"{name}_var_pct"], None if ratio or var is None or not bud else var / abs(bud), FMT_PCT)


def _put(ws, row: int, col: int, value: Any, number_format: str) -> None:
    """Write the value even when it is blank, so nothing already in the cell shows through."""
    row, col = _resolve_write_cell(ws, row, col)
    ws.cell(row, col).value = value
    ws.cell(row, col).number_format = number_format


def _label_months(ws, as_of: str) -> None:
    """Put the Actual and Forecast bands, colors and subtotal headings on this close's months."""
    close = int(as_of[5:7])
    styles = {r: (copy(ws.cell(r, 2)._style), copy(ws.cell(r, 8)._style)) for r in range(2, ws.max_row + 1)}
    for merged in list(ws.merged_cells.ranges):
        if merged.min_row == 2 and merged.min_col in (2, 8):
            ws.unmerge_cells(str(merged))
    for r, (actual, forecast) in styles.items():
        for month in range(1, 13):
            cell = ws.cell(r, MONTH_COL + month - 1)
            if not isinstance(cell, MergedCell):
                cell._style = copy(actual if month <= close else forecast)
                if r == 2:
                    cell.value = None
    ws.cell(2, MONTH_COL).value = "ACTUALS"
    ws.merge_cells(start_row=2, end_row=2, start_column=MONTH_COL, end_column=MONTH_COL + close - 1)
    if close < 12:
        first = f"{calendar.month_abbr[close + 1]}\u2013Dec" if close < 11 else "Dec"
        ws.cell(2, MONTH_COL + close).value = f"FORECAST ({first})"
        ws.merge_cells(start_row=2, end_row=2, start_column=MONTH_COL + close, end_column=MONTH_COL + 11)
    for name, _lo, hi in SPANS:
        ws.cell(3, SUBTOTAL_COLS[f"{name}_actual"]).value = f"{name.upper()}\n{'Actual' if hi <= close else 'Act + FC'}"


def loaded_sides(bundle: ReportingBundle, ts_data: dict[str, Any] | None = None) -> dict[str, dict[str, bool]]:
    """Whether the close month has Actual and Budget rows, for each family of lines."""
    as_of = to_period(bundle.as_of_period)
    statements = bundle.comparison_financial_statements or bundle.financial_statements
    income = statements.income_statement.rows if statements else []

    def at_close(rows, scenario: str) -> bool:
        return any(r.scenario == scenario and to_period(str(r.period)[:7]) == as_of for r in rows or [])

    def waterfall(key: str, scenario: str) -> bool:
        if at_close(bundle.comparison_waterfalls.get(key), scenario):
            return True
        own = bundle.executive_flow.waterfalls.get(key) if scenario == "Actual" else None
        return any(to_period(str(r.period)[:7]) == as_of for r in (own.rows if own else []))

    return {
        side: {
            "pl": at_close(income, scenario) or bool((((ts_data or {}).get(scenario) or {}).get("is") or {}).get(as_of)),
            "arr": waterfall("arr", scenario),
            "cash": waterfall("cash_flow", scenario),
            "headcount": at_close(bundle.headcount, scenario),
        }
        for side, scenario in (("actual", "Actual"), ("budget", "Budget"))
    }


def _label_row_map(ws, col: int = 1) -> dict[str, int]:
    out: dict[str, int] = {}
    for r in range(1, ws.max_row + 1):
        val = ws.cell(r, col).value
        if val:
            out[_norm_label(str(val))] = r
    return out


def _find_row(labels: dict[str, int], *needles: str) -> int | None:
    for needle in needles:
        n = _norm_label(needle)
        if n in labels:
            return labels[n]
        for key, row in labels.items():
            if n in key:
                return row
    return None


def _gross_margin(revenue: dict[str, Any], profit: dict[str, Any]) -> dict[str, Any]:
    return {k: None if profit[k] is None or not revenue[k] else profit[k] / revenue[k] for k in revenue}


def refresh_arr_waterfall_sheet(ws, bundle: ReportingBundle, *, as_of: str, month_label: str, year: str) -> None:
    from app.services.warehouse.compile_schedules import retention

    _set_cell(ws, 1, 1, f"{_company_prefix(bundle)}ARR / MRR Waterfall \u00b7 Q{_quarter_num(as_of)} {year} Close \u2014 {month_label} Actuals")
    _label_months(ws, as_of)
    labels = _label_row_map(ws)
    beginning = _arr_series(bundle, as_of, "beginning", "beginning_arr")
    ending = _arr_series(bundle, as_of, "ending", "ending_arr")
    moves = {
        "new business": _arr_series(bundle, as_of, "new_business"),
        "expansion": _arr_series(bundle, as_of, "expansion", "expansion_arr"),
        "reactivation": _arr_series(bundle, as_of, "reactivation", "reactivation_arr"),
        "contraction": _arr_series(bundle, as_of, "contraction", "contraction_arr", loss=True),
        "churn": _arr_series(bundle, as_of, "churn", "churn_arr", loss=True),
    }
    # A month whose ARR is loaded without a row for a movement had none of it.
    moves = {
        name: tuple([ZERO if v is None and opened is not None else v for v, opened in zip(series[i], beginning[i])] for i in (0, 1))
        for name, series in moves.items()
    }
    _write_line(ws, _find_row(labels, "beginning arr"), beginning, "first")
    for needle, series in moves.items():
        _write_line(ws, _find_row(labels, needle), series)
    net_new = tuple(_combine([ending[i], beginning[i]], lambda end, start: end - start) for i in (0, 1))
    _write_line(ws, _find_row(labels, "net new arr"), net_new)
    _write_line(ws, _find_row(labels, "ending arr"), ending, "last")

    def rate(index: int, start, lines: dict[str, Any]):
        if start is None or any(v is None for v in lines.values()):
            return None
        return retention(Decimal(str(start)), {k: abs(Decimal(str(v))) for k, v in lines.items()})[index]

    for needle, index in (("grr %", 0), ("nrr %", 1)):
        monthly, subtotals = [], []
        for side in (0, 1):
            lines = {k: v[side] for k, v in moves.items() if k != "new business"}
            monthly.append([rate(index, beginning[side][m], {k: v[m] for k, v in lines.items()}) for m in range(12)])
            opens = _subtotals(beginning[side], "first")
            sums = {k: _subtotals(v, "sum") for k, v in lines.items()}
            subtotals.append({name: rate(index, opens[name], {k: v[name] for k, v in sums.items()}) for name, _lo, _hi in SPANS})
        _write_line(ws, _find_row(labels, needle), (monthly[0], monthly[1]), ratio=(subtotals[0], subtotals[1]))


def refresh_income_statement_sheet(
    ws,
    bundle: ReportingBundle,
    ts_data: dict[str, Any] | None,
    *,
    as_of: str,
    year: str,
) -> None:
    _set_cell(ws, 1, 1, f"{_company_prefix(bundle)}Income Statement \u00b7 Jan\u2013Dec {year}")
    _label_months(ws, as_of)
    labels = _label_row_map(ws)
    for needle, field in (
        ("total revenue", "revenue"),
        ("subscription rev", "sub_rev"),
        ("services rev", "svc_rev"),
        ("cost of revenue", "cogs"),
        ("gross profit", "gross_profit"),
        ("sales & marketing", "sm"),
        ("research & development", "rd"),
        ("general & administrative", "ga"),
        ("total opex", "total_opex"),
        ("ebitda", "ebitda"),
        ("depreciation & amort", "da"),
        ("operating income", "op_income"),
    ):
        _write_line(ws, _find_row(labels, needle), _book_series(ts_data, "is", field, as_of))
    revenue = _book_series(ts_data, "is", "revenue", as_of)
    profit = _book_series(ts_data, "is", "gross_profit", as_of)
    monthly = tuple([gp / rev if rev and gp is not None else None for rev, gp in zip(revenue[i], profit[i])] for i in (0, 1))
    subtotals = tuple(_gross_margin(_subtotals(revenue[i], "sum"), _subtotals(profit[i], "sum")) for i in (0, 1))
    _write_line(ws, _find_row(labels, "gross margin %"), monthly, ratio=subtotals)


def refresh_cash_forecast_sheet(
    ws,
    cash_bridge_data: dict[str, Any] | None,
    *,
    as_of: str,
    year: str,
    company: str = "",
    cash_floor: Decimal | None = None,
) -> None:
    _set_cell(ws, 1, 1, f"{company}Cash Flow Bridge \u00b7 Jan\u2013Dec {year}")
    _label_months(ws, as_of)
    labels = _label_row_map(ws)

    def line(field: str) -> tuple[Series, Series]:
        return _book_series(cash_bridge_data, None, field, as_of)

    outflows = {
        "payroll": line("payroll"),
        "commissions": line("commission"),
        "vendor": line("vendor"),
        "tax": line("tax"),
        "interest": line("interest"),
        "other operating cash out": line("other_operating"),
        "capital expenditures": line("capex"),
    }
    collections, ending = line("collections"), line("ending_cash")
    _write_line(ws, _find_row(labels, "beginning cash"), line("beginning_cash"), "first")
    _write_line(ws, _find_row(labels, "collections"), collections)
    for needle, series in outflows.items():
        _write_line(ws, _find_row(labels, needle), series)
    total = tuple(_combine([v[i] for v in outflows.values()], lambda *v: sum(v)) for i in (0, 1))
    _write_line(ws, _find_row(labels, "total cash outflows"), total)
    _write_line(
        ws,
        _find_row(labels, "net operating cash flow"),
        tuple(_combine([collections[i], total[i]], lambda cash_in, cash_out: cash_in - cash_out) for i in (0, 1)),
    )
    _write_line(ws, _find_row(labels, "financing"), line("financing"))
    _write_line(ws, _find_row(labels, "ending cash balance"), ending, "last")
    floor = None if cash_floor is None else float(cash_floor)
    floors = tuple([None if floor is None or cash is None else floor for cash in ending[i]] for i in (0, 1))
    _write_line(ws, _find_row(labels, "cash floor"), floors, "last")
    _write_line(
        ws,
        _find_row(labels, "cash headroom"),
        tuple(_combine([ending[i], floors[i]], lambda cash, low: float(cash) - low) for i in (0, 1)),
        "last",
    )


def refresh_cash_flow_statement_sheet(
    ws,
    ts_data: dict[str, Any] | None,
    *,
    as_of: str,
    year: str,
    company: str = "",
) -> None:
    _set_cell(ws, 1, 1, f"{company}Cash Flow Statement (GAAP Indirect Method) \u00b7 Jan\u2013Dec {year}")
    _label_months(ws, as_of)
    labels = _label_row_map(ws)

    def line(field: str) -> tuple[Series, Series]:
        return _book_series(ts_data, "cfs", field, as_of)

    for needle, field, how in (
        ("net income", "net_income", "sum"),
        ("depreciation & amort", "da", "sum"),
        ("change in ar", "chg_ar", "sum"),
        ("change in deferred revenue", "chg_dr", "sum"),
        ("change in ap", "chg_ap", "sum"),
        ("cash from operations", "cfo", "sum"),
        ("capital expenditures", "capex", "sum"),
        ("cash from investing", "cfi", "sum"),
        ("proceeds from financing", "equity_issuance", "sum"),
        ("debt repayments", "debt", "sum"),
        ("cash from financing", "cff", "sum"),
        ("net change in cash", "net_change", "sum"),
        ("beginning cash balance", "beginning_cash", "first"),
        ("ending cash balance", "ending_cash", "last"),
    ):
        _write_line(ws, _find_row(labels, needle), line(field), how)
    other = [
        line(field)
        for field in (
            "sbc",
            "other_non_cash",
            "chg_prepaids",
            "chg_deferred_commissions",
            "chg_other_liab",
            "chg_other_assets",
        )
    ]
    _write_line(
        ws,
        _find_row(labels, "stock comp, prepaids"),
        tuple(_combine([series[i] for series in other], lambda *v: sum(v)) for i in (0, 1)),
    )


def _write_q2_ytd_row(
    ws,
    row: int,
    qtd: dict[str, float | None],
    ytd: dict[str, float | None],
    *,
    is_pct: bool = False,
    sides: dict[str, dict[str, bool]] | None = None,
    family: str = "pl",
) -> None:
    """A side with nothing loaded for the close is blank, and so is its variance."""
    money_fmt = FMT_PCT if is_pct else FMT_MONEY_M
    var_fmt = FMT_PCT if is_pct else FMT_VAR_M
    has_actual = sides is None or sides["actual"][family]
    has_budget = sides is None or sides["budget"][family]
    both = has_actual and has_budget
    for offset, blk in enumerate((qtd, ytd)):
        base = 2 + offset * 4
        _put(ws, row, base, blk.get("actual") if has_actual else None, money_fmt)
        _put(ws, row, base + 1, blk.get("budget") if has_budget else None, money_fmt)
        _put(ws, row, base + 2, blk.get("variance") if both else None, var_fmt)
        _put(ws, row, base + 3, blk.get("var_pct") if both and not is_pct else None, FMT_PCT)


def refresh_q2_vs_budget_sheet(
    ws,
    deck: dict[str, Any],
    bundle: ReportingBundle,
    *,
    ts_data: dict[str, Any] | None,
    as_of: str,
    year: str,
) -> None:
    from app.services.reporting.export.board_period_ytd import rollup_waterfall_metric
    from app.services.reporting.export.board_platform_metrics import (
        ending_arr_at_period,
        gross_margin_pct_horizon,
        rollup_cash,
        rollup_ebitda,
        rollup_revenue,
        _budget_qtd_flow,
        _cash_wf_amount,
    )
    from app.services.reporting.export.metric_registry import compute_net_new_arr
    from app.services.reporting.export.period_views import qtd_periods, ytd_periods

    month = calendar.month_name[int(as_of[5:7])]
    q = _quarter_num(as_of)
    _set_cell(ws, 1, 1, f"{_company_prefix(bundle)}Q{q} {year} Variance Analysis — Actuals vs Budget")
    first = calendar.month_abbr[3 * q - 2]
    last = calendar.month_abbr[int(as_of[5:7])]
    quarter = first if first == last else f"{first}\u2013{last}"
    _set_cell(ws, 2, 1, f"Q{q} {year} ({quarter}) and YTD (Jan\u2013{last}) \u00b7 Prepared by Finance \u00b7 Confidential")
    for offset, heading in enumerate(("Actual", "Budget", "Var $", "Var %")):
        _set_cell(ws, 4, 2 + offset, f"Q{q} {heading}")
    sides = loaded_sides(bundle, ts_data)
    pl_detail = build_pl_detail_block(bundle, ts_data)
    labels = _label_row_map(ws)
    qtd_p = qtd_periods(as_of)
    ytd_p = ytd_periods(as_of)

    rev = rollup_revenue(bundle)
    ebitda = rollup_ebitda(bundle)
    cash = rollup_cash(bundle)
    qtd_rev_bud = _budget_qtd_flow(bundle, "revenue")
    qtd_ebitda_bud = _budget_qtd_flow(bundle, "ebitda")

    is_rows = (
        (
            "total revenue",
            numeric_block_from_formatted((pl_detail.get("qtd") or {}).get("revenue") or {}),
            numeric_block_from_formatted((pl_detail.get("ytd") or {}).get("revenue") or {}),
        ),
        (
            "gross profit",
            numeric_block_from_formatted((pl_detail.get("qtd") or {}).get("gross_profit") or {}),
            numeric_block_from_formatted((pl_detail.get("ytd") or {}).get("gross_profit") or {}),
        ),
        (
            "gross margin %",
            numeric_horizon_block(
                gross_margin_pct_horizon(bundle, qtd_p, "Actual") or ZERO,
                gross_margin_pct_horizon(bundle, qtd_p, "Budget") or ZERO,
                is_pct=True,
            ),
            numeric_horizon_block(
                gross_margin_pct_horizon(bundle, ytd_p, "Actual") or ZERO,
                gross_margin_pct_horizon(bundle, ytd_p, "Budget") or ZERO,
                is_pct=True,
            ),
        ),
        ("sales & marketing", numeric_block_from_formatted((pl_detail.get("qtd") or {}).get("sm") or {}), numeric_block_from_formatted((pl_detail.get("ytd") or {}).get("sm") or {})),
        ("research & development", numeric_block_from_formatted((pl_detail.get("qtd") or {}).get("rd") or {}), numeric_block_from_formatted((pl_detail.get("ytd") or {}).get("rd") or {})),
        ("general & administrative", numeric_block_from_formatted((pl_detail.get("qtd") or {}).get("ga") or {}), numeric_block_from_formatted((pl_detail.get("ytd") or {}).get("ga") or {})),
        ("ebitda", numeric_horizon_block(ebitda.qtd, qtd_ebitda_bud), numeric_horizon_block(ebitda.ytd, ebitda.budget_ytd)),
    )
    for needle, qtd_blk, ytd_blk in is_rows:
        row = _find_row(labels, needle)
        if row:
            _write_q2_ytd_row(ws, row, qtd_blk, ytd_blk, is_pct="margin" in needle, sides=sides)

    arr_act = ending_arr_at_period(bundle, as_of, "Actual")
    arr_bud = ending_arr_at_period(bundle, as_of, "Budget")
    arr_row = _find_row(labels, "ending arr (jun eop)", "ending arr")
    if arr_row:
        eop = numeric_horizon_block(arr_act, arr_bud)
        _set_cell(ws, arr_row, 1, f"Ending ARR ({last} EOP)")
        _write_q2_ytd_row(ws, arr_row, eop, eop, sides=sides, family="arr")

    cash_act = _cash_wf_amount(bundle, as_of, "Actual", "ending_cash", "ending") or cash.current_month
    cash_bud = _cash_wf_amount(bundle, as_of, "Budget", "ending_cash", "ending") or cash.budget_cm
    cash_row = _find_row(labels, "ending cash (jun eop)", "ending cash")
    if cash_row:
        eop = numeric_horizon_block(cash_act, cash_bud)
        _set_cell(ws, cash_row, 1, f"Ending Cash ({last} EOP)")
        _write_q2_ytd_row(ws, cash_row, eop, eop, sides=sides, family="cash")

    cfo_row = _find_row(labels, "cash from operations")
    if cfo_row:

        def cfo(scenario: str, periods: list[str]) -> float | None:
            rows = ((ts_data or {}).get(scenario) or {}).get("cfs") or {}
            values = [(rows.get(to_period(p)) or {}).get("cfo") for p in periods]
            return None if any(v is None for v in values) else sum(values)

        _write_q2_ytd_row(
            ws,
            cfo_row,
            *(numeric_horizon_block(cfo("Actual", periods), cfo("Budget", periods)) for periods in (qtd_p, ytd_p)),
        )

    for needle, wtype in (
        ("new business", "new_business"),
        ("expansion", "expansion"),
        ("reactivation", "reactivation"),
        ("contraction", "contraction"),
        ("churn", "churn"),
    ):
        row = _find_row(labels, needle)
        if not row:
            continue
        rollup = rollup_waterfall_metric(bundle, "arr", wtype, flow=True)
        qtd = numeric_horizon_block(rollup.qtd, budget_qtd_waterfall(bundle, wtype))
        ytd = numeric_horizon_block(rollup.ytd, rollup.budget_ytd)
        _write_q2_ytd_row(ws, row, qtd, ytd, sides=sides, family="arr")
    net_row = _find_row(labels, "net new arr")
    if net_row:
        blocks = (
            numeric_horizon_block(*(sum((compute_net_new_arr(bundle, p, side) for p in periods), ZERO) for side in ("Actual", "Budget")))
            for periods in (qtd_p, ytd_p)
        )
        _write_q2_ytd_row(ws, net_row, *blocks, sides=sides, family="arr")

    extend_title_merge(ws, 12)


def refresh_gtm_review_sheet(ws, channels: list[dict[str, Any]], *, as_of: str, company: str = "") -> None:
    """Volumes for the close month by channel. Rank needs spend by channel, so it is blank without it."""
    _set_cell(
        ws, 1, 1, f"{company}GTM & Marketing Channel Efficiency \u00b7 {calendar.month_name[int(as_of[5:7])]} {as_of[:4]}"
    )
    ranked = sorted((ch["efficiency_x"] for ch in channels if ch.get("efficiency_x") is not None), reverse=True)
    for r, ch in enumerate(channels, start=3):
        spend, pipeline, closed = ch.get("spend_raw"), ch.get("pipeline_raw"), ch.get("closed_won_raw")
        efficiency = ch.get("efficiency_x")
        for col, value in enumerate(
            (
                ch.get("name"),
                None if spend is None else round(spend / 1_000_000, 2),
                None if pipeline is None else round(pipeline / 1_000_000, 2),
                None if closed is None else round(float(closed) / 1_000_000, 2),
                efficiency,
                None if efficiency is None else ranked.index(efficiency) + 1,
            ),
            start=1,
        ):
            if r > 12:
                ws.cell(r, col)._style = copy(ws.cell(3 + (r - 3) % 2, col)._style)
            ws.cell(r, col).value = value
    if not channels:
        ws.cell(3, 1).value = "No channel data is loaded for this month."


def refresh_headcount_sheet(ws, bundle: ReportingBundle, *, as_of: str, year: str) -> None:
    """Every department on file, January through the close, beside the close month's budget."""
    close = int(as_of[5:7])
    month = calendar.month_abbr[close]
    _set_cell(ws, 1, 1, f"{_company_prefix(bundle)}Headcount & Productivity \u00b7 Jan\u2013{calendar.month_name[close]} {year}")
    counts: dict[str, dict[str, dict[int, int]]] = {"Actual": {}, "Budget": {}}
    for row in bundle.headcount:
        period = to_period(str(row.period)[:7])
        if row.scenario not in counts or period[:4] != year:
            continue
        months = counts[row.scenario].setdefault(str(row.department or "Other"), {})
        months[int(period[5:7])] = months.get(int(period[5:7]), 0) + int(Decimal(str(row.headcount or 0)))
    actual, budget = counts["Actual"], counts["Budget"]

    source = {1: 1, **{1 + m: 2 for m in range(1, close)}, 1 + close: 7, 2 + close: 8, 3 + close: 9, 4 + close: 10}
    styles = {(r, c): copy(ws.cell(r, c)._style) for r in (2, 3, 4, 9) for c in range(1, 11)}
    for r in range(2, 10):
        for c in range(1, 15):
            ws.cell(r, c).value = None
    headings = ["Department", *(calendar.month_abbr[m] for m in range(1, close + 1)), f"Bud {month}", "Var", "ARR/Emp"]

    def write(r: int, template_row: int, values: list[Any]) -> None:
        for c, value in enumerate(values, start=1):
            ws.cell(r, c)._style = copy(styles[(template_row, source[c])])
            ws.cell(r, c).value = value

    write(2, 2, headings)
    departments = sorted(set(actual) | set(budget))
    if not departments:
        ws.cell(3, 1).value = "No headcount is loaded."
        return

    def line(name: str, act: dict[int, int], bud: dict[int, int], per_head: float | None) -> list[Any]:
        now, plan = act.get(close), bud.get(close)
        return [name, *(act.get(m) for m in range(1, close + 1)), plan, None if now is None or plan is None else now - plan, per_head]

    def total(side: dict[str, dict[int, int]]) -> dict[int, int]:
        months = {m for values in side.values() for m in values}
        return {m: sum(values.get(m, 0) for values in side.values()) for m in months}

    for i, name in enumerate(departments):
        write(3 + i, 3 + i % 2, line(name, actual.get(name, {}), budget.get(name, {}), None))
    everyone = total(actual)
    arr = next((v for t in ("ending", "ending_arr") if (v := _wf_by_period(bundle, "arr", t, "Actual").get(as_of)) is not None), None)
    per_head = round(float(arr) / everyone[close] / 1000) if arr is not None and everyone.get(close) else None
    last = 3 + len(departments)
    write(last, 9, line("Total", everyone, total(budget), per_head))
    ws.cell(last, 4 + close).number_format = '"$"#,##0"K"'
    extend_title_merge(ws, 4 + close)


def _quarter_num(period: str) -> int:
    return (int(period[5:7]) - 1) // 3 + 1


def refresh_mda_workbook_data(
    workbook: Any,
    bundle: ReportingBundle,
    deck: dict[str, Any],
    *,
    ts_data: dict[str, Any] | None = None,
    cash_bridge_data: dict[str, Any] | None = None,
    channels: list[dict[str, Any]] | None = None,
) -> None:
    """Fill the data tabs from the warehouse. What is not loaded stays blank."""
    from app.services.company_profile import profile_cash_floor

    as_of = bundle.as_of_period
    year = as_of[:4]
    month_label = calendar.month_name[int(as_of[5:7])]
    company = _company_prefix(bundle)
    if "ARR Waterfall" in workbook.sheetnames:
        refresh_arr_waterfall_sheet(workbook["ARR Waterfall"], bundle, as_of=as_of, month_label=month_label, year=year)
    if "Income Statement" in workbook.sheetnames:
        refresh_income_statement_sheet(workbook["Income Statement"], bundle, ts_data, as_of=as_of, year=year)
    if "Cash Forecast" in workbook.sheetnames:
        refresh_cash_forecast_sheet(
            workbook["Cash Forecast"],
            cash_bridge_data,
            as_of=as_of,
            year=year,
            company=company,
            cash_floor=profile_cash_floor(bundle.company_profile),
        )
    if "Cash Flow Statement" in workbook.sheetnames:
        refresh_cash_flow_statement_sheet(workbook["Cash Flow Statement"], ts_data, as_of=as_of, year=year, company=company)
    if "Q2 vs Budget" in workbook.sheetnames:
        refresh_q2_vs_budget_sheet(
            workbook["Q2 vs Budget"],
            deck,
            bundle,
            ts_data=ts_data,
            as_of=as_of,
            year=year,
        )
    if "GTM Review" in workbook.sheetnames:
        refresh_gtm_review_sheet(workbook["GTM Review"], channels or [], as_of=as_of, company=company)
    if "Headcount" in workbook.sheetnames:
        refresh_headcount_sheet(workbook["Headcount"], bundle, as_of=as_of, year=year)
