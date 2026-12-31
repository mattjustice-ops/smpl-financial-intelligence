"""Per-request user context from proxy headers (poc-4 membership checks)."""

from __future__ import annotations

import uuid
from contextvars import ContextVar, Token

_request_user_id: ContextVar[uuid.UUID | None] = ContextVar("request_user_id", default=None)
_compare_forecast_version: ContextVar[str | None] = ContextVar("compare_forecast_version", default=None)
_compare_budget_version: ContextVar[str | None] = ContextVar("compare_budget_version", default=None)


def set_request_user_id(user_id: uuid.UUID) -> Token:
    return _request_user_id.set(user_id)


def reset_request_user_id(token: Token) -> None:
    _request_user_id.reset(token)


def get_request_user_id() -> uuid.UUID | None:
    return _request_user_id.get()


def set_compare_versions(forecast: str | None, budget: str | None) -> tuple[Token, Token]:
    """Pin this request's reads to one loaded forecast and one loaded budget.

    None keeps the book currently loaded in the warehouse. ``loaded`` is the
    unnamed book that was already there. A version id reads that version's copy.
    """
    return _compare_forecast_version.set(forecast or None), _compare_budget_version.set(budget or None)


def reset_compare_versions(tokens: tuple[Token, Token]) -> None:
    _compare_forecast_version.reset(tokens[0])
    _compare_budget_version.reset(tokens[1])


def get_compare_forecast_version() -> str | None:
    return _compare_forecast_version.get()


def get_compare_budget_version() -> str | None:
    return _compare_budget_version.get()


def resolve_compare_gl_version(version: str) -> str:
    """Map a live Forecast or Budget ledger onto the comparison copy, when one is selected.

    ``loaded`` is the unnamed book. Its rows stay on the live key, because a load writes a version's own copy.
    """
    if version == "Forecast":
        chosen = _compare_forecast_version.get()
        if chosen and chosen != "loaded":
            return f"Forecast:{chosen}"
    elif version == "Budget":
        chosen = _compare_budget_version.get()
        if chosen and chosen != "loaded":
            return f"Budget:{chosen}"
    return version
