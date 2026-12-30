"""SQLs and opportunities created on the base forecast file reach a saved version."""

from __future__ import annotations

import uuid

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.services.forecast_version_gl import base_forecast_funnel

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
