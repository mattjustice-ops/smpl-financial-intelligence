"""Approval is the reporting gate for forecast and budget versions."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.services.budget_version_service as bvs
import app.services.forecast_version_service as fvs
from app.db.base import Base
from app.models.budget_version import BudgetVersion
from app.models.forecast_version import ForecastVersion
from app.models.organization import Organization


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
    Base.metadata.create_all(
        engine,
        tables=[Organization.__table__, ForecastVersion.__table__, BudgetVersion.__table__],
    )
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


TABLES = {
    "forecast_income_statement": [{"period": "2026-10", "revenue": "1"}],
    "forecast_gl_detail": [
        {
            "period": "2026-10",
            "line_type": "revenue",
            "department": "Revenue",
            "account_number": "4000",
            "account_name": "Subscription Revenue",
            "expense_type": "Revenue",
            "forecast_amount": "1",
        }
    ],
}


def _org(db) -> Organization:
    org = Organization(id=uuid.uuid4(), name="Approve Co", status="active", plan="growth")
    db.add(org)
    db.commit()
    return org


def test_forecast_promote_requires_approval(db_session, monkeypatch) -> None:
    org = _org(db_session)
    monkeypatch.setattr(fvs, "require_org_promoter", lambda db, oid: (org, None))
    monkeypatch.setattr(fvs, "get_organization_or_404", lambda db, oid, module=None: org)
    version = ForecastVersion(
        organization_id=org.id,
        version_name="Draft A",
        status="draft",
        as_of_period="2026-09",
        results={"tables": {"forecast_income_statement": [{"period": "2026-10", "revenue": "1"}]}},
    )
    db_session.add(version)
    db_session.commit()
    with pytest.raises(HTTPException) as exc:
        fvs.promote_forecast_version(db_session, org.id, version.id)
    assert exc.value.status_code == 409
    assert "Approve" in str(exc.value.detail)
    assert db_session.get(ForecastVersion, version.id).status == "draft"
    assert org.active_forecast_version_id is None


def test_an_approved_or_locked_forecast_refuses_changes_until_it_is_unlocked(db_session, monkeypatch) -> None:
    org = _org(db_session)
    monkeypatch.setattr(fvs, "require_org_promoter", lambda db, oid: (org, None))
    monkeypatch.setattr(fvs, "get_organization_or_404", lambda db, oid, module=None: org)
    monkeypatch.setattr(fvs, "resolve_org_reporting_window", lambda db, o, as_of_period=None: ("2026-09", None, None))
    version = ForecastVersion(
        organization_id=org.id, version_name="Draft A", status="draft", as_of_period="2026-09", results={"tables": TABLES}
    )
    db_session.add(version)
    db_session.commit()

    def save():
        return fvs.save_forecast_draft(
            db_session, org.id, version_name="Draft A", tables=TABLES, version_id=version.id
        )

    save()
    assert fvs.lock_forecast_version(db_session, org.id, version.id).status == "locked"
    with pytest.raises(HTTPException) as exc:
        save()
    assert exc.value.status_code == 409 and "locked" in str(exc.value.detail)
    assert fvs.unlock_forecast_version(db_session, org.id, version.id).status == "draft"
    save()

    approved = fvs.approve_forecast_version(db_session, org.id, version.id)
    assert approved.status == "locked" and approved.approved_at is not None
    with pytest.raises(HTTPException):
        save()
    opened = fvs.unlock_forecast_version(db_session, org.id, version.id)
    assert opened.approved_at is None
    with pytest.raises(HTTPException) as exc:
        fvs.promote_forecast_version(db_session, org.id, version.id)
    assert "Approve" in str(exc.value.detail)


def test_a_loaded_forecast_cannot_be_unlocked(db_session, monkeypatch) -> None:
    org = _org(db_session)
    monkeypatch.setattr(fvs, "require_org_promoter", lambda db, oid: (org, None))
    monkeypatch.setattr(fvs, "get_organization_or_404", lambda db, oid, module=None: org)
    now = datetime.now(timezone.utc)
    version = ForecastVersion(
        organization_id=org.id, version_name="Loaded", status="final", as_of_period="2026-09", approved_at=now, promoted_at=now
    )
    db_session.add(version)
    db_session.commit()
    with pytest.raises(HTTPException) as exc:
        fvs.unlock_forecast_version(db_session, org.id, version.id)
    assert exc.value.status_code == 409
    assert db_session.get(ForecastVersion, version.id).approved_at is not None


def test_forecast_approve_locks_and_writes_nothing_until_load(db_session, monkeypatch) -> None:
    org = _org(db_session)
    active_id = uuid.uuid4()
    org.active_forecast_version_id = active_id
    db_session.add(org)
    monkeypatch.setattr(fvs, "require_org_promoter", lambda db, oid: (org, None))
    monkeypatch.setattr(fvs, "get_organization_or_404", lambda db, oid, module=None: org)
    calls: dict = {}

    def _tables(db, organization_id, *, tables, forecast_version_id, as_of_period, row_version=None):  # noqa: ANN001
        calls["tables"] = forecast_version_id
        calls["row_version"] = row_version
        return {"forecast_income_statement": 1}

    def _ledger(db, organization_id, version, tables, **kwargs):  # noqa: ANN001
        calls["ledger"] = version
        return 1

    monkeypatch.setattr(fvs, "promote_forecast_tables", _tables)
    monkeypatch.setattr(fvs, "post_engine_ledger", _ledger)
    monkeypatch.setattr(fvs, "write_version_gl_detail", lambda *args: 1)
    monkeypatch.setattr("app.services.reporting.outlook_cache.forget_outlook", lambda oid: None)
    version = ForecastVersion(
        organization_id=org.id,
        version_name="Draft A",
        status="draft",
        as_of_period="2026-09",
        results={"tables": TABLES},
    )
    db_session.add(version)
    db_session.commit()
    approved = fvs.approve_forecast_version(db_session, org.id, version.id)
    assert approved.approved_at is not None
    assert approved.status == "locked"
    assert calls == {}
    loaded = fvs.promote_forecast_version(db_session, org.id, version.id)
    assert loaded.promoted_at is not None
    assert calls["tables"] == version.id
    assert calls["row_version"] == f"Forecast:{version.id}"
    assert calls["ledger"] == f"Forecast:{version.id}"
    assert db_session.get(Organization, org.id).active_forecast_version_id == active_id


def test_forecast_approve_stops_when_the_version_has_no_accounts_of_its_own(db_session, monkeypatch) -> None:
    org = _org(db_session)
    monkeypatch.setattr(fvs, "require_org_promoter", lambda db, oid: (org, None))
    monkeypatch.setattr(fvs, "get_organization_or_404", lambda db, oid, module=None: org)
    version = ForecastVersion(
        organization_id=org.id,
        version_name="Totals only",
        status="draft",
        as_of_period="2026-09",
        results={"tables": {"forecast_income_statement": [{"period": "2026-10", "revenue": "1"}]}},
    )
    db_session.add(version)
    db_session.commit()
    with pytest.raises(HTTPException) as exc:
        fvs.approve_forecast_version(db_session, org.id, version.id)
    assert exc.value.status_code == 409
    assert "no department and account rows" in str(exc.value.detail)
    assert db_session.get(ForecastVersion, version.id).approved_at is None


def test_budget_save_clears_approval_and_promote_requires_it(db_session, monkeypatch) -> None:
    org = _org(db_session)
    monkeypatch.setattr(bvs, "require_org_promoter", lambda db, oid: (org, None))
    monkeypatch.setattr(bvs, "get_organization_or_404", lambda db, oid: org)
    monkeypatch.setattr(
        bvs,
        "resolve_org_reporting_window",
        lambda db, o, as_of_period=None: ("2026-09", None, None),
    )
    tables = {"budget_income_statement": [{"period": "2027-01", "revenue": "1"}]}
    saved = bvs.save_budget_draft(
        db_session, org.id, version_name="FY2027 Board", budget_year=2027, tables=tables
    )
    saved.approved_at = datetime.now(timezone.utc)
    db_session.add(saved)
    db_session.commit()
    again = bvs.save_budget_draft(
        db_session,
        org.id,
        version_name="FY2027 Board",
        budget_year=2027,
        tables=tables,
        version_id=saved.id,
    )
    assert again.approved_at is None
    with pytest.raises(HTTPException) as exc:
        bvs.promote_budget_version(db_session, org.id, again.id)
    assert exc.value.status_code == 409
    assert "Approve" in str(exc.value.detail)


def test_compare_choices_are_loaded_versions_and_the_book_in_use(db_session, monkeypatch) -> None:
    org = _org(db_session)
    now = datetime.now(timezone.utc)
    approved = ForecastVersion(
        id=uuid.uuid4(),
        organization_id=org.id,
        version_name="Approved and loaded",
        status="final",
        as_of_period="2026-09",
        approved_at=now,
        promoted_at=now,
    )
    not_loaded = ForecastVersion(
        id=uuid.uuid4(),
        organization_id=org.id,
        version_name="Approved, not loaded",
        status="locked",
        as_of_period="2026-09",
        approved_at=now,
    )
    hidden = ForecastVersion(
        id=uuid.uuid4(),
        organization_id=org.id,
        version_name="Unapproved draft",
        status="draft",
        as_of_period="2026-09",
    )
    in_use = ForecastVersion(
        id=uuid.uuid4(),
        organization_id=org.id,
        version_name="Book in use",
        status="final",
        as_of_period="2026-09",
        promoted_at=now,
    )
    org.active_forecast_version_id = in_use.id
    db_session.add_all([approved, not_loaded, hidden, in_use, org])
    db_session.commit()
    monkeypatch.setattr(
        fvs,
        "ledger_version_names",
        lambda db, oid: {f"Forecast:{approved.id}", f"Forecast:{not_loaded.id}", f"Forecast:{in_use.id}"},
    )
    monkeypatch.setattr(fvs, "get_active_forecast_version", lambda db, o: in_use)
    choices = fvs.forecast_compare_choices(db_session, org)
    names = [row["name"] for row in choices]
    assert "Approved and loaded" in names
    assert "Approved, not loaded" not in names
    assert "Book in use" in names
    assert "Unapproved draft" not in names
    approved_choice = next(row for row in choices if row["name"] == "Approved and loaded")
    assert approved_choice["approved"] is True
    in_use_choice = next(row for row in choices if row["name"] == "Book in use")
    assert in_use_choice["in_use"] is True


def test_the_original_forecast_stays_a_choice_and_is_never_the_default(db_session, monkeypatch) -> None:
    org = _org(db_session)
    loaded = ForecastVersion(
        id=uuid.uuid4(),
        organization_id=org.id,
        version_name="Forecast 9 + 3",
        status="final",
        as_of_period="2026-09",
        approved_at=datetime.now(timezone.utc),
        promoted_at=datetime.now(timezone.utc),
    )
    db_session.add_all([loaded, org])
    db_session.commit()
    monkeypatch.setattr(fvs, "ledger_version_names", lambda db, oid: {"Actual", "Forecast", f"Forecast:{loaded.id}"})
    choices = fvs.forecast_compare_choices(db_session, org)
    assert [(row["id"], row["name"], row["in_use"]) for row in choices] == [
        (str(loaded.id), "Forecast 9 + 3", True),
        ("loaded", "Original forecast", False),
    ]
    monkeypatch.setattr(fvs, "ledger_version_names", lambda db, oid: {"Actual", f"Forecast:{loaded.id}"})
    assert [row["id"] for row in fvs.forecast_compare_choices(db_session, org)] == [str(loaded.id)]


def test_forecast_load_writes_the_copy_and_leaves_the_book(db_session, monkeypatch) -> None:
    org = _org(db_session)
    active_id = uuid.uuid4()
    org.active_forecast_version_id = active_id
    db_session.add(org)
    monkeypatch.setattr(fvs, "require_org_promoter", lambda db, oid: (org, None))
    monkeypatch.setattr(fvs, "get_organization_or_404", lambda db, oid, module=None: org)
    calls: dict = {}

    def _tables(db, organization_id, *, tables, forecast_version_id, as_of_period, row_version=None):  # noqa: ANN001
        calls["row_version"] = row_version
        return {"forecast_income_statement": 1}

    def _ledger(db, organization_id, version, tables, **kwargs):  # noqa: ANN001
        calls["ledger"] = version
        return 1

    monkeypatch.setattr(fvs, "promote_forecast_tables", _tables)
    monkeypatch.setattr(fvs, "post_engine_ledger", _ledger)
    monkeypatch.setattr(fvs, "write_version_gl_detail", lambda *args: 1)
    monkeypatch.setattr("app.services.reporting.outlook_cache.forget_outlook", lambda oid: None)
    version = ForecastVersion(
        organization_id=org.id,
        version_name="Q4 Final",
        status="draft",
        as_of_period="2026-09",
        approved_at=datetime.now(timezone.utc),
        results={"tables": TABLES},
    )
    db_session.add(version)
    db_session.commit()
    loaded = fvs.promote_forecast_version(db_session, org.id, version.id)
    assert loaded.promoted_at is not None
    assert loaded.status == "final"
    assert calls["row_version"] == f"Forecast:{version.id}"
    assert calls["ledger"] == f"Forecast:{version.id}"
    assert db_session.get(Organization, org.id).active_forecast_version_id == active_id


def test_budget_load_writes_the_copy_and_leaves_the_book(db_session, monkeypatch) -> None:
    org = _org(db_session)
    active_id = uuid.uuid4()
    org.active_budget_version_id = active_id
    db_session.add(org)
    monkeypatch.setattr(bvs, "require_org_promoter", lambda db, oid: (org, None))
    monkeypatch.setattr(bvs, "get_organization_or_404", lambda db, oid: org)
    monkeypatch.setattr(bvs, "budget_promotion_failures", lambda tables, year: [])
    calls: dict = {}

    def _tables(db, organization_id, *, tables, budget_version_id, as_of_period):  # noqa: ANN001
        calls["tables"] = budget_version_id
        return {"budget_income_statement": 1}

    def _ledger(db, organization_id, version, tables, **kwargs):  # noqa: ANN001
        calls["ledger"] = version
        return 1

    monkeypatch.setattr(bvs, "promote_budget_tables", _tables)
    monkeypatch.setattr(bvs, "post_engine_ledger", _ledger)
    monkeypatch.setattr("app.services.reporting.outlook_cache.forget_outlook", lambda oid: None)
    version = BudgetVersion(
        organization_id=org.id,
        version_name="FY2027 Board",
        status="draft",
        as_of_period="2026-09",
        budget_year=2027,
        approved_at=datetime.now(timezone.utc),
        results={"tables": {"budget_income_statement": [{"period": "2027-01", "revenue": "1"}]}},
    )
    db_session.add(version)
    db_session.commit()
    loaded = bvs.promote_budget_version(db_session, org.id, version.id)
    assert loaded.promoted_at is not None
    assert calls["tables"] == version.id
    assert calls["ledger"] == f"Budget:{version.id}"
    assert db_session.get(Organization, org.id).active_budget_version_id == active_id


def test_version_accounts_are_not_written_to_the_unversioned_detail_table(monkeypatch) -> None:
    """That table has no version and refuses a balance sheet row, which has no department."""
    from app.services.demo_csv import loader

    written: list[str] = []
    monkeypatch.setattr(
        loader,
        "load_physical_table_rows",
        lambda session, org, *, table_name, rows, **kwargs: written.append(table_name) or len(rows),
    )
    loaded = loader.promote_forecast_tables(
        None,
        uuid.uuid4(),
        tables={
            "forecast_income_statement": [{"period": "2026-10", "revenue": "1"}],
            "forecast_gl_detail": [{"period": "2026-10", "account_name": "Cash", "department": ""}],
        },
        forecast_version_id=uuid.uuid4(),
        as_of_period="2026-09",
    )
    assert written == ["forecast_income_statement"]
    assert loaded == {"forecast_income_statement": 1}
