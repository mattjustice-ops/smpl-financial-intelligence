"""Campfire and Rillet are their own customer companies."""

from __future__ import annotations

import uuid
from unittest.mock import MagicMock

from app.api.deps.request_context import reset_request_user_id, set_request_user_id
from app.models.organization import Organization
from app.models.user import User
from app.services.integrations.source_company import open_source_company


def test_new_company_uses_the_customer_name() -> None:
    db = MagicMock()
    db.scalars.return_value.first.return_value = None
    db.get.return_value = None
    token = set_request_user_id(uuid.uuid4())
    try:
        org = open_source_company(db, name="Rillet", slug="rillet-sandbox", close_month="2026-06")
    finally:
        reset_request_user_id(token)
    assert org.name == "Rillet"
    assert org.slug == "rillet-sandbox"
    assert org.plan == "enterprise"
    assert org.status == "active"


def test_legacy_sandbox_name_becomes_the_customer_name() -> None:
    existing = Organization(name="Campfire Sandbox", slug="campfire-sandbox", status="active", close_month="2026-06")
    db = MagicMock()
    db.scalars.return_value.first.return_value = existing
    db.get.return_value = None
    org = open_source_company(db, name="Campfire", slug="campfire-sandbox", close_month="2026-06")
    assert org is existing
    assert org.name == "Campfire"


def test_signed_in_user_is_a_member_of_the_source_company() -> None:
    user = User(email="owner@example.com", name="Owner")
    user.id = uuid.uuid4()
    db = MagicMock()
    db.scalars.return_value.first.return_value = None
    db.scalar.return_value = None
    db.get.return_value = user
    token = set_request_user_id(user.id)
    try:
        open_source_company(db, name="Rillet", slug="rillet-sandbox", close_month="2026-06")
    finally:
        reset_request_user_id(token)
    added = [call.args[0] for call in db.add.call_args_list]
    members = [row for row in added if getattr(row, "user_id", None) == user.id]
    assert len(members) == 1
    assert members[0].role == "owner"
    assert members[0].status == "active"
