"""Which forecast and budget a package is comparing.

A package reads the versions selected on the screen. When a side is the book
already in use, that side stays on the live ledger. A later budget year opens
on the selected forecast's year-end, because the budget statements continue
from that forecast ledger.
"""

from __future__ import annotations

import re
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Iterator

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.api.deps.request_context import reset_compare_versions, set_compare_versions
from app.models.organization import Organization
from app.services.budget_version_service import get_active_budget_version, get_budget_version
from app.services.forecast_version_service import (
    ORIGINAL_FORECAST_NAME,
    get_active_forecast_version,
    get_forecast_version,
)

_SLUG = re.compile(r"[^A-Za-z0-9]+")


def parse_compare_version_id(value: str | None) -> str | None:
    """Empty keeps the in-use book. ``loaded`` is the unnamed book. Anything else is a version id."""
    text = str(value or "").strip()
    if not text:
        return None
    if text == "loaded":
        return "loaded"
    try:
        return str(uuid.UUID(text))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Unknown version.") from exc


def compare_token(selected: str | None, active_id: str | None) -> str | None:
    """The override to apply. None means read the live ledger."""
    if not selected:
        return None
    if selected == "loaded":
        return None if not active_id else "loaded"
    if active_id and selected == active_id:
        return None
    return selected


@dataclass(frozen=True)
class PackagePlans:
    forecast_id: str | None
    budget_id: str | None
    forecast_name: str
    budget_name: str
    differs: bool

    def line(self) -> str:
        return (
            f"Plans compared: Forecast — {self.forecast_name}. "
            f"Budget — {self.budget_name}. "
            f"The budget opens on the {self.forecast_name} year-end."
        )

    def file_token(self) -> str:
        if not self.differs:
            return ""
        parts = [_slug(self.forecast_name), _slug(self.budget_name)]
        token = "_".join(part for part in parts if part)[:48]
        return f"_{token}" if token else "_selected"


def resolve_package_plans(
    db: Session,
    org: Organization,
    forecast_version_id: str | None,
    budget_version_id: str | None,
) -> PackagePlans:
    """Name the two plans and decide which sides leave the in-use ledger."""
    forecast_selected = parse_compare_version_id(forecast_version_id)
    budget_selected = parse_compare_version_id(budget_version_id)
    active_forecast = get_active_forecast_version(db, org)
    active_budget = get_active_budget_version(db, org)
    forecast_override = compare_token(
        forecast_selected,
        str(active_forecast.id) if active_forecast is not None else None,
    )
    budget_override = compare_token(
        budget_selected,
        str(active_budget.id) if active_budget is not None else None,
    )
    return PackagePlans(
        forecast_id=forecast_override,
        budget_id=budget_override,
        forecast_name=_forecast_name(db, org.id, forecast_override, active_forecast),
        budget_name=_budget_name(db, org.id, budget_override, active_budget),
        differs=forecast_override is not None or budget_override is not None,
    )


@contextmanager
def use_package_plans(plans: PackagePlans) -> Iterator[None]:
    """Read the selected copies. A side that is in use stays on the live ledger."""
    tokens = set_compare_versions(plans.forecast_id, plans.budget_id)
    try:
        yield
    finally:
        reset_compare_versions(tokens)


def collect_selected_mda(
    db: Session,
    organization_id: uuid.UUID,
    *,
    as_of_period: str,
    start_period: str,
    end_period: str,
) -> tuple[Any, dict[str, Any], dict[str, Any], str]:
    """Live books for a plan other than the frozen close.

    The caller is already inside ``use_package_plans``, so a later budget year
    continues from the selected forecast's year-end.
    """
    from app.services.reporting.export.board_commentary_service import copilot_context_blob
    from app.services.reporting.export.board_review.from_bundle import attach_prior_year
    from app.services.reporting.export.data_collector import collect_copilot_bundle
    from app.services.reporting.three_statement_payload import build_cash_bridge_data, build_ts_data

    bundle = collect_copilot_bundle(
        db,
        organization_id,
        scenario="Combined",
        start_period=start_period,
        end_period=end_period,
        as_of_period=as_of_period,
        focus_period=as_of_period,
        lightweight=False,
        include_gl_detail=False,
    )
    try:
        attach_prior_year(db, organization_id, bundle)
    except Exception:
        pass
    bridge = build_cash_bridge_data(
        db,
        organization_id,
        start_period=start_period,
        end_period=end_period,
        as_of=as_of_period,
    )
    ts_data = build_ts_data(
        db,
        organization_id,
        as_of=as_of_period,
        start_period=start_period,
        end_period=end_period,
    )
    context = copilot_context_blob(
        bundle,
        cash_bridge_table=bridge,
        ts_data=ts_data,
        focus_period=as_of_period,
        max_chars=48000,
    )
    return bundle, ts_data, bridge, context


def _forecast_name(db: Session, organization_id: uuid.UUID, override: str | None, active: Any) -> str:
    if override is None:
        return (getattr(active, "version_name", None) or "").strip() or "Forecast"
    if override == "loaded":
        return ORIGINAL_FORECAST_NAME
    row = get_forecast_version(db, organization_id, uuid.UUID(override))
    if row.promoted_at is None:
        raise HTTPException(status_code=400, detail="That forecast has not been loaded.")
    return (row.version_name or "").strip() or "Forecast"


def _budget_name(db: Session, organization_id: uuid.UUID, override: str | None, active: Any) -> str:
    if override is None:
        return (getattr(active, "version_name", None) or "").strip() or "Budget"
    if override == "loaded":
        return "Budget"
    row = get_budget_version(db, organization_id, uuid.UUID(override))
    if row.promoted_at is None:
        raise HTTPException(status_code=400, detail="That budget has not been loaded.")
    return (row.version_name or "").strip() or "Budget"


def _slug(name: str) -> str:
    return _SLUG.sub("_", name).strip("_")[:24]
