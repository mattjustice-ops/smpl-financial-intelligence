"""Onboarding 7.60: the cash minimum answer is the company's one cash floor setting."""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.services.company_profile import company_cash_floor
from app.services.readiness import service
from app.services.readiness.engine import normalize_answers, validate_answers
from app.services.readiness.registry import catalog


@pytest.fixture()
def saved(monkeypatch):
    db = Session(create_engine("sqlite://"))
    db.execute(text("create table organization_profiles (organization_id text primary key, tagline text, cash_floor numeric, updated_at text)"))
    org = SimpleNamespace(id=uuid.uuid4())
    row = SimpleNamespace(answers={"0.1": "yes"}, updated_by=None)
    monkeypatch.setattr(service, "get_answers", lambda _db, _org: row)
    return db, org, row


@pytest.mark.parametrize("typed", ["10000000", "$10,000,000", "10,000,000.00"])
def test_an_amount_sets_the_company_cash_floor(saved, typed) -> None:
    db, org, row = saved
    db.execute(text("insert into organization_profiles (organization_id, tagline) values (:o, 'Kept')"), {"o": str(org.id)})
    db.commit()
    assert validate_answers({"7.60": typed}) == []
    service.save_answers(db, org, {"7.60": typed})
    assert company_cash_floor(db, org.id) == 10_000_000
    assert row.answers == {"0.1": "yes"}, "the amount has one home"
    assert normalize_answers(service._with_cash_minimum(db, org, row.answers))["7.60"] == "10000000"
    assert db.execute(text("select tagline from organization_profiles")).scalar() == "Kept"


def test_no_minimum_and_cleared_both_empty_the_setting(saved) -> None:
    db, org, row = saved
    service.save_answers(db, org, {"7.60": "5000000"})
    service.save_answers(db, org, {"7.60": "none"})
    assert company_cash_floor(db, org.id) is None
    assert service._with_cash_minimum(db, org, row.answers)["7.60"] == "none"
    service.save_answers(db, org, {"7.60": None})
    assert "7.60" not in service._with_cash_minimum(db, org, row.answers)


def test_other_answers_leave_the_setting_alone(saved) -> None:
    db, org, _row = saved
    service.save_answers(db, org, {"7.60": "5000000"})
    service.save_answers(db, org, {"0.2": "yes"})
    assert company_cash_floor(db, org.id) == 5_000_000


@pytest.mark.parametrize("typed", ["0", "-5", "ten million", "nan", ""])
def test_anything_else_is_rejected(typed) -> None:
    assert validate_answers({"7.60": typed})


def test_only_the_cash_minimum_takes_an_amount() -> None:
    questions = [q for gate in catalog()["normalization_gates"] for q in gate["questions"]]
    assert [q["id"] for q in questions if q.get("amount")] == ["7.60"]
