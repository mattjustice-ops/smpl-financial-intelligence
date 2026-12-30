"""SQLs and opportunities created on the base forecast file reach a saved version."""

from __future__ import annotations

import uuid

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.services.forecast_version_gl import base_forecast_arr, base_forecast_funnel

ORG = uuid.uuid4()


def test_the_base_file_is_read_and_a_blank_version_is_not() -> None:
    with Session(create_engine("sqlite://")) as db:
        db.execute(
            text(
                "create table forecast_marketing_pipeline (organization_id text, period text, marketing_channel text, "
                "mqls numeric, sqls numeric, sals text, opportunities_created text, forecast_version_id text)"
            )
        )
        rows = [
            ("2026-09-01", "Direct", 9, "4", "2", None),
            ("2026-10-01", "Direct", 10, "5", "3", None),
            ("2026-10-01", "Direct", None, None, None, "v1"),
            ("2026-10-01", "Webinar", None, None, None, None),
            ("2026-11-01", "Direct", 0, None, "1", ""),
        ]
        for period, channel, sqls, sals, opps, version in rows:
            db.execute(
                text("insert into forecast_marketing_pipeline values (:org, :p, :c, 15, :q, :s, :o, :v)"),
                {"org": str(ORG), "p": period, "c": channel, "q": sqls, "s": sals, "o": opps, "v": version},
            )
        assert base_forecast_funnel(db, ORG, "2026-09") == {
            "2026-10": {"Direct": {"sqls": 10.0, "sals": 5.0, "opportunities_created": 3.0}},
            "2026-11": {"Direct": {"sqls": 0.0, "opportunities_created": 1.0}},
        }
        assert base_forecast_funnel(db, uuid.uuid4(), "2026-09") == {}


def test_the_contract_event_goal_is_the_base_waterfall_not_a_loaded_version() -> None:
    with Session(create_engine("sqlite://")) as db:
        assert base_forecast_arr(db, ORG, "2026-09") == {}
        db.execute(
            text(
                "create table forecast_mrr_waterfall (organization_id text, period text, version text, "
                "forecast_version_id text, beginning_arr numeric, new_business_arr numeric, expansion_arr numeric, "
                "reactivation_arr numeric, contraction_arr numeric, churn_arr numeric, ending_arr numeric)"
            )
        )
        for period, version, version_id, churn in (
            ("2026-09-01", "Forecast", None, 480),
            ("2026-10-01", "Forecast", None, 480),
            ("2026-10-01", "Forecast", "v1", 900),
            ("2026-10-01", "Actual", None, 700),
            ("2026-11-01", "Forecast", "", 470),
        ):
            db.execute(
                text("insert into forecast_mrr_waterfall values (:org, :p, :v, :id, 10000, 1000, 500, 200, 20, :c, 11200)"),
                {"org": str(ORG), "p": period, "v": version, "id": version_id, "c": churn},
            )
        goal = base_forecast_arr(db, ORG, "2026-09")
        assert {p: (r["arr_nb"], r["arr_churn"], r["arr_nn"]) for p, r in goal.items()} == {
            "2026-10": (1000.0, 480.0, 1200.0),
            "2026-11": (1000.0, 470.0, 1210.0),
        }
