"""Deleting a saved forecast removes that copy and leaves the loaded book alone."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.models.close_context_blob import CloseContextBlob
from app.models.forecast_version import ForecastVersion
from app.models.organization import Organization
from app.services.forecast_version_service import delete_forecast_version, save_forecast_draft


@pytest.fixture()
def db_session():
    from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
    from sqlalchemy.ext.compiler import compiles

    @compiles(JSONB, "sqlite")
    def _compile_jsonb_sqlite(_type, compiler, **kw):  # noqa: ANN001
        return compiler.visit_JSON(_type, **kw)

    @compiles(PG_UUID, "sqlite")
    def _compile_uuid_sqlite(_type, compiler, **kw):  # noqa: ANN001
        return "CHAR(36)"

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine, tables=[Organization.__table__, ForecastVersion.__table__, CloseContextBlob.__table__])
    factory = sessionmaker(bind=engine)
    session = factory()
    yield session
    session.close()


def _org_with_versions(db_session):
    org_id = uuid.uuid4()
    draft_id = uuid.uuid4()
    active_id = uuid.uuid4()
    now = datetime.now(timezone.utc)
    org = Organization(
        id=org_id,
        name="Version Co",
        status="active",
        plan="growth",
        active_forecast_version_id=active_id,
    )
    db_session.add(org)
    db_session.add_all(
        [
            ForecastVersion(
                id=draft_id,
                organization_id=org_id,
                version_name="Yesterday draft",
                status="draft",
                as_of_period="2026-09",
                horizon="9p3",
                created_at=now,
                updated_at=now,
            ),
            ForecastVersion(
                id=active_id,
                organization_id=org_id,
                version_name="Loaded forecast",
                status="final",
                as_of_period="2026-09",
                horizon="9p3",
                promoted_at=now,
                created_at=now,
                updated_at=now,
            ),
        ]
    )
    db_session.commit()
    return org_id, draft_id, active_id


def _allow_delete(monkeypatch):
    def promoter(db, organization_id):
        return db.get(Organization, organization_id), uuid.uuid4()

    def org_or_404(db, organization_id, module=None):
        return db.get(Organization, organization_id)

    monkeypatch.setattr("app.services.forecast_version_service.require_org_promoter", promoter)
    monkeypatch.setattr("app.services.forecast_version_service.get_organization_or_404", org_or_404)
    monkeypatch.setattr("app.services.forecast_version_service.ledger_version_names", lambda db, oid: set())
    removed: list = []
    monkeypatch.setattr(
        "app.services.forecast_version_service.remove_forecast_copy", lambda db, oid, version_id: removed.append(version_id)
    )
    return removed


def test_delete_removes_a_draft_and_leaves_the_loaded_forecast(db_session, monkeypatch) -> None:
    org_id, draft_id, active_id = _org_with_versions(db_session)
    _allow_delete(monkeypatch)

    name = delete_forecast_version(db_session, org_id, draft_id)

    assert name == "Yesterday draft"
    assert db_session.get(ForecastVersion, draft_id) is None
    kept = db_session.get(ForecastVersion, active_id)
    assert kept is not None and kept.version_name == "Loaded forecast"
    org = db_session.get(Organization, org_id)
    assert org.active_forecast_version_id == active_id


def test_resave_updates_the_same_draft(db_session, monkeypatch) -> None:
    org_id = uuid.uuid4()
    draft_id = uuid.uuid4()
    now = datetime.now(timezone.utc)
    db_session.add(
        Organization(
            id=org_id,
            name="Version Co",
            status="active",
            plan="growth",
            close_month="2026-09",
        )
    )
    db_session.add(
        ForecastVersion(
            id=draft_id,
            organization_id=org_id,
            version_name="Yesterday draft",
            status="draft",
            as_of_period="2026-09",
            horizon="9p3",
            levers={"nb": 1},
            created_at=now,
            updated_at=now,
        )
    )
    db_session.commit()
    _allow_delete(monkeypatch)

    saved = save_forecast_draft(
        db_session,
        org_id,
        version_name="Yesterday draft",
        as_of_period="2026-09",
        horizon="9p3",
        levers={"nb": 1.1},
        tables={"forecast_income_statement": [{"period": "2026-10", "revenue": 5}]},
        version_id=draft_id,
    )

    assert saved.id == draft_id
    assert saved.levers == {"nb": 1.1}
    rows = list(
        db_session.scalars(select(ForecastVersion).where(ForecastVersion.organization_id == org_id)).all()
    )
    assert len(rows) == 1
    assert rows[0].results["tables"]["forecast_income_statement"][0]["revenue"] == 5


def test_resave_refuses_a_final(db_session, monkeypatch) -> None:
    org_id, _draft_id, active_id = _org_with_versions(db_session)
    org = db_session.get(Organization, org_id)
    org.close_month = "2026-09"
    db_session.commit()
    _allow_delete(monkeypatch)

    with pytest.raises(HTTPException) as raised:
        save_forecast_draft(
            db_session,
            org_id,
            version_name="Loaded forecast",
            as_of_period="2026-09",
            levers={"nb": 1.2},
            version_id=active_id,
        )

    assert raised.value.status_code == 409
    kept = db_session.get(ForecastVersion, active_id)
    assert kept.version_name == "Loaded forecast"


def _loaded_earlier(db_session, org_id):
    now = datetime.now(timezone.utc)
    version = ForecastVersion(
        id=uuid.uuid4(), organization_id=org_id, version_name="Old load", status="final", as_of_period="2026-06",
        approved_at=now, promoted_at=now, created_at=now, updated_at=now,
    )
    db_session.add(version)
    db_session.commit()
    return version.id


def test_delete_removes_an_older_loaded_forecast_and_its_warehouse_copy(db_session, monkeypatch) -> None:
    org_id, draft_id, active_id = _org_with_versions(db_session)
    old_id = _loaded_earlier(db_session, org_id)
    removed = _allow_delete(monkeypatch)

    assert delete_forecast_version(db_session, org_id, old_id) == "Old load"

    assert removed == [old_id]
    assert db_session.get(ForecastVersion, old_id) is None
    assert db_session.get(ForecastVersion, active_id) is not None


def test_delete_refuses_a_forecast_a_closed_month_was_finalized_with(db_session, monkeypatch) -> None:
    org_id, _draft_id, _active_id = _org_with_versions(db_session)
    old_id = _loaded_earlier(db_session, org_id)
    removed = _allow_delete(monkeypatch)
    for month, plan in (("2026-07", str(old_id)), ("2026-08", "loaded")):
        db_session.add(
            CloseContextBlob(
                organization_id=org_id, as_of_period=month, status="COMPLETE",
                sections_json={"close_plans": {"forecast_version_id": plan}},
            )
        )
    db_session.commit()

    with pytest.raises(HTTPException) as raised:
        delete_forecast_version(db_session, org_id, old_id)

    assert raised.value.status_code == 409
    assert "2026-07" in str(raised.value.detail) and "2026-08" not in str(raised.value.detail)
    assert removed == []


def test_delete_refuses_a_locked_draft(db_session, monkeypatch) -> None:
    org_id, draft_id, _active_id = _org_with_versions(db_session)
    db_session.get(ForecastVersion, draft_id).status = "locked"
    db_session.commit()
    _allow_delete(monkeypatch)

    with pytest.raises(HTTPException) as raised:
        delete_forecast_version(db_session, org_id, draft_id)

    assert raised.value.status_code == 409 and "Unlock" in str(raised.value.detail)


def test_delete_refuses_the_forecast_in_use(db_session, monkeypatch) -> None:
    org_id, draft_id, active_id = _org_with_versions(db_session)
    _allow_delete(monkeypatch)

    with pytest.raises(HTTPException) as raised:
        delete_forecast_version(db_session, org_id, active_id)

    assert raised.value.status_code == 409
    assert db_session.get(ForecastVersion, active_id) is not None
    assert db_session.get(ForecastVersion, draft_id) is not None
