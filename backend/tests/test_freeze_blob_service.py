"""Unit tests for freeze blob serve/stale rules (no warehouse required)."""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

from app.services.close_context.freeze_blob_service import (
    FreezeContext,
    get_servable_freeze,
    keep_owner_sections,
)


def test_freeze_context_as_of_iso() -> None:
    built = datetime(2026, 7, 13, 13, 2, tzinfo=timezone.utc)
    ctx = FreezeContext(
        organization_id=__import__("uuid").uuid4(),
        as_of_period="2026-06",
        status="COMPLETE",
        context_text="ARR section…",
        built_at=built,
    )
    assert ctx.context_as_of_iso.startswith("2026-07-13T13:02:00")
    assert ctx.stale is False


def test_get_servable_freeze_none_when_empty() -> None:
    db = MagicMock()
    db.scalars.return_value.first.return_value = None
    assert get_servable_freeze(db, __import__("uuid").uuid4(), "2026-06") is None


def test_get_servable_freeze_marks_stale() -> None:
    built = datetime(2026, 7, 12, 6, 0, tzinfo=timezone.utc)
    row = SimpleNamespace(
        status="STALE",
        context_text="prior COMPLETE text",
        built_at=built,
        validation_status="pass",
        sections_json={"arr": True},
    )
    db = MagicMock()
    db.scalars.return_value.first.return_value = row
    org_id = __import__("uuid").uuid4()
    freeze = get_servable_freeze(db, org_id, "2026-06")
    assert freeze is not None
    assert freeze.stale is True
    assert freeze.status == "STALE"
    assert freeze.context_text == "prior COMPLETE text"
    assert freeze.source == "freeze"


def test_should_auto_freeze_for_validation() -> None:
    from app.services.close_context.freeze_blob_service import should_auto_freeze_for_validation

    assert should_auto_freeze_for_validation("pass") is True
    assert should_auto_freeze_for_validation("warning") is True
    assert should_auto_freeze_for_validation("fail") is False
    assert should_auto_freeze_for_validation(None) is False


def test_schedule_auto_freeze_skips_fail_without_thread() -> None:
    from app.services.close_context.freeze_blob_service import schedule_auto_freeze_after_validation

    db = MagicMock()
    queued = schedule_auto_freeze_after_validation(
        db,
        __import__("uuid").uuid4(),
        validation_status="fail",
        as_of_period="2026-06",
        start_period="2026-01",
        end_period="2026-06",
    )
    assert queued is False


def test_enqueue_freeze_rebuild_is_idempotent(monkeypatch) -> None:
    import uuid

    from app.services.close_context import freeze_blob_service as fbs

    org_id = uuid.uuid4()
    started: list[dict] = []

    def _fake_thread(*, target, kwargs, name, daemon):  # noqa: ANN001
        started.append({"name": name, "kwargs": kwargs})
        return SimpleNamespace(start=lambda: None)

    monkeypatch.setattr(fbs.threading, "Thread", _fake_thread)
    first = fbs.enqueue_freeze_rebuild(
        org_id,
        as_of_period="2026-07",
        start_period="2026-01",
        end_period="2026-12",
        force=True,
    )
    second = fbs.enqueue_freeze_rebuild(
        org_id,
        as_of_period="2026-07",
        start_period="2026-01",
        end_period="2026-12",
        force=True,
    )
    assert first["status"] == "queued"
    assert second["status"] == "queued"
    assert first.get("joined") is not True
    assert second.get("joined") is True
    assert first["started_at"] == second["started_at"]
    assert len(started) == 1
    status = fbs.get_freeze_rebuild_status(org_id, "2026-07")
    assert status["status"] == "queued"
    # Clear so other tests do not see leftover in-process state.
    key = fbs._org_period_key(org_id, "2026-07")
    with fbs._auto_freeze_lock:
        fbs._auto_freeze_state.pop(key, None)


def test_enqueue_freeze_rebuild_stamps_fresh_complete(monkeypatch) -> None:
    import uuid

    from app.services.close_context import freeze_blob_service as fbs

    org_id = uuid.uuid4()
    db = MagicMock()
    monkeypatch.setattr(fbs, "_complete_freeze_is_fresh", lambda *_a, **_k: True)

    def _boom(*_a, **_k):  # noqa: ANN001
        raise AssertionError("thread must not start when stamping")

    monkeypatch.setattr(fbs.threading, "Thread", _boom)
    out = fbs.enqueue_freeze_rebuild(
        org_id,
        as_of_period="2026-07",
        start_period="2026-01",
        end_period="2026-12",
        force=False,
        db=db,
    )
    assert out["status"] == "idle"
    assert out["stamped"] is True


def test_get_freeze_rebuild_status_falls_back_to_blob_metadata() -> None:
    import uuid
    from datetime import datetime, timezone

    from app.services.close_context import freeze_blob_service as fbs

    org_id = uuid.uuid4()
    key = fbs._org_period_key(org_id, "2026-07")
    with fbs._auto_freeze_lock:
        fbs._auto_freeze_state.pop(key, None)
    db = MagicMock()
    db.scalars.return_value.first.return_value = SimpleNamespace(
        metadata_json={
            "freeze_rebuild": {
                "status": "running",
                "started_at": datetime.now(timezone.utc).isoformat(),
                "error": None,
                "stamped": False,
                "message": "Hydrating close pack…",
            }
        }
    )
    status = fbs.get_freeze_rebuild_status(org_id, "2026-07", db=db)
    assert status["status"] == "running"
    assert status["message"] == "Hydrating close pack…"


def test_get_freeze_rebuild_status_clears_when_pack_newer_than_job() -> None:
    import uuid
    from datetime import datetime, timedelta, timezone

    from app.services.close_context import freeze_blob_service as fbs

    org_id = uuid.uuid4()
    key = fbs._org_period_key(org_id, "2026-07")
    started = datetime.now(timezone.utc) - timedelta(hours=2)
    built = datetime.now(timezone.utc) - timedelta(hours=1)
    with fbs._auto_freeze_lock:
        fbs._auto_freeze_state[key] = {
            "status": "running",
            "started_at": started.isoformat(),
            "error": None,
            "stamped": False,
            "message": "Hydrating close pack…",
        }
    db = MagicMock()
    db.scalars.return_value.first.return_value = SimpleNamespace(
        built_at=built,
        sections_json={"mda_reporting_bundle": {"ok": True}},
        metadata_json={},
    )
    status = fbs.get_freeze_rebuild_status(org_id, "2026-07", db=db)
    assert status["status"] == "idle"
    with fbs._auto_freeze_lock:
        assert key not in fbs._auto_freeze_state


def test_enqueue_joins_persisted_running_without_new_thread(monkeypatch) -> None:
    import uuid
    from datetime import datetime, timezone

    from app.services.close_context import freeze_blob_service as fbs

    org_id = uuid.uuid4()
    key = fbs._org_period_key(org_id, "2026-07")
    with fbs._auto_freeze_lock:
        fbs._auto_freeze_state.pop(key, None)
    db = MagicMock()
    monkeypatch.setattr(
        fbs,
        "_read_persisted_rebuild",
        lambda *_a, **_k: {
            "status": "running",
            "started_at": datetime.now(timezone.utc).isoformat(),
            "error": None,
            "stamped": False,
            "message": "Hydrating close pack…",
        },
    )

    def _boom(*_a, **_k):  # noqa: ANN001
        raise AssertionError("must join persisted job")

    monkeypatch.setattr(fbs.threading, "Thread", _boom)
    out = fbs.enqueue_freeze_rebuild(
        org_id,
        as_of_period="2026-07",
        start_period="2026-01",
        end_period="2026-12",
        force=True,
        db=db,
    )
    assert out["status"] == "running"
    assert out.get("joined") is True


def test_user_kickoff_clears_a_stuck_flag_and_starts(monkeypatch) -> None:
    import uuid
    from datetime import datetime, timezone

    from app.services.close_context import freeze_blob_service as fbs

    org_id = uuid.uuid4()
    key = fbs._org_period_key(org_id, "2026-09")
    with fbs._auto_freeze_lock:
        fbs._auto_freeze_state.pop(key, None)
    written: list[object] = []
    started: list[str] = []

    monkeypatch.setattr(
        fbs,
        "_read_persisted_rebuild",
        lambda *_a, **_k: {
            "status": "running",
            "started_at": datetime.now(timezone.utc).isoformat(),
            "error": None,
            "stamped": False,
            "message": "Hydrating close pack…",
        },
    )
    monkeypatch.setattr(
        fbs,
        "_write_persisted_rebuild",
        lambda *_a, **_k: written.append(_a[3] if len(_a) > 3 else None),
    )
    monkeypatch.setattr(fbs, "_complete_freeze_is_fresh", lambda *_a, **_k: True)

    def _fake_thread(*, target, kwargs, name, daemon):  # noqa: ANN001
        started.append(name)
        return SimpleNamespace(start=lambda: None)

    monkeypatch.setattr(fbs.threading, "Thread", _fake_thread)
    out = fbs.enqueue_freeze_rebuild(
        org_id,
        as_of_period="2026-09",
        start_period="2026-01",
        end_period="2026-12",
        force=False,
        db=MagicMock(),
        supersede_stuck=True,
    )
    assert started == ["freeze-rebuild-2026-09"]
    assert written[0] is None
    assert out["status"] == "queued"
    assert out.get("joined") is not True
    with fbs._auto_freeze_lock:
        fbs._auto_freeze_state.pop(key, None)


def test_ready_pack_still_stamps_when_nothing_is_running(monkeypatch) -> None:
    import uuid

    from app.services.close_context import freeze_blob_service as fbs

    org_id = uuid.uuid4()
    key = fbs._org_period_key(org_id, "2026-09")
    with fbs._auto_freeze_lock:
        fbs._auto_freeze_state.pop(key, None)
    monkeypatch.setattr(fbs, "_complete_freeze_is_fresh", lambda *_a, **_k: True)
    monkeypatch.setattr(fbs, "_read_persisted_rebuild", lambda *_a, **_k: None)

    def _boom(*_a, **_k):  # noqa: ANN001
        raise AssertionError("a ready pack must not start a thread")

    monkeypatch.setattr(fbs.threading, "Thread", _boom)
    out = fbs.enqueue_freeze_rebuild(
        org_id,
        as_of_period="2026-09",
        start_period="2026-01",
        end_period="2026-12",
        force=False,
        db=MagicMock(),
        supersede_stuck=True,
    )
    assert out["stamped"] is True
    assert out["status"] == "idle"


def test_user_kickoff_leaves_a_running_pack_alone(monkeypatch) -> None:
    import uuid
    from datetime import datetime, timezone

    from app.services.close_context import freeze_blob_service as fbs

    org_id = uuid.uuid4()
    key = fbs._org_period_key(org_id, "2026-09")
    with fbs._auto_freeze_lock:
        fbs._auto_freeze_state[key] = {
            "status": "running",
            "started_at": datetime.now(timezone.utc).isoformat(),
            "generation": 4,
            "backend_pid": 99,
            "message": "Counting Actual cash for September 2026.",
        }

    def _boom(*_a, **_k):  # noqa: ANN001
        raise AssertionError("a running pack must not be replaced")

    monkeypatch.setattr(fbs.threading, "Thread", _boom)
    monkeypatch.setattr(fbs, "_terminate_freeze_backend", _boom)
    out = fbs.enqueue_freeze_rebuild(
        org_id,
        as_of_period="2026-09",
        start_period="2026-01",
        end_period="2026-12",
        force=True,
        db=MagicMock(),
        supersede_stuck=True,
    )
    assert out["status"] == "running"
    assert out.get("joined") is True
    with fbs._auto_freeze_lock:
        assert fbs._auto_freeze_state[key]["generation"] == 4
        fbs._auto_freeze_state.pop(key, None)


def test_stop_freeze_ends_the_run_and_does_not_start_another(monkeypatch) -> None:
    import uuid
    from datetime import datetime, timezone

    from app.services.close_context import freeze_blob_service as fbs

    org_id = uuid.uuid4()
    key = fbs._org_period_key(org_id, "2026-09")
    stopped: list[int] = []
    written: list[dict] = []
    with fbs._auto_freeze_lock:
        fbs._auto_freeze_state[key] = {
            "status": "running",
            "started_at": datetime.now(timezone.utc).isoformat(),
            "generation": 4,
            "backend_pid": 99,
            "message": "Counting Actual cash for September 2026.",
        }
    monkeypatch.setattr(fbs, "_terminate_freeze_backend", lambda pid: stopped.append(pid))
    monkeypatch.setattr(
        fbs,
        "_read_persisted_rebuild",
        lambda *_a, **_k: {"status": "running", "generation": 4, "backend_pid": 99},
    )
    monkeypatch.setattr(fbs, "_write_persisted_rebuild", lambda *_a, **_k: written.append(_a[3]))

    def _boom(*_a, **_k):  # noqa: ANN001
        raise AssertionError("stop must not start a pack")

    monkeypatch.setattr(fbs.threading, "Thread", _boom)
    out = fbs.stop_freeze_rebuild(org_id, as_of_period="2026-09", db=MagicMock())
    assert stopped == [99]
    assert out["status"] == "idle"
    assert out["message"] == "Stopped. Start the pack again when the books are loaded."
    assert written[0]["generation"] == 5
    assert written[0]["status"] == "idle"
    with fbs._auto_freeze_lock:
        assert fbs._auto_freeze_state[key]["generation"] == 5
        fbs._auto_freeze_state.pop(key, None)


def test_older_freeze_run_cannot_replace_a_newer_flag() -> None:
    import uuid

    from app.services.close_context import freeze_blob_service as fbs

    org_id = uuid.uuid4()
    row = SimpleNamespace(
        metadata_json={
            "freeze_rebuild": {
                "status": "running",
                "generation": 6,
                "message": "Hydrating close pack…",
            }
        }
    )
    db = MagicMock()
    db.scalars.return_value.first.return_value = row
    fbs._write_persisted_rebuild(
        db,
        org_id,
        "2026-09",
        None,
        generation=5,
    )
    assert row.metadata_json["freeze_rebuild"]["generation"] == 6
    db.commit.assert_not_called()


def test_refreeze_keeps_wording_and_clears_reviews() -> None:
    sections: dict = {"kpis": True}
    keep_owner_sections(
        sections,
        {
            "validation_allow": {"allowed": True},
            "mapping_queue": [
                {"account_id": "4000", "status": "mapped"},
                {"account_id": "6105", "name": "AI Infrastructure — New", "status": "open"},
            ],
            "mapping_queue_source": "ingest",
            "commentary": {
                "reviews": {"mom|income_statement|revenue": {"reviewed": True}},
                "edits": {"mom|income_statement|revenue": "Revenue rose $20.00."},
                "history": {"mom|income_statement|revenue": [{"text": "Revenue moved."}]},
                "approval": {"approved": True},
            },
        },
    )
    assert sections["validation_allow"] == {"allowed": True}
    assert sections["mapping_queue_source"] == "ingest"
    assert [row["account_id"] for row in sections["mapping_queue"]] == ["4000"]
    assert sections["commentary"]["edits"]["mom|income_statement|revenue"] == "Revenue rose $20.00."
    assert sections["commentary"]["history"]["mom|income_statement|revenue"][0]["text"] == "Revenue moved."
    assert sections["commentary"]["reviews"] == {}
    assert "approval" not in sections["commentary"]


def test_validation_refreeze_returns_202_without_inline_build(monkeypatch) -> None:
    """Close Engine Update dataset must enqueue and return immediately (202)."""
    import json
    import uuid

    from fastapi import HTTPException

    from app.api import validation_engine_routes as routes

    org_id = uuid.uuid4()
    db = MagicMock()
    build_calls: list[object] = []

    monkeypatch.setattr(
        routes,
        "get_organization_or_404",
        lambda _db, oid: SimpleNamespace(id=oid, name="Demo"),
    )
    monkeypatch.setattr(
        routes,
        "get_validation_status",
        lambda _db, oid, period: {
            "organization_id": str(oid),
            "as_of_period": period,
            "allowed": False,
            "freeze_status": "COMPLETE",
            "freeze_built_at": "2026-11-24T12:00:00+00:00",
            "freeze_rebuild": {"status": "queued", "started_at": "2026-12-01T20:00:00+00:00", "error": None},
        },
    )
    monkeypatch.setattr(
        "app.services.reporting.org_reporting_settings.review_reporting_window",
        lambda _db, _org, as_of_period=None: ("2026-07", "2026-01", "2026-12", None, None),
    )

    def _enqueue(organization_id, **kwargs):  # noqa: ANN001
        assert kwargs.get("supersede_stuck") is True
        return {"status": "queued", "started_at": "2026-12-01T20:00:00+00:00", "error": None}

    def _build(*_a, **_k):  # noqa: ANN001
        build_calls.append(1)
        raise AssertionError("inline build must not run on POST /freeze")

    monkeypatch.setattr(
        "app.services.close_context.freeze_blob_service.enqueue_freeze_rebuild",
        _enqueue,
    )
    monkeypatch.setattr(
        "app.services.close_context.freeze_blob_service.build_and_store_freeze_blob",
        _build,
    )

    resp = routes.validation_refreeze(
        organization_id=org_id, as_of_period="2026-07", db=db
    )
    assert resp.status_code == 202
    payload = json.loads(resp.body.decode("utf-8"))
    assert payload["freeze_rebuild"]["status"] == "queued"
    assert build_calls == []

    monkeypatch.setattr(
        routes,
        "get_validation_status",
        lambda *_a, **_k: {
            "organization_id": str(org_id),
            "as_of_period": "2026-07",
            "allowed": True,
        },
    )
    try:
        routes.validation_refreeze(
            organization_id=org_id, as_of_period="2026-07", db=db
        )
        raise AssertionError("expected 409 when month is finalized")
    except HTTPException as exc:
        assert exc.status_code == 409


def test_prewarm_isolates_per_org_failures(monkeypatch) -> None:
    """One failing org must not abort the batch."""
    import uuid

    from app.services.close_context import freeze_blob_service as fbs

    org_ok = SimpleNamespace(id=uuid.uuid4(), name="OK Co", status="active", close_month="2026-06")
    org_bad = SimpleNamespace(id=uuid.uuid4(), name="Bad Co", status="active", close_month="2026-06")

    db = MagicMock()
    db.scalars.return_value.all.return_value = [org_ok, org_bad]

    def _window(_db, org):  # noqa: ANN001
        return ("2026-06", "2026-01", "2026-06")

    calls: list[uuid.UUID] = []

    def _build(_db, organization_id, **kwargs):  # noqa: ANN001
        calls.append(organization_id)
        if organization_id == org_bad.id:
            raise RuntimeError("warehouse down")
        return FreezeContext(
            organization_id=organization_id,
            as_of_period="2026-06",
            status="COMPLETE",
            context_text="ok",
            built_at=datetime(2026, 7, 13, 12, 0, tzinfo=timezone.utc),
            validation_status="pass",
        )

    monkeypatch.setattr(
        "app.services.reporting.org_reporting_settings.resolve_org_reporting_window",
        _window,
    )
    monkeypatch.setattr(fbs, "build_and_store_freeze_blob", _build)

    payload = fbs.prewarm_freeze_blobs(db, dry_run=False)
    assert payload["total"] == 2
    assert payload["succeeded"] == 1
    assert payload["failed"] == 1
    assert payload["ok"] is False
    assert len(calls) == 2
    assert {r["status"] for r in payload["results"]} == {"complete", "failed"}


def test_prewarm_dry_run_does_not_build(monkeypatch) -> None:
    import uuid

    from app.services.close_context import freeze_blob_service as fbs

    org = SimpleNamespace(id=uuid.uuid4(), name="Dry Co", status="active", close_month="2026-06")
    db = MagicMock()
    db.scalars.return_value.all.return_value = [org]

    monkeypatch.setattr(
        "app.services.reporting.org_reporting_settings.resolve_org_reporting_window",
        lambda _db, _org: ("2026-06", "2026-01", "2026-06"),
    )

    def _boom(*_a, **_k):  # noqa: ANN001
        raise AssertionError("build must not run in dry_run")

    monkeypatch.setattr(fbs, "build_and_store_freeze_blob", _boom)
    payload = fbs.prewarm_freeze_blobs(db, dry_run=True)
    assert payload["succeeded"] == 1
    assert payload["failed"] == 0
    assert payload["results"][0]["status"] == "dry_run"
