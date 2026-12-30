"""The engine starts from the base forecast's requisitions, and a saved version's own list stays readable."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.services.reporting import board_workforce
from app.services.reporting.board_workforce import _open_reqs, base_forecast_reqs

ORG = uuid.uuid4()


def _row(**over):
    return {"req_id": "R-1", "department": "Product", "status": "open", "planned_start_date": "2026-11-01", "region": "West", **over}


@pytest.mark.parametrize(
    ("over", "kept"),
    [
        ({"approved_flag": "Yes"}, True),
        ({"approved_flag": "No"}, False),
        ({"approved_flag": None, "approved_status": "open"}, True),
        ({"approved_flag": None, "approved_status": None}, False),
        ({"approved_flag": "No", "approved_status": "open"}, False),
        ({}, True),
    ],
)
def test_a_blank_approval_flag_reads_the_approval_saved_with_the_version(over, kept) -> None:
    assert bool(_open_reqs([_row(**over)], "2026-09")) is kept


def test_the_base_list_leaves_out_every_saved_version(monkeypatch) -> None:
    monkeypatch.setattr(board_workforce, "load_roster", lambda *a, **k: ([], "none"))
    engine = create_engine("sqlite://")
    with Session(engine) as db:
        db.execute(
            text(
                "create table forecast_open_requisitions (organization_id text, req_id text, department text, status text, "
                "planned_start_date text, region text, approved_flag text, approved_status text, forecast_version_id text)"
            )
        )
        rows = [
            (str(ORG), "R-1", None),
            (str(ORG), "R-2", ""),
            (str(ORG), "R-3", str(uuid.uuid4())),
            (str(uuid.uuid4()), "R-4", None),
        ]
        for org, req, version in rows:
            db.execute(
                text(
                    "insert into forecast_open_requisitions values "
                    "(:org, :req, 'Product', 'open', '2026-11-01', 'West', 'Yes', null, :version)"
                ),
                {"org": org, "req": req, "version": version},
            )
        assert [r["id"] for r in base_forecast_reqs(db, ORG, "2026-09")] == ["R-1", "R-2"]
