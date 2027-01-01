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
        for row in ws.iter_rows(min_row=4, min_col=18, max_col=29):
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
    assert _cell(arr, "Ending ARR", 17) is None, "a year with months missing has no total"
    people = wb["Headcount"]
    assert [people.cell(r, 1).value for r in range(3, 7)] == ["Finance", "Sales", "Support", "Total"]
    assert _cell(people, "Total", 9) == 20
    income = wb["Income Statement"]
    assert _cell(income, "Gross Margin %", 15) == pytest.approx(0.75)
    assert _cell(income, "Gross Margin %", 19) == pytest.approx(0.75)
    variance = wb["Variance Commentary"]
    assert variance.cell(4, 3).value == pytest.approx(0.06, abs=0.006)


def test_the_deck_cash_flow_has_no_budget_column_without_a_budget() -> None:
    assert _cf_side({"beginning_cash": 5.0, "ending_cash": 5.0, "cfo": 0.0, "net_income": None}) is None
    assert _cf_side({"beginning_cash": 5.0, "ending_cash": 7.0, "cfo": 2.0}) is not None
