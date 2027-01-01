"""A finalized month opens on the forecast and budget it was finalized with."""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from app.services import validation_engine as ve
from app.services.close_context import close_plans as cp
from app.services.close_context.freeze_blob_service import keep_owner_sections
from tests.test_validation_engine import _blob, _db_with_blob

ORG = SimpleNamespace(id=uuid.uuid4())
JULY = {"forecast_version_id": "loaded", "forecast_name": "Original forecast", "budget_version_id": "b26", "budget_name": "2026 Budget"}


@pytest.fixture()
def books(monkeypatch):
    """The Q4 forecast and the 2026 budget are in use. July was finalized on the original forecast."""
    monkeypatch.setattr(cp, "forecast_compare_choices", lambda db, org: [
        {"id": "q4", "name": "Q4 forecast"}, {"id": "new", "name": "New forecast"}, {"id": "loaded", "name": "Original forecast"}])
    monkeypatch.setattr(cp, "budget_compare_choices", lambda db, org: [
        {"id": "b26", "name": "2026 Budget"}, {"id": "b27", "name": "2027 Budget"}])
    monkeypatch.setattr(cp, "reporting_forecast_version_id", lambda db, org: "q4")
    monkeypatch.setattr(cp, "get_active_budget_version", lambda db, org: SimpleNamespace(id="b26"))
    monkeypatch.setattr(cp, "ledger_version_names", lambda db, org_id: {"Actual", "Forecast", "Forecast:q4", "Budget"})
    saved = {"2026-07": dict(JULY)}
    monkeypatch.setattr(cp, "saved_plans", lambda db, org_id, period: saved.get(period))
    return saved


def _open(period, forecast=None, budget=None, plans_month=None, own_forecast=None, own_budget=None):
    return cp.plans_for_month(None, ORG, period, forecast=forecast, budget=budget, plans_month=plans_month,
                              own_forecast=own_forecast, own_budget=own_budget)


def test_a_finalized_month_opens_on_its_own_versions(books):
    forecast, budget, plans = _open("2026-07")
    assert (forecast, budget) == ("loaded", None)
    assert plans["forecast_name"] == "Original forecast" and plans["missing"] == []
    assert _open("2026-07", forecast="new", budget="b27")[:2] == ("loaded", None)


def test_another_version_can_be_compared_in_that_month(books):
    assert _open("2026-07", forecast="new", plans_month="2026-07", own_forecast=None)[0] == "new"
    assert _open("2026-07", plans_month="2026-07")[0] is None


def test_leaving_the_month_returns_to_the_readers_pick(books):
    assert _open("2026-09", forecast="loaded", plans_month="2026-07") == (None, None, None)
    assert _open("2026-09", forecast="loaded", plans_month="2026-07", own_forecast="new")[0] == "new"
    assert _open("2026-09", forecast="new") == ("new", None, None)


def test_a_saved_version_that_is_gone_is_named(books):
    books["2026-07"]["forecast_version_id"] = "deleted"
    forecast, _, plans = _open("2026-07")
    assert forecast is None
    assert plans["missing"] == ["Original forecast"]


def test_blank_picks_save_the_versions_in_use(books):
    assert cp.plans_in_view(None, ORG, None, None) == {
        "forecast_version_id": "q4", "forecast_name": "Q4 forecast", "budget_version_id": "b26", "budget_name": "2026 Budget"}
    with pytest.raises(ValueError, match="plan_not_loaded"):
        cp.plans_in_view(None, ORG, "not-there", None)


@pytest.mark.parametrize("loaded, kept", [
    ({"Actual"}, (None, None)),
    ({"Actual", "Budget"}, (None, "2026 Budget")),
    ({"Actual", "Forecast"}, ("Q4 forecast", None)),
])
def test_a_company_without_a_forecast_or_budget_still_closes(books, monkeypatch, loaded, kept):
    monkeypatch.setattr(cp, "ledger_version_names", lambda db, org_id: loaded)
    plans = cp.plans_in_view(None, ORG, None, None)
    assert (plans["forecast_name"], plans["budget_name"]) == kept
    status = ve.record_allow(_db_with_blob(_blob()), ORG.id, "2026-07", allowed_by="Owner", plans=plans)
    assert status["allowed"] is True
    books["2026-07"] = plans
    assert _open("2026-07")[2]["missing"] == []


def test_finalize_saves_them_and_reopening_keeps_them():
    db = _db_with_blob(blob := _blob())
    status = ve.record_allow(db, ORG.id, "2026-07", allowed_by="Owner", plans=JULY)
    assert status["close_plans"] == JULY
    assert ve.revoke_allow(db, ORG.id, "2026-07")["close_plans"] == JULY
    rebuilt = {"kpis": True}
    keep_owner_sections(rebuilt, blob.sections_json)
    assert rebuilt["close_plans"] == JULY
