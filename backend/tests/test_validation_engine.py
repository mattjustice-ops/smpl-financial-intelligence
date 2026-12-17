"""Validation Engine Allow + mapping queue + import hard-ID (unit, no Postgres JSONB)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.services import validation_engine as ve


def _blob(sections: dict | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        status="COMPLETE",
        sections_json=dict(sections or {"kpis": True}),
        built_at=datetime.now(timezone.utc),
        updated_at=None,
        metadata_json=None,
    )


def _db_with_blob(blob: SimpleNamespace) -> MagicMock:
    db = MagicMock()
    db.scalars.return_value.first.return_value = blob

    def _commit():
        pass

    def _refresh(_row):
        pass

    def _add(_row):
        pass

    db.commit.side_effect = _commit
    db.refresh.side_effect = _refresh
    db.add.side_effect = _add
    return db


def test_mapping_queue_blocks_allow_and_import_gate() -> None:
    org_id = uuid.uuid4()
    blob = _blob()
    db = _db_with_blob(blob)

    ve.upsert_mapping_queue(
        db,
        org_id,
        "2026-06",
        [{"account_id": "9001", "name": "Unclassified hosting", "amount": 1000.0, "status": "open"}],
    )
    status = ve.get_validation_status(db, org_id, "2026-06")
    assert status["mapping_material_open_count"] >= 1
    assert status["import_hard_id_blocked"] is True

    with pytest.raises(ValueError, match="mapping_queue_open"):
        ve.record_allow(db, org_id, "2026-06", allowed_by="Test Owner")

    with pytest.raises(ValueError, match="validation_engine_mapping_open"):
        ve.assert_import_mapping_clear(db, org_id, "2026-06", fail_closed=True)

    for item in list(status["mapping_queue"]):
        if item.get("status") == "open":
            ve.map_account(
                db,
                org_id,
                "2026-06",
                account_id=item["account_id"],
                mapped_to=item.get("statement_hint") or "ga",
                mapped_by="Test Owner",
            )

    clear = ve.get_validation_status(db, org_id, "2026-06")
    assert clear["mapping_material_open_count"] == 0
    assert clear["import_hard_id_blocked"] is False

    allowed = ve.record_allow(
        db, org_id, "2026-06", allowed_by="Test Owner", notes="Monthly Align"
    )
    assert allowed["allowed"] is True
    assert allowed["monthly_align"]["ready_for_board"] is True

    opened = ve.revoke_allow(db, org_id, "2026-06", revoked_by="Test Owner")
    assert opened["allowed"] is False
    assert opened["monthly_align"]["allow"] is False
    assert opened["mapping_material_open_count"] == 0


def test_upsert_preserves_mapped_status() -> None:
    org_id = uuid.uuid4()
    blob = _blob()
    db = _db_with_blob(blob)
    ve.upsert_mapping_queue(
        db,
        org_id,
        "2026-06",
        [{"account_id": "9001", "name": "Temp", "amount": 10.0, "status": "open"}],
    )
    ve.map_account(db, org_id, "2026-06", account_id="9001", mapped_to="rd", mapped_by="A")
    ve.upsert_mapping_queue(
        db,
        org_id,
        "2026-06",
        [{"account_id": "9001", "name": "Temp", "amount": 12.0}],
    )
    status = ve.get_validation_status(db, org_id, "2026-06")
    row = next(q for q in status["mapping_queue"] if q["account_id"] == "9001")
    assert row["status"] == "mapped"
    assert row["mapped_to"] == "rd"
    assert row["amount"] == 12.0


def test_unmap_reopens_mapped_account() -> None:
    org_id = uuid.uuid4()
    blob = _blob()
    db = _db_with_blob(blob)
    ve.upsert_mapping_queue(
        db,
        org_id,
        "2026-06",
        [
            {
                "account_id": "9105",
                "account_number": "9105",
                "name": "Contract hosting",
                "amount": 42500.0,
                "statement_hint": "ga",
                "status": "open",
            }
        ],
    )
    ve.map_account(db, org_id, "2026-06", account_id="9105", mapped_to="rd", mapped_by="Oops")
    mapped = ve.get_validation_status(db, org_id, "2026-06")
    row = next(q for q in mapped["mapping_queue"] if q["account_id"] == "9105")
    assert row["status"] == "mapped"
    assert row["mapped_to"] == "rd"

    ve.unmap_account(db, org_id, "2026-06", account_id="9105", unmapped_by="Owner")
    opened = ve.get_validation_status(db, org_id, "2026-06")
    row = next(q for q in opened["mapping_queue"] if q["account_id"] == "9105")
    assert row["status"] == "open"
    assert row.get("mapped_to") in (None, "")
    assert opened["mapping_material_open_count"] == 1
    assert any(d.get("action") == "unmap" for d in (blob.sections_json.get("mapping_decisions") or []))


def test_sample_mapping_accounts_are_removed(monkeypatch: pytest.MonkeyPatch) -> None:
    org_id = uuid.uuid4()
    blob = _blob(
        {
            "mapping_queue_source": "demo_seed",
            "mapping_queue": [
                {
                    "account_id": "6105",
                    "name": "AI Infrastructure — New",
                    "amount": 42500.0,
                    "status": "open",
                },
                {
                    "account_id": "1220",
                    "name": "Customer Deposits Clearing",
                    "amount": 180000.0,
                    "status": "open",
                },
                {
                    "account_id": "8050",
                    "name": "Partner Referral Fees",
                    "amount": 12500.0,
                    "status": "open",
                },
            ],
        }
    )
    db = _db_with_blob(blob)
    monkeypatch.setattr(
        ve,
        "sync_mapping_queue_from_gl_actuals",
        lambda db, organization_id, as_of_period: ve.get_validation_status(
            db, organization_id, as_of_period
        ),
    )
    status = ve.seed_demo_mapping_queue_if_empty(db, org_id, "2026-06")
    assert status["mapping_queue"] == []
    assert status["mapping_material_open_count"] == 0
    assert status["import_hard_id_blocked"] is False


def test_sample_accounts_do_not_block_after_the_books_sync() -> None:
    org_id = uuid.uuid4()
    blob = _blob(
        {
            "mapping_queue_source": "ingest_empty",
            "mapping_queue": [
                {"account_id": "6105", "name": "AI Infrastructure — New", "amount": 42500.0, "status": "open"},
                {"account_id": "1220", "name": "Customer Deposits Clearing", "amount": 180000.0, "status": "open"},
                {"account_id": "8050", "name": "Partner Referral Fees", "amount": 12500.0, "status": "open"},
                {"account_id": "9105", "name": "Contract hosting", "amount": 50.0, "status": "open"},
            ],
        }
    )
    db = _db_with_blob(blob)
    status = ve.get_validation_status(db, org_id, "2026-06")
    assert [row["account_id"] for row in status["mapping_queue"]] == ["9105"]
    assert status["mapping_material_open_count"] == 1
    assert status["mapping_open_count"] == 1


def test_management_lines_include_statements() -> None:
    assert "deferred_revenue" in ve.MANAGEMENT_LINES
    assert "arr_bridge" in ve.MANAGEMENT_LINES
    assert "payroll" in ve.MANAGEMENT_LINES
    assert "vendor" in ve.MANAGEMENT_LINES
    assert "other_operating" in ve.MANAGEMENT_LINES


def test_gl_hint_and_needs_mapping_helpers() -> None:
    assert (
        ve._hint_management_line(
            statement="income_statement",
            category="Sales & Marketing",
            account_name="Paid Search",
        )
        == "sm"
    )
    assert ve._gl_row_needs_mapping(
        statement=None, category=None, account_name=None
    )
    assert not ve._gl_row_needs_mapping(
        statement="income_statement",
        category="revenue",
        account_name="Subscription Revenue",
    )


def test_status_honesty_flags_ingest_wired() -> None:
    org_id = uuid.uuid4()
    blob = _blob()
    db = _db_with_blob(blob)
    status = ve.get_validation_status(db, org_id, "2026-06")
    assert status["honesty"]["mapping_ingest_wired"] is True
    assert status["mapping_queue_source"] == "empty_not_ingest_fed"


def test_cash_bridge_residual_opens_mapping_even_when_statements_classify(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ERP books can classify every IS line and still miss ending cash — Mapping must open."""
    from decimal import Decimal

    org_id = uuid.uuid4()
    blob = _blob({"mapping_queue": [], "mapping_queue_source": "ingest_empty"})
    db = _db_with_blob(blob)
    monkeypatch.setattr(
        "app.services.warehouse.cash_bridge_residual.read_bridge_residual",
        lambda *_a, **_k: Decimal("11829.77"),
    )
    monkeypatch.setattr(
        "app.services.warehouse.cash_bridge_residual.cash_bridge_mapping_candidates",
        lambda *_a, **_k: [
            {
                "account_id": "6560",
                "account_number": "6560",
                "name": "Bad Debt Expense",
                "amount": -17050.21,
                "statement_hint": "exclude",
                "status": "open",
                "reason": "noncash_in_cash_bucket",
                "cash_bridge_residual": "11829.77",
            }
        ],
    )
    status = ve.get_validation_status(db, org_id, "2026-07")
    assert status["cash_bridge_residual_open"] is True
    assert status["monthly_align"]["mapping_clear"] is False
    assert status["import_hard_id_blocked"] is True
    assert status["mapping_material_open_count"] == 1
    assert status["mapping_queue"][0]["account_id"] == "6560"


def test_a_saved_map_stays_mapped_on_a_later_month(monkeypatch: pytest.MonkeyPatch) -> None:
    from decimal import Decimal

    org_id = uuid.uuid4()
    blob = _blob(
        {
            "mapping_queue": [
                {
                    "account_id": "5040",
                    "account_number": "5040",
                    "name": "Stock-Based Compensation COGS",
                    "amount": 7730.0,
                    "status": "open",
                }
            ]
        }
    )
    db = _db_with_blob(blob)
    monkeypatch.setattr(
        "app.services.warehouse.cash_bridge_residual.read_bridge_residual",
        lambda *_a, **_k: Decimal("15858.12"),
    )
    monkeypatch.setattr(
        "app.services.warehouse.cash_bridge_residual.cash_bridge_mapping_candidates",
        lambda *_a, **_k: [
            {
                "account_id": "5040",
                "account_number": "5040",
                "name": "Stock-Based Compensation COGS",
                "amount": 7730.0,
                "statement_hint": "exclude",
                "status": "open",
                "reason": "noncash_in_cash_bucket",
            }
        ],
    )
    monkeypatch.setattr(
        "app.services.reporting.account_maps.load_account_maps",
        lambda *_a, **_k: {"5040": "cogs"},
    )
    status = ve.get_validation_status(db, org_id, "2026-08")
    row = status["mapping_queue"][0]
    assert row["account_id"] == "5040"
    assert row["status"] == "mapped"
    assert row["mapped_to"] == "cogs"
    assert status["mapping_material_open_count"] == 0


def test_a_saved_map_resolves_the_account_in_every_month(monkeypatch: pytest.MonkeyPatch) -> None:
    july = _blob(
        {
            "mapping_queue": [
                {
                    "account_id": "5040",
                    "account_number": "5040",
                    "name": "Stock-Based Compensation COGS",
                    "status": "open",
                    "amount": 23983.51,
                }
            ]
        }
    )
    august = _blob(
        {
            "mapping_queue": [
                {
                    "account_id": "5040",
                    "account_number": "5040",
                    "name": "Stock-Based Compensation COGS",
                    "status": "open",
                    "amount": 47646.66,
                },
                {
                    "account_id": "6560",
                    "account_number": "6560",
                    "name": "Bad Debt",
                    "status": "open",
                    "amount": 100.0,
                },
            ]
        }
    )
    db = MagicMock()
    db.scalars.return_value.all.return_value = [july, august]
    monkeypatch.setattr(
        "app.services.reporting.account_maps.load_account_maps",
        lambda *_a, **_k: {"5040": "cogs"},
    )
    changed = ve.apply_saved_maps_to_every_month(db, uuid.uuid4())
    assert changed == 2
    assert july.sections_json["mapping_queue"][0]["status"] == "mapped"
    assert july.sections_json["mapping_queue"][0]["mapped_to"] == "cogs"
    assert august.sections_json["mapping_queue"][0]["status"] == "mapped"
    assert august.sections_json["mapping_queue"][0]["mapped_to"] == "cogs"
    assert august.sections_json["mapping_queue"][1]["status"] == "open"
    assert august.sections_json["mapping_queue"][1]["account_id"] == "6560"


def test_an_open_stock_comp_row_drops_when_the_books_already_place_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from decimal import Decimal

    org_id = uuid.uuid4()
    blob = _blob(
        {
            "mapping_queue": [
                {
                    "account_id": "5040",
                    "account_number": "5040",
                    "name": "Stock-Based Compensation COGS",
                    "amount": 7730.0,
                    "status": "open",
                    "reason": "noncash_in_cash_bucket",
                    "statement_hint": "exclude",
                }
            ]
        }
    )
    db = _db_with_blob(blob)
    monkeypatch.setattr(
        "app.services.warehouse.cash_bridge_residual.read_bridge_residual",
        lambda *_a, **_k: Decimal("15858.12"),
    )
    monkeypatch.setattr(
        "app.services.warehouse.cash_bridge_residual.cash_bridge_mapping_candidates",
        lambda *_a, **_k: [],
    )
    status = ve.get_validation_status(db, org_id, "2026-08")
    assert status["mapping_queue"] == []
    assert status["mapping_material_open_count"] == 0


def test_mapping_saves_the_account_and_does_not_build(monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(
        "app.services.warehouse.compile_schedules.compile_close_month",
        lambda *_a, **_k: calls.append("compile"),
    )
    org_id = uuid.uuid4()
    blob = _blob({"mapping_queue": [{"account_id": "5000", "status": "open"}]})
    db = _db_with_blob(blob)
    ve.map_account(
        db,
        org_id,
        "2026-07",
        account_id="5000",
        mapped_to="vendor",
        mapped_by="Owner",
    )
    assert calls == []
