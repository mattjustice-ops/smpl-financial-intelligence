"""A package names the forecast and budget it compared, and a later budget year opens on that forecast."""

from app.api.deps.request_context import (
    reset_compare_versions,
    resolve_compare_gl_version,
    set_compare_versions,
)
from app.services.reporting.package_plan import PackagePlans, compare_token


def test_in_use_plan_stays_on_the_live_ledger():
    assert compare_token(None, "active") is None
    assert compare_token("active", "active") is None
    assert compare_token("loaded", None) is None


def test_another_loaded_plan_is_the_override():
    assert compare_token("loaded", "active") == "loaded"
    assert compare_token("other", "active") == "other"


def test_budget_year_reads_the_selected_forecast_year_end():
    tokens = set_compare_versions("forecast-id", "budget-id")
    try:
        assert resolve_compare_gl_version("Forecast") == "Forecast:forecast-id"
        assert resolve_compare_gl_version("Budget") == "Budget:budget-id"
        assert resolve_compare_gl_version("Actual") == "Actual"
    finally:
        reset_compare_versions(tokens)


def test_plan_line_names_both_and_the_year_end():
    plans = PackagePlans("forecast-id", None, "Board 15%", "Operating 20%", True)
    assert plans.line() == (
        "Plans compared: Forecast — Board 15%. "
        "Budget — Operating 20%. "
        "The budget opens on the Board 15% year-end."
    )
    assert plans.file_token().startswith("_")
