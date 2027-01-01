"""The MD&A workbook shows what is loaded and nothing else. The template once carried sample numbers into it."""

from __future__ import annotations

import io
import re
from types import SimpleNamespace

import openpyxl
import pytest

from app.services.reporting.export.board_review.from_bundle import _cf_side
from app.services.reporting.export.mda_package_injection import resolve_mda_package_template
from app.services.reporting.export.prompt2_mda_package import build_claude_mda_package_xlsx_bytes
from tests.test_mda_package import _minimal_bundle

MONTHLY = ("ARR Waterfall", "Income Statement", "Cash Forecast", "Cash Flow Statement")
HEADINGS = {"Q2 vs Budget": 4, "Q3 vs Budget": 4, "Variance Commentary": 2, "GTM Review": 2, "Headcount": 2, "Risks & Opportunities": 2}


def _numbers(workbook) -> list[str]:
    """Every cell below the headings that holds a number, a formula, or text with a digit."""
    return [
        f"{ws.title}!{cell.coordinate}={cell.value}"
        for ws in workbook
        if ws.title != "Assumptions & Legend"
        for row in ws.iter_rows(min_row=HEADINGS.get(ws.title, 3) + 1)
        for cell in row
        if cell.value is not None and re.search(r"\d|^=", str(cell.value))
    ]


@pytest.fixture(autouse=True)
def _no_archive(monkeypatch):
    monkeypatch.setattr("app.services.reporting.export.prompt2_mda_package._archive_artifacts", lambda *a, **k: None)


def _workbook(**kwargs):
    bundle = kwargs.pop("bundle", None) or _minimal_bundle()
    data, _source = build_claude_mda_package_xlsx_bytes(bundle, skip_claude=True, **kwargs)
    return openpyxl.load_workbook(io.BytesIO(data))


def _cell(ws, label: str, col: int):
    row = next(r for r in range(1, ws.max_row + 1) if label in str(ws.cell(r, 1).value or ""))
    return ws.cell(row, col).value


def test_the_template_has_no_numbers() -> None:
    assert _numbers(openpyxl.load_workbook(resolve_mda_package_template())) == []


def test_a_company_with_nothing_loaded_gets_a_blank_workbook() -> None:
    left = [n for n in _numbers(_workbook()) if "No budget is loaded for June 2026." not in n and "EOP)" not in n]
    assert left == []


def _wf(scenario: str, period: str, **amounts) -> list:
    return [SimpleNamespace(scenario=scenario, period=period, waterfall_type=k, amount=v) for k, v in amounts.items()]


def _bundle(close: str, *, budget: bool):
    from decimal import Decimal as D

    from app.services.reporting.export.schemas import ReportingBundle

    bundle = _minimal_bundle(as_of_period=close)
    rows, people = [], []
    for scenario in ("Actual", "Budget") if budget else ("Actual",):
        for month in range(1, 8):
            period = f"2026-{month:02d}"
            rows += _wf(scenario, period, beginning=D(1_000_000), new_business=D(50_000), expansion=D(20_000))
            rows += _wf(scenario, period, contraction=D(-5_000), churn=D(-10_000), ending=D(1_055_000))
            for department, count in (("Sales", 10), ("Finance", 4), ("Support", 6)):
                people.append(
                    SimpleNamespace(scenario=scenario, period=period, department=department, headcount=count, open_roles=0)
                )
    return ReportingBundle.model_construct(**{**dict(bundle), "comparison_waterfalls": {"arr": rows}, "headcount": people})


def _books(*, budget: bool) -> dict:
    months = {f"2026-{m:02d}": {"revenue": 2_000_000.0, "gross_profit": 1_500_000.0} for m in range(1, 8)}
    flows = {f"2026-{m:02d}": {"cfo": 300_000.0} for m in range(1, 8)}
    book = {"is": months, "cfs": flows}
    return {"Actual": book, "Budget": book} if budget else {"Actual": book}


def test_actuals_only_leaves_budget_and_forecast_blank() -> None:
    wb = _workbook(bundle=_bundle("2026-07", budget=False), ts_data=_books(budget=False))
    for name in MONTHLY:
        ws = wb[name]
        assert ws.cell(2, 9).value.startswith("FORECAST (Aug")
        for row in ws.iter_rows(min_row=4, min_col=9, max_col=13):
            assert [c.value for c in row if c.value is not None] == []
        for row in ws.iter_rows(min_row=4, min_col=17, max_col=37):
            assert [c.value for c in row if c.value is not None] == []
    budget_tab = wb["Q3 vs Budget"]
    assert _cell(budget_tab, "Net New ARR", 2) == pytest.approx(0.055)
    assert _cell(budget_tab, "Net New ARR", 3) is None
    assert _cell(budget_tab, "Cash from Operations", 2) == pytest.approx(0.3)
    people = wb["Headcount"]
    assert _cell(people, "Total", 8) == 20
    assert _cell(people, "Total", 9) is None


def test_every_arr_movement_and_department_counts() -> None:
    wb = _workbook(bundle=_bundle("2026-07", budget=True), ts_data=_books(budget=True))
    arr = wb["ARR Waterfall"]
    assert _cell(arr, "Net New ARR", 8) == pytest.approx(0.055)
    assert _cell(arr, "+ Reactivation", 8) == 0
    assert _cell(arr, "NRR %", 8) == pytest.approx(1.005)
    assert _cell(arr, "GRR %", 8) == pytest.approx(0.985)
    assert _cell(arr, "Ending ARR", 19) is None, "a year with months missing has no total"
    people = wb["Headcount"]
    assert [people.cell(r, 1).value for r in range(3, 7)] == ["Finance", "Sales", "Support", "Total"]
    assert _cell(people, "Total", 9) == 20
    income = wb["Income Statement"]
    assert _cell(income, "Gross Margin %", 15) == pytest.approx(0.75)
    assert _cell(income, "Gross Margin %", 21) == pytest.approx(0.75)
    variance = wb["Variance Commentary"]
    assert variance.cell(4, 3).value == pytest.approx(0.06, abs=0.006)


LINES = ("+ New Business", "+ Expansion", "+ Reactivation", "- Contraction", "- Churn")


def _year(close: str):
    """A full year of ARR and revenue: Actual through the close, Forecast after it, Budget all year."""
    from decimal import Decimal as D

    from app.services.reporting.export.schemas import ReportingBundle

    year, rows, books = close[:4], [], {"Actual": {"is": {}}, "Forecast": {"is": {}}, "Budget": {"is": {}}}
    for scenario in books:
        opening = D(1_000_000)
        for month in range(1, 13):
            period, added = f"{year}-{month:02d}", D(10_000 * month)
            if scenario == "Budget" or (scenario == "Actual") == (period <= close):
                rows += _wf(scenario, period, beginning=opening, new_business=added, churn=D(-4_000), ending=opening + added - 4_000)
                books[scenario]["is"][period] = {"revenue": 1_000_000.0 * month, "gross_profit": 700_000.0 * month}
            opening += added - 4_000
    bundle = _minimal_bundle(as_of_period=close)
    return ReportingBundle.model_construct(**{**dict(bundle), "comparison_waterfalls": {"arr": rows}, "headcount": []}), books


@pytest.mark.parametrize("close", [f"2026-{m:02d}" for m in range(1, 13)] + ["2027-01", "2027-02"])
def test_every_close_month_adds_up_and_rolls(close: str) -> None:
    bundle, books = _year(close)
    wb = _workbook(bundle=bundle, ts_data=books)
    month, arr, income = int(close[5:]), wb["ARR Waterfall"], wb["Income Statement"]
    assert f"Q{(month + 2) // 3} vs Budget" in wb.sheetnames
    assert arr.cell(2, 2).value == "ACTUALS"
    assert [c for c in range(3, 14) if arr.cell(2, c).value] == ([] if month == 12 else [month + 2])
    for col in range(2, 26):
        moved = sum(_cell(arr, line, col) for line in LINES)
        assert _cell(arr, "Ending ARR", col) == pytest.approx(_cell(arr, "Beginning ARR", col) + moved), (close, col)
    for col in range(3, 14):
        assert _cell(arr, "Beginning ARR", col) == pytest.approx(_cell(arr, "Ending ARR", col - 1)), (close, col)
    totals = {14: range(1, 4), 15: range(4, 7), 16: range(1, 7), 17: range(7, 10), 18: range(10, 13), 19: range(1, 13)}
    for col, months in totals.items():
        assert _cell(income, "Total Revenue", col) == pytest.approx(sum(months)), (close, col)
        assert _cell(income, "Total Revenue", col + 6) == pytest.approx(sum(months)), (close, col)
        assert _cell(income, "Total Revenue", col + 12) == 0
        last = max(months)
        assert arr.cell(3, col).value.endswith("Actual" if last <= month else "Act + FC")
    years = {y for ws in wb for row in ws.iter_rows() for c in row for y in re.findall(r"20\d\d", str(c.value or ""))}
    assert years == {close[:4]}


def test_the_forecast_opens_on_the_month_being_closed(monkeypatch) -> None:
    from decimal import Decimal as D

    from app.services.dashboard.schemas import WaterfallSummaryRow
    from app.services.reporting.export import multi_scenario

    stored = {
        ("arr", "Actual"): {"2026-07": (100, 110), "2026-08": (110, 125)},
        ("arr", "Forecast"): {"2026-08": (110, 120), "2026-09": (120, 128), "2026-10": (128, 131)},
        ("cash_flow", "Forecast"): {"2026-09": (50, 60)},
    }
    kinds = {"arr": ("beginning", "ending"), "cash_flow": ("beginning_cash", "ending_cash")}

    def response(_db, _org, *, waterfall_name, scenario, **_):
        rows = [
            WaterfallSummaryRow(
                organization_id="o", scenario=scenario, period=p, waterfall_name=waterfall_name, waterfall_type=t,
                line_item=t, line_item_order=1, amount=D(v), source_table="t",
            )
            for p, pair in stored.get((waterfall_name, scenario), {}).items()
            for t, v in zip(kinds[waterfall_name], pair)
        ]
        return SimpleNamespace(rows=rows)

    monkeypatch.setattr(multi_scenario, "waterfall_response", response)
    monkeypatch.setattr(
        "app.services.reporting.cash_walk_gl.gl_cash_walk",
        lambda *_a, as_of, **_k: {"2026-09": {"beginning_cash": 70.0, "ending_cash": 80.0}},
    )
    read = multi_scenario.collect_comparison_waterfalls(None, None, start_period="2026-01", end_period="2026-12", as_of="2026-08")
    forecast = {(r.period, r.waterfall_type): float(r.amount) for rows in read.values() for r in rows if r.scenario == "Forecast"}
    assert forecast[("2026-08", "ending")] == 120, "a closed month keeps the forecast as it was made"
    assert (forecast[("2026-09", "beginning")], forecast[("2026-09", "ending")]) == (125, 133)
    assert (forecast[("2026-10", "beginning")], forecast[("2026-10", "ending")]) == (133, 136)
    assert (forecast[("2026-09", "beginning_cash")], forecast[("2026-09", "ending_cash")]) == (70, 80)


def test_the_export_statements_open_on_the_month_being_closed(monkeypatch) -> None:
    from datetime import date

    from app.services.financial_statements import financial_statement_service as service

    asked = []

    def books(_db, _org, scenario, *, roll_from_close=False, as_of=None):
        asked.append((scenario, roll_from_close, as_of))
        return {"2026-09": {"cash": 80.0}}, {"2026-09": {"ending_cash": 80.0}}

    monkeypatch.setattr(service, "gl_balance_sheet_and_cash_flow_by_period", books)
    for kind in ("balance_sheet", "cash_flow"):
        service.statement(
            None, "o", scenario="Forecast", start_period=date(2026, 1, 1), end_period=date(2026, 12, 1),
            statement_type=kind, as_of_period=date(2026, 8, 1),
        )
    assert asked == [("Forecast", True, "2026-08")] * 2


def test_the_deck_cash_flow_has_no_budget_column_without_a_budget() -> None:
    assert _cf_side({"beginning_cash": 5.0, "ending_cash": 5.0, "cfo": 0.0, "net_income": None}) is None
    assert _cf_side({"beginning_cash": 5.0, "ending_cash": 7.0, "cfo": 2.0}) is not None
