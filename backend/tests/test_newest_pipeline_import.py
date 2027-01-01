"""A new pipeline import replaces the last import, never a saved forecast's copy, and an open forecast reads it."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.services.demo_csv import loader
from app.services.forecast_export_book import load_newest_pipeline, newest_import_rows, pipeline_views

ORG = uuid.uuid4()
SAVED = "c22fe6eb-6648-46db-beda-63b258349cc8"


@pytest.fixture
def db(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    columns = {
        "organization_id": "text", "version": "text", "forecast_period": "text", "opportunity_id": "text",
        "opportunity_type": "text", "weighted_arr": "text", "amount_arr": "text", "period": "text",
        "forecast_version_id": "text", "source_filename": "text", "created_at": "text", "snapshot_date": "text",
    }
    monkeypatch.setattr(loader, "_physical_column_types", lambda *_a, **_k: columns)
    with Session(engine) as session:
        session.execute(text("create table forecast_opportunities (" + ", ".join(f"{k} {v}" for k, v in columns.items()) + ")"))
        yield session


def _row(db, opp: str, month: str, stamp: str | None = None, day: str = "2026-10-16", weighted: str = "100") -> None:
    db.execute(
        text(
            "insert into forecast_opportunities (organization_id, version, forecast_period, opportunity_id, "
            "opportunity_type, weighted_arr, amount_arr, period, forecast_version_id, created_at) "
            "values (:o, :v, :d, :i, 'New Business', :w, '200', :p, :s, :c)"
        ),
        {"o": str(ORG), "v": f"Forecast:{stamp}" if stamp else "Forecast", "d": f"{month}-01", "i": opp, "w": weighted,
         "p": month, "s": stamp, "c": day},
    )


def _left(db) -> set[tuple[str, str, bool]]:
    rows = db.execute(text("select opportunity_id, period, forecast_version_id from forecast_opportunities"))
    return {(r[0], r[1], bool(r[2])) for r in rows}


def test_an_import_keeps_saved_forecasts_and_earlier_months(db) -> None:
    for month in ("2026-09", "2026-10", "2026-11"):
        _row(db, "A", month)
        _row(db, "A", month, SAVED)
    loader._replace_pipeline_import(
        db, ORG, table_name="forecast_opportunities", rows=[{"period": "2026-10"}, {"period": "2026-12"}]
    )
    assert _left(db) == {("A", "2026-09", False), ("A", "2026-09", True), ("A", "2026-10", True), ("A", "2026-11", True)}


def test_a_file_that_is_a_saved_copy_replaces_only_that_copy(db) -> None:
    _row(db, "A", "2026-10")
    _row(db, "A", "2026-10", SAVED)
    _row(db, "A", "2026-10", "other")
    loader._replace_pipeline_import(
        db, ORG, table_name="forecast_opportunities", rows=[{"period": "2026-12", "Forecast_Version_ID": SAVED}]
    )
    left = db.execute(text("select forecast_version_id from forecast_opportunities")).scalars().all()
    assert set(left) == {None, "other"}


def test_an_empty_file_clears_nothing(db) -> None:
    _row(db, "A", "2026-10")
    loader._replace_pipeline_import(db, ORG, table_name="forecast_opportunities", rows=[])
    assert _left(db) == {("A", "2026-10", False)}


def test_an_open_forecast_reads_the_newest_import(db) -> None:
    _row(db, "OLD", "2026-10", SAVED)
    _row(db, "NEW", "2026-10", day="2026-12-28", weighted="70")
    _row(db, "CLOSED", "2026-09")
    got = load_newest_pipeline(db, ORG, "2026-09")
    assert list(got["opp_pipeline"]) == ["2026-10"]
    bucket = got["opp_pipeline"]["2026-10"]["New Business"]
    assert [d["id"] for d in bucket["deals"]] == ["NEW"]
    assert bucket["weighted"] == 70.0
    assert got["snapshot_date"] == "2026-12-28"


def test_no_import_is_empty_not_the_saved_copy(db) -> None:
    _row(db, "OLD", "2026-10", SAVED)
    got = load_newest_pipeline(db, ORG, "2026-09")
    assert got["opp_pipeline"] == {} and got["snapshot_date"] is None


def test_a_save_carries_the_import_and_falls_back_to_the_forecast_in_use() -> None:
    live = {"opportunity_id": "NEW", "forecast_version_id": None, "version": "Forecast"}
    saved = {"opportunity_id": "OLD", "forecast_version_id": SAVED, "version": f"Forecast:{SAVED}"}
    assert newest_import_rows([saved, live], SAVED) == [live]
    assert newest_import_rows([saved], SAVED) == [saved]


def test_a_saved_forecast_shows_its_own_opportunities_without_the_estimate_line() -> None:
    rows = [
        {"opportunity_id": "A", "period": "2026-10", "opportunity_type": "Churn", "amount_arr": 10, "weighted_arr": 5},
        {"opportunity_id": "EST-2026-10-CHURN", "period": "2026-10", "opportunity_type": "Churn", "amount_arr": 9, "weighted_arr": 9},
    ]
    view = pipeline_views({"forecast_opportunities": rows}, "2026-09")
    assert view["opp_pipeline"]["2026-10"]["Churn"]["weighted"] == 5.0


def test_a_deal_keeps_its_customer_id() -> None:
    rows = [{"opportunity_id": "A", "customer_id": "CUST-7", "period": "2026-10", "opportunity_type": "Churn", "amount_arr": 10, "weighted_arr": 5}]
    view = pipeline_views({"forecast_opportunities": rows}, "2026-09")
    assert view["opp_pipeline"]["2026-10"]["Churn"]["deals"][0]["customer_id"] == "CUST-7"


def _original(db) -> list[tuple[str, str]]:
    from app.services.dashboard.query_utils import _original_forecast_clause

    rows = db.execute(
        text("select opportunity_id, period from forecast_opportunities where organization_id = :organization_id and "
             + _original_forecast_clause("forecast_opportunities") + " order by period, opportunity_id"),
        {"organization_id": str(ORG)},
    )
    return [tuple(r) for r in rows]


def test_the_original_forecast_keeps_its_opportunities_when_new_ones_are_loaded(db) -> None:
    db.execute(text("create table gl_actuals (organization_id text, version text)"))
    db.execute(text("insert into gl_actuals values (:o, 'Forecast')"), {"o": str(ORG)})
    for month in ("2026-09", "2026-10"):
        _row(db, "A", month)
    _row(db, "A", "2026-10", SAVED)
    was = _original(db)
    assert was == [("A", "2026-09"), ("A", "2026-10")]
    for opp in ("B", "C"):  # two weekly loads
        loader._replace_pipeline_import(db, ORG, table_name="forecast_opportunities", rows=[{"period": "2026-10"}])
        _row(db, opp, "2026-10", day="2026-10-23")
        assert _original(db) == was
    got = load_newest_pipeline(db, ORG, "2026-09")
    assert [d["id"] for d in got["opp_pipeline"]["2026-10"]["New Business"]["deals"]] == ["C"]
    saved = db.execute(text("select opportunity_id from forecast_opportunities where forecast_version_id = :s"), {"s": SAVED})
    assert saved.scalars().all() == ["A"]


def test_won_open_and_lost_deals_in_one_mid_month_file(db) -> None:
    rows = [
        {"opportunity_id": "W", "period": "2026-10", "opportunity_type": "New Business", "amount_arr": 100, "weighted_arr": 100, "probability": 1, "close_status": "Closed Won"},
        {"opportunity_id": "O", "period": "2026-10", "opportunity_type": "New Business", "amount_arr": 100, "weighted_arr": 50, "probability": 0.5, "close_status": "Open"},
        {"opportunity_id": "L", "period": "2026-10", "opportunity_type": "New Business", "amount_arr": 100, "weighted_arr": 0, "probability": 0, "close_status": "Closed Lost"},
    ]
    bucket = pipeline_views({"forecast_opportunities": rows}, "2026-09")["opp_pipeline"]["2026-10"]["New Business"]
    assert bucket["weighted"] == 150.0 and bucket["lost_total"] == 100.0
