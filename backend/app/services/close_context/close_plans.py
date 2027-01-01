"""The forecast and budget a close was finalized with.

Finalize saves both with the month. Opening that month on the board or the close
screens reads the same two, whoever opens it. Reopening the month keeps them.
A company without a forecast, a budget, or both still finalizes. That side is saved blank.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.organization import Organization
from app.services.budget_version_service import budget_compare_choices, get_active_budget_version
from app.services.forecast_version_service import forecast_compare_choices, reporting_forecast_version_id
from app.services.reporting.engine_ledger import ledger_version_names


def _name(choices: list[dict[str, Any]], version_id: str) -> str | None:
    return next((str(c["name"]) for c in choices if c["id"] == version_id), None)


def plans_in_view(db: Session, org: Organization, forecast: str | None, budget: str | None) -> dict[str, str | None]:
    """The two versions on screen, by id and name. A blank pick is the version in use.

    A side the company has not loaded is blank. Only a version that was picked and is gone stops the close.
    """
    books = {name.split(":")[0] for name in ledger_version_names(db, org.id)}
    active_budget = get_active_budget_version(db, org)
    forecast_id = forecast or reporting_forecast_version_id(db, org) or "loaded"
    budget_id = budget or (str(active_budget.id) if active_budget is not None else "loaded")
    forecast_name = _name(forecast_compare_choices(db, org), forecast_id) if "Forecast" in books else None
    budget_name = _name(budget_compare_choices(db, org), budget_id) if "Budget" in books else None
    if ("Forecast" in books and forecast_name is None) or ("Budget" in books and budget_name is None):
        raise ValueError("plan_not_loaded")
    return {
        "forecast_version_id": forecast_id if forecast_name else None,
        "forecast_name": forecast_name,
        "budget_version_id": budget_id if budget_name else None,
        "budget_name": budget_name,
    }


def saved_plans(db: Session, organization_id: uuid.UUID, period: str) -> dict[str, Any] | None:
    """What the month was finalized with. None for a month that has not saved them."""
    from app.services.validation_engine import _get_blob, _sections

    plans = _sections(_get_blob(db, organization_id, period)).get("close_plans")
    return plans if isinstance(plans, dict) else None


def months_finalized_with(db: Session, organization_id: uuid.UUID, forecast_version_id: str) -> list[str]:
    """Closed months that open on this forecast."""
    from app.models.close_context_blob import CloseContextBlob

    # Only the saved plans are read. A month's whole freeze pack is tens of megabytes.
    rows = db.execute(
        select(CloseContextBlob.as_of_period, CloseContextBlob.sections_json["close_plans"]).where(
            CloseContextBlob.organization_id == organization_id
        )
    ).all()
    return sorted(
        str(period)
        for period, plans in rows
        if isinstance(plans, dict) and plans.get("forecast_version_id") == forecast_version_id
    )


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
    if not saved.get("forecast_version_id"):
        pass
    elif saved["forecast_version_id"] not in forecast_ids:
        missing.append(str(saved.get("forecast_name") or "Forecast"))
    elif plans_month != period:
        forecast = saved["forecast_version_id"]
    if not saved.get("budget_version_id"):
        pass
    elif saved["budget_version_id"] not in budget_ids:
        missing.append(str(saved.get("budget_name") or "Budget"))
    elif plans_month != period:
        budget = saved["budget_version_id"]
    active_budget = get_active_budget_version(db, org)
    if budget == (str(active_budget.id) if active_budget is not None else "loaded"):
        budget = None
    return forecast, budget, {**saved, "missing": missing, "shown_forecast": forecast, "shown_budget": budget}