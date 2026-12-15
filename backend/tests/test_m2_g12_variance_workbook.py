"""The variance workbook quotes the discussion. A dollar that is not on the sheet is left off."""

from __future__ import annotations

import io

from openpyxl import load_workbook

from app.services.reporting.export.mda_variance_package import build_mda_package
from app.services.reporting.statement_commentary import build_statement_commentary, commentary_workbook
from tests.test_statement_commentary import _books, _line, _statement


def test_the_workbook_quotes_the_discussion_and_drops_a_dollar_off_the_sheet() -> None:
    ts, history, bridges = _books()
    june = ts["Actual"]["is"]["2026-06"]
    june["revenue"] = 5_080
    june["gross_profit"] = 5_050
    june["net_income"] = 5_000
    package = build_statement_commentary(close="2026-06", ts=ts, history=history, labor_bridges=bridges)
    revenue = _line(_statement(package, "mom", "income_statement"), "revenue")
    revenue["commentary"] = "Revenue rose $999.00 from a plug."
    built = build_mda_package(package, ts=ts, history=history, entity_name="Acme Analytics")
    mom = next(item for item in built["comparisons"] if item["key"] == "MOM")
    assert mom["summary"]["source"] == "discussion"
    assert "Revenue increased $5.00k" in mom["summary"]["text"]
    assert "$999" not in mom["summary"]["text"]
    row = next(item for item in mom["views"]["IS"]["rows"] if item["nid"] == "revenue")
    assert row["text"] == ""
    book = load_workbook(io.BytesIO(commentary_workbook(package, ts=ts, history=history, entity_name="Acme Analytics")))
    sheet = book["MoM"]
    revenue_row = next(index for index in range(1, sheet.max_row + 1) if sheet.cell(index, 1).value == "Revenue")
    assert str(sheet.cell(revenue_row, 4).value).startswith("=B")
    assert sheet.cell(revenue_row, 7).value in ("", None)
    shown = " ".join(
        str(sheet.cell(index, column).value or "")
        for index in range(1, sheet.max_row + 1)
        for column in range(1, 8)
    )
    assert "$999" not in shown
    assert "Revenue increased $5.00k" in " ".join(
        str(book["Executive summary"].cell(index, 1).value or "")
        for index in range(1, book["Executive summary"].max_row + 1)
    )
