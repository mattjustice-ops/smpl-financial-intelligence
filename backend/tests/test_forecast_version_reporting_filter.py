"""Reporting must not mix multiple forecast versions in forecast_* tables."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.models.forecast_version import ForecastVersion
from app.models.organization import Organization
from app.api.deps.request_context import reset_compare_versions, set_compare_versions
from app.services.dashboard.query_utils import fetch_table_rows
from app.services.demo_csv.loader import _delete_org_rows, promote_forecast_tables
from app.services.forecast_version_service import get_active_forecast_version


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
        tables=[Organization.__table__, ForecastVersion.__table__],
    )
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                create table forecast_mrr_waterfall (
                    organization_id text not null,
                    forecast_version_id text,
                    version text,
                    period text,
                    new_arr real
                )
                """
            )
        )
    factory = sessionmaker(bind=engine)
    session = factory()
    yield session
    session.close()


def test_fetch_table_rows_uses_active_forecast_version_only(db_session) -> None:
    org_id = uuid.uuid4()
    v1 = uuid.uuid4()
    v2 = uuid.uuid4()
    org = Organization(
        id=org_id,
        name="Version Co",
        status="active",
        plan="growth",
        active_forecast_version_id=v2,
    )
    db_session.add(org)
    now = datetime.now(timezone.utc)
    db_session.add_all(
        [
            ForecastVersion(
                id=v1,
                organization_id=org_id,
                version_name="V1",
                status="superseded",
                as_of_period="2026-05",
                promoted_at=now.replace(day=1),
                created_at=now.replace(day=1),
                updated_at=now.replace(day=1),
            ),
            ForecastVersion(
                id=v2,
                organization_id=org_id,
                version_name="V2",
                status="final",
                as_of_period="2026-06",
                promoted_at=now,
                created_at=now,
                updated_at=now,
            ),
        ]
    )
    db_session.execute(
        text(
            """
            insert into forecast_mrr_waterfall
            (organization_id, forecast_version_id, version, period, new_arr)
            values
            (:org, :v1, 'Forecast', '2026-07', 100),
            (:org, :v2, 'Forecast', '2026-07', 250),
            (:org, :v2, 'Actual', '2026-07', 999)
            """
        ),
        {"org": str(org_id), "v1": str(v1), "v2": str(v2)},
    )
    db_session.commit()

    rows = fetch_table_rows(db_session, "forecast_mrr_waterfall", org_id)
    assert len(rows) == 1
    assert rows[0]["forecast_version_id"] == str(v2)
    assert float(rows[0]["new_arr"]) == 250.0


def test_compare_selection_reads_that_forecast_only(db_session) -> None:
    org_id = uuid.uuid4()
    v1 = uuid.uuid4()
    v2 = uuid.uuid4()
    org = Organization(id=org_id, name="Compare Co", status="active", plan="growth", active_forecast_version_id=v2)
    db_session.add(org)
    now = datetime.now(timezone.utc)
    db_session.add_all(
        [
            ForecastVersion(
                id=v1,
                organization_id=org_id,
                version_name="6+6F",
                status="superseded",
                as_of_period="2026-06",
                promoted_at=now.replace(day=1),
                created_at=now.replace(day=1),
                updated_at=now.replace(day=1),
            ),
            ForecastVersion(
                id=v2,
                organization_id=org_id,
                version_name="9+3F",
                status="final",
                as_of_period="2026-09",
                promoted_at=now,
                created_at=now,
                updated_at=now,
            ),
        ]
    )
    db_session.execute(
        text(
            """
            insert into forecast_mrr_waterfall
            (organization_id, forecast_version_id, version, period, new_arr)
            values
            (:org, null, 'Forecast', '2026-07', 10),
            (:org, :v1, 'Forecast', '2026-07', 100),
            (:org, :v2, 'Forecast', '2026-07', 250)
            """
        ),
        {"org": str(org_id), "v1": str(v1), "v2": str(v2)},
    )
    db_session.commit()

    tokens = set_compare_versions(str(v1), None)
    try:
        rows = fetch_table_rows(db_session, "forecast_mrr_waterfall", org_id)
    finally:
        reset_compare_versions(tokens)
    assert len(rows) == 1
    assert float(rows[0]["new_arr"]) == 100.0

    tokens = set_compare_versions("loaded", None)
    try:
        loaded = fetch_table_rows(db_session, "forecast_mrr_waterfall", org_id)
    finally:
        reset_compare_versions(tokens)
    assert len(loaded) == 1
    assert float(loaded[0]["new_arr"]) == 10.0


def test_warehouse_load_replaces_only_that_copy(db_session) -> None:
    org_id = uuid.uuid4()
    approved = uuid.uuid4()
    other = uuid.uuid4()
    db_session.execute(
        text(
            """
            insert into forecast_mrr_waterfall
            (organization_id, forecast_version_id, version, period, new_arr)
            values
            (:org, null, 'Forecast', '2026-07', 7),
            (:org, null, 'Forecast', '2026-10', 10),
            (:org, :approved, :copy, '2026-10', 40),
            (:org, :other, :other_copy, '2026-10', 55)
            """
        ),
        {
            "org": str(org_id),
            "approved": str(approved),
            "copy": f"Forecast:{approved}",
            "other": str(other),
            "other_copy": f"Forecast:{other}",
        },
    )
    db_session.commit()

    _delete_org_rows(
        db_session,
        org_id,
        table_name="forecast_mrr_waterfall",
        replace_forecast_copy_version=f"Forecast:{approved}",
    )
    db_session.commit()
    remaining = db_session.execute(
        text("select version, period, new_arr from forecast_mrr_waterfall where organization_id = :org"),
        {"org": str(org_id)},
    ).all()
    assert {(row[0], row[1], row[2]) for row in remaining} == {
        ("Forecast", "2026-07", 7),
        ("Forecast", "2026-10", 10),
        (f"Forecast:{other}", "2026-10", 55),
    }


def test_approve_replace_keeps_the_live_forecast(db_session) -> None:
    org_id = uuid.uuid4()
    approved = uuid.uuid4()
    db_session.execute(
        text(
            """
            insert into forecast_mrr_waterfall
            (organization_id, forecast_version_id, version, period, new_arr)
            values
            (:org, null, 'Forecast', '2026-10', 10),
            (:org, :approved, :copy, '2026-10', 40)
            """
        ),
        {"org": str(org_id), "approved": str(approved), "copy": f"Forecast:{approved}"},
    )
    db_session.commit()

    _delete_org_rows(
        db_session,
        org_id,
        table_name="forecast_mrr_waterfall",
        replace_forecast_copy_version=f"Forecast:{approved}",
    )
    db_session.commit()
    remaining = db_session.execute(
        text("select version, new_arr from forecast_mrr_waterfall where organization_id = :org"),
        {"org": str(org_id)},
    ).all()
    assert {(row[0], row[1]) for row in remaining} == {("Forecast", 10)}


def test_forecast_load_keeps_other_versions(db_session) -> None:
    org_id = uuid.uuid4()
    kept = uuid.uuid4()
    incoming = uuid.uuid4()
    db_session.execute(
        text(
            """
            insert into forecast_mrr_waterfall
            (organization_id, forecast_version_id, version, period, new_arr)
            values
            (:org, :kept, 'Forecast', '2026-07', 100),
            (:org, null, 'Forecast', '2026-07', 10)
            """
        ),
        {"org": str(org_id), "kept": str(kept)},
    )
    db_session.commit()

    _delete_org_rows(
        db_session,
        org_id,
        table_name="forecast_mrr_waterfall",
        replace_forecast_version_id=str(incoming),
    )
    db_session.commit()
    remaining = db_session.execute(
        text("select forecast_version_id, new_arr from forecast_mrr_waterfall where organization_id = :org"),
        {"org": str(org_id)},
    ).all()
    assert {(row[0], row[1]) for row in remaining} == {(str(kept), 100), (None, 10)}


def test_get_active_does_not_fall_back_to_the_latest_load(db_session) -> None:
    org_id = uuid.uuid4()
    older = uuid.uuid4()
    newer = uuid.uuid4()
    org = Organization(id=org_id, name="Fallback Co", status="active", plan="growth")
    db_session.add(org)
    now = datetime.now(timezone.utc)
    db_session.add_all(
        [
            ForecastVersion(
                id=older,
                organization_id=org_id,
                version_name="Older",
                status="final",
                as_of_period="2026-05",
                promoted_at=now.replace(day=1),
                created_at=now.replace(day=1),
                updated_at=now.replace(day=1),
            ),
            ForecastVersion(
                id=newer,
                organization_id=org_id,
                version_name="Newer",
                status="final",
                as_of_period="2026-06",
                promoted_at=now,
                created_at=now,
                updated_at=now,
            ),
        ]
    )
    db_session.commit()

    active = get_active_forecast_version(db_session, org)
    assert active is None


def test_promote_strips_actual_rows(db_session) -> None:
    org_id = uuid.uuid4()
    version_id = uuid.uuid4()
    db_session.add(Organization(id=org_id, name="Promote Co", status="active", plan="growth"))
    db_session.commit()

    # Promote uses physical loader; stub into a simple table via replace semantics
    # by calling promote then reading with SQL (not fetch_table_rows schema sync).
    # Use load path that creates dynamic columns — skip full physical promote on sqlite
    # and unit-test the Actual filter contract by importing the filter loop logic via
    # promote_forecast_tables against an existing forecast_* table.
    with db_session.get_bind().begin() as conn:
        # table already created in fixture
        pass

    # Monkeypatch load_physical_table_rows to capture rows without PG DDL
    captured: dict[str, list[dict[str, str]]] = {}

    def _capture(session, organization_id, *, table_name, rows, filename=None, **_kwargs):  # noqa: ANN001
        captured[table_name] = rows
        return len(rows)

    import app.services.demo_csv.loader as loader

    original = loader.load_physical_table_rows
    loader.load_physical_table_rows = _capture  # type: ignore[assignment]
    try:
        promote_forecast_tables(
            db_session,
            org_id,
            tables={
                "forecast_mrr_waterfall": [
                    {"version": "Actual", "period": "2026-06", "new_arr": "10"},
                    {"version": "Forecast", "period": "2026-07", "new_arr": "20"},
                ]
            },
            forecast_version_id=version_id,
            as_of_period="2026-06",
        )
    finally:
        loader.load_physical_table_rows = original  # type: ignore[assignment]

    rows = captured["forecast_mrr_waterfall"]
    assert len(rows) == 1
    assert rows[0]["version"] == f"Forecast:{version_id}"
    assert rows[0]["forecast_version_id"] == str(version_id)
    assert rows[0]["new_arr"] == "20"


def test_approved_copy_stays_off_the_loaded_book(db_session) -> None:
    org_id = uuid.uuid4()
    approved = uuid.uuid4()
    db_session.add(Organization(id=org_id, name="Loaded Co", status="active", plan="growth"))
    db_session.execute(
        text(
            """
            insert into forecast_mrr_waterfall
            (organization_id, forecast_version_id, version, period, new_arr)
            values
            (:org, null, 'Forecast', '2026-10', 10),
            (:org, :approved, :copy, '2026-10', 40)
            """
        ),
        {"org": str(org_id), "approved": str(approved), "copy": f"Forecast:{approved}"},
    )
    db_session.commit()

    rows = fetch_table_rows(db_session, "forecast_mrr_waterfall", org_id)
    assert len(rows) == 1
    assert float(rows[0]["new_arr"]) == 10.0

    tokens = set_compare_versions(str(approved), None)
    try:
        copy_rows = fetch_table_rows(db_session, "forecast_mrr_waterfall", org_id)
    finally:
        reset_compare_versions(tokens)
    assert len(copy_rows) == 1
    assert float(copy_rows[0]["new_arr"]) == 40.0


def test_approve_writes_the_copy_beside_the_live_forecast(db_session) -> None:
    org_id = uuid.uuid4()
    version_id = uuid.uuid4()
    captured: dict[str, list[dict[str, str]]] = {}

    def _capture(session, organization_id, *, table_name, rows, filename=None, **_kwargs):  # noqa: ANN001
        captured[table_name] = rows
        return len(rows)

    import app.services.demo_csv.loader as loader

    original = loader.load_physical_table_rows
    loader.load_physical_table_rows = _capture  # type: ignore[assignment]
    try:
        promote_forecast_tables(
            db_session,
            org_id,
            tables={"forecast_mrr_waterfall": [{"version": "Forecast", "period": "2026-10", "new_arr": "20"}]},
            forecast_version_id=version_id,
            as_of_period="2026-09",
            row_version=f"Forecast:{version_id}",
        )
    finally:
        loader.load_physical_table_rows = original  # type: ignore[assignment]

    rows = captured["forecast_mrr_waterfall"]
    assert rows[0]["version"] == f"Forecast:{version_id}"
    assert rows[0]["forecast_version_id"] == str(version_id)
