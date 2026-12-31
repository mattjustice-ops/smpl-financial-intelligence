"""A package names the forecast and budget it compared, and a later budget year opens on that forecast."""

import uuid
from types import SimpleNamespace

from app.api.deps.request_context import (
    reset_compare_versions,
    resolve_compare_gl_version,
    set_compare_versions,
)
from app.services.reporting.package_plan import PackagePlans, compare_token, resolve_package_plans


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


def test_the_original_forecast_reads_its_own_rows():
    """``loaded`` is the unnamed book, and its rows are on the live key."""
    tokens = set_compare_versions("loaded", "loaded")
    try:
        assert resolve_compare_gl_version("Forecast") == "Forecast"
        assert resolve_compare_gl_version("Budget") == "Budget"
    finally:
        reset_compare_versions(tokens)


def test_package_reads_the_in_use_plans_from_the_organization():
    org = SimpleNamespace(
        id=uuid.uuid4(),
        active_forecast_version_id=None,
        active_budget_version_id=None,
    )

    class _Rows:
        def first(self):
            return None

    class _Db:
        def scalars(self, _stmt):
            return _Rows()

    plans = resolve_package_plans(_Db(), org, None, None)
    assert plans.differs is False
    assert plans.forecast_name == "Forecast"
    assert plans.budget_name == "Budget"


def test_plan_line_names_both_and_the_year_end():
    plans = PackagePlans("forecast-id", None, "Board 15%", "Operating 20%", True)
    assert plans.line() == (
        "Plans compared: Forecast — Board 15%. "
        "Budget — Operating 20%. "
        "The budget opens on the Board 15% year-end."
    )
    assert plans.file_token().startswith("_")
