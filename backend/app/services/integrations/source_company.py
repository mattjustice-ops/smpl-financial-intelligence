"""One source system is one customer company.

Campfire, Rillet, and Tabs each get their own company so a signed-in user can open
that profile and review the loaded books. Loads never write the board company.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps.request_context import get_request_user_id
from app.models.organization import Organization
from app.models.user import OrganizationMember, User


def open_source_company(db: Session, *, name: str, slug: str, close_month: str) -> Organization:
    org = db.scalars(select(Organization).where(Organization.slug == slug)).first()
    legacy_name = f"{name} Sandbox"
    if org is None:
        org = Organization(
            name=name,
            slug=slug,
            status="active",
            close_month=close_month,
            plan="enterprise",
        )
        db.add(org)
        db.flush()
    else:
        if org.name in {legacy_name, ""}:
            org.name = name
        if not org.close_month:
            org.close_month = close_month
        if not org.plan:
            org.plan = "enterprise"
        if org.status != "active":
            org.status = "active"
    _grant_signed_in_member(db, org)
    return org


def _grant_signed_in_member(db: Session, org: Organization) -> None:
    user_id = get_request_user_id()
    if user_id is None or db.get(User, user_id) is None:
        return
    existing = db.scalar(
        select(OrganizationMember).where(
            OrganizationMember.organization_id == org.id,
            OrganizationMember.user_id == user_id,
        )
    )
    if existing is None:
        db.add(
            OrganizationMember(
                organization_id=org.id,
                user_id=user_id,
                role="owner",
                status="active",
            )
        )
    elif existing.status != "active":
        existing.status = "active"
        existing.role = existing.role or "owner"
    db.flush()
