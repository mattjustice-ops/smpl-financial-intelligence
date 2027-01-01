"""The forecast and budget a close was finalized with.

Finalize saves both with the month. Opening that month on the board or the close
screens reads the same two, whoever opens it. Reopening the month keeps them.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.models.organization import Organization
from app.services.budget_version_service import budget_compare_choices, get_active_budget_version
from app.services.forecast_version_service import forecast_compare_choices, reporting_forecast_version_id


def _name(choices: list[dict[str, Any]], version_id: str) -> str | None:
    return next((str(c["name"]) for c in choices if c["id"] == version_id), None)


def plans_in_view(db: Session, org: Organization, forecast: str | None, budget: str | None) -> dict[str, str]:
    """The two versions on screen, by id and name. A blank pick is the version in use."""
    active_budget = get_active_budget_version(db, org)
    forecast_id = forecast or reporting_forecast_version_id(db, org) or "loaded"
    budget_id = budget or (str(active_budget.id) if active_budget is not None else "loaded")
    forecast_name = _name(forecast_compare_choices(db, org), forecast_id)
    budget_name = _name(budget_compare_choices(db, org), budget_id)
    if forecast_name is None or budget_name is None:
        raise ValueError("plan_not_loaded")
    return {
        "forecast_version_id": forecast_id,
        "forecast_name": forecast_name,
        "budget_version_id": budget_id,
        "budget_name": budget_name,
    }


def saved_plans(db: Session, organization_id: uuid.UUID, period: str) -> dict[str, Any] | None:
    """What the month was finalized with. None for a month that has not saved them."""
    from app.services.validation_engine import _get_blob, _sections

    plans = _sections(_get_blob(db, organization_id, period)).get("close_plans")
    return plans if isinstance(plans, dict) else None


def plans_for_month(
    db: Session,
    org: Organization,
    period: str,
    *,
    forecast: str | None,
    budget: str | None,
    plans_month: str | None,
    own_forecast: str | None,
    own_budget: str | None,
) -> tuple[str | None, str | None, dict[str, Any] | None]:
    """The forecast and budget to read for ``period``, and what the month saved.

    ``plans_month`` is the finalized month ``forecast`` and ``budget`` were shown for. In that month they stand,
    so another version can still be compared. In any other month the reader's own pick comes back.
    """
    if plans_month and plans_month != period:
        forecast, budget = own_forecast, own_budget
    saved = saved_plans(db, org.id, period)
    if saved is None:
        return forecast, budget, None
    forecast_ids = {c["id"] for c in forecast_compare_choices(db, org)}
    budget_ids = {c["id"] for c in budget_compare_choices(db, org)}
    missing = []
    if saved.get("forecast_version_id") not in forecast_ids:
        missing.append(str(saved.get("forecast_name") or "Forecast"))
    elif plans_month != period:
        forecast = saved["forecast_version_id"]
    if saved.get("budget_version_id") not in budget_ids:
        missing.append(str(saved.get("budget_name") or "Budget"))
    elif plans_month != period:
        budget = saved["budget_version_id"]
    active_budget = get_active_budget_version(db, org)
    if budget == (str(active_budget.id) if active_budget is not None else "loaded"):
        budget = None
    return forecast, budget, {**saved, "missing": missing, "shown_forecast": forecast, "shown_budget": budget}