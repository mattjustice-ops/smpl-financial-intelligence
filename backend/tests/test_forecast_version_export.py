"""A saved forecast version keeps the tables an export reloads into the warehouse."""

from types import SimpleNamespace

from app.services.forecast_version_service import stored_forecast_tables


def test_stored_tables_are_the_saved_forecast_rows() -> None:
    version = SimpleNamespace(
        results={
            "engine": {"ok": True},
            "tables": {
                "forecast_income_statement": [{"period": "2026-09", "revenue": "10"}],
                "forecast_mrr_waterfall": [{"period": "2026-09", "new_arr": "2"}],
            },
        }
    )
    tables = stored_forecast_tables(version)
    assert tables["forecast_income_statement"] == [{"period": "2026-09", "revenue": "10"}]
    assert tables["forecast_mrr_waterfall"][0]["new_arr"] == "2"


def test_stored_tables_ignore_anything_that_is_not_a_forecast_table() -> None:
    version = SimpleNamespace(
        results={"tables": {"notes": [{"a": "1"}], "forecast_balance_sheet": "nope"}}
    )
    assert stored_forecast_tables(version) == {}


def test_missing_tables_export_as_empty() -> None:
    assert stored_forecast_tables(SimpleNamespace(results=None)) == {}
    assert stored_forecast_tables(SimpleNamespace(results={"engine": {}})) == {}
