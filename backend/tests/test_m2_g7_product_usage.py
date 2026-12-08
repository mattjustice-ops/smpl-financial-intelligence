"""m2-g7: grouped product usage. Cite loaded rows. Queue when the table is empty."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.services.commentary.product_usage import (
    ProductUsageRejected,
    normalize_product_usage_row,
    product_usage_clause,
    product_usage_for_period,
    replace_product_usage,
    stamp_product_usage,
)
from app.services.commentary.standard_package import attach_standard_package
from app.services.commentary.standard_writer import write_standard_paragraph

ORG = uuid.uuid4()


def test_raw_user_event_is_rejected() -> None:
    with pytest.raises(ProductUsageRejected, match="grouped"):
        normalize_product_usage_row(
            {
                "period": "2026-07",
                "customer_name": "Acme",
                "product_name": "Platform",
                "meter": "seats",
                "qty": 1,
                "user_id": "user-9",
            }
        )


def test_cost_without_unit_cost_is_rejected() -> None:
    with pytest.raises(ProductUsageRejected, match="unit cost"):
        normalize_product_usage_row(
            {
                "period": "2026-07",
                "customer_name": "Acme",
                "product_name": "Messages",
                "meter": "sends",
                "qty": 10,
                "cost_amount": 40,
            }
        )


def test_cost_must_equal_quantity_times_unit_cost() -> None:
    with pytest.raises(ProductUsageRejected, match="quantity times unit cost"):
        normalize_product_usage_row(
            {
                "period": "2026-07",
                "customer_name": "Acme",
                "product_name": "Messages",
                "meter": "sends",
                "qty": 10,
                "unit_cost": 0.02,
                "cost_amount": 5,
            }
        )


def test_empty_feed_does_not_invent_a_sentence() -> None:
    stamp = stamp_product_usage([])
    assert stamp["ships"] is False
    assert product_usage_clause(stamp) == ""
    evidence = _subscription_evidence(product_usage=stamp)
    out = attach_standard_package(evidence)
    prose = write_standard_paragraph(out)
    assert "adopted" not in prose
    assert "commit" not in prose.casefold()
    assert "Clearwater" in prose
    queued = [item for item in out.get("review_queue") or [] if item.get("feed_id") == "product_usage"]
    assert queued
    assert queued[0]["line_change_id"] == ""


def test_loaded_rows_cite_quantity_commit_and_overage_without_naming_a_margin() -> None:
    rows = [
        normalize_product_usage_row(
            {
                "period": "2026-07",
                "customer_name": "Acme",
                "product_name": "Platform",
                "product_role": "staple",
                "meter": "seats",
                "qty": 1400,
                "qty_prior": 1200,
                "included_qty": 1000,
                "price_rate": 25,
                "commit_amount": 30000,
                "overage_amount": 10000,
            }
        ),
        normalize_product_usage_row(
            {
                "period": "2026-07",
                "customer_name": "Acme",
                "product_name": "Messages",
                "product_role": "new",
                "meter": "sends",
                "qty": 80000,
                "commit_amount": 12000,
                "overage_amount": 4100,
                "unit_cost": 0.02,
                "cost_amount": 1600,
            }
        ),
    ]
    stamp = stamp_product_usage(rows)
    evidence = _subscription_evidence(product_usage=stamp)
    out = attach_standard_package(evidence)
    prose = write_standard_paragraph(out)
    assert "Platform seats 1,200 to 1,400" in prose
    assert "1,000 contracted" in prose
    assert "commit $30.00k" in prose
    assert "overage $10.00k" in prose
    assert "Messages adopted, 80,000 sends" in prose
    assert "commit $12.00k" in prose
    assert "overage $4.10k" in prose
    assert "unit cost" not in prose
    assert "Acme" not in prose
    assert "Clearwater" in prose


def test_cost_of_revenue_cites_unit_cost_on_the_same_meters() -> None:
    rows = [
        normalize_product_usage_row(
            {
                "period": "2026-07",
                "customer_name": "Acme",
                "product_name": "Messages",
                "product_role": "new",
                "meter": "sends",
                "qty": 80000,
                "commit_amount": 12000,
                "overage_amount": 4100,
                "unit_cost": 0.02,
                "cost_amount": 1600,
            }
        ),
        normalize_product_usage_row(
            {
                "period": "2026-07",
                "customer_name": "Acme",
                "product_name": "Platform",
                "product_role": "staple",
                "meter": "seats",
                "qty": 40,
                "qty_prior": 36,
            }
        ),
    ]
    evidence = {
        "period": "2026-07",
        "comparison": "2026-06",
        "comparison_kind": "mom",
        "section_id": "cogs",
        "materiality": 10000,
        "product_usage": stamp_product_usage(rows),
        "parent": {"label": "Cost of revenue", "variance": 81_250, "current": 1_900_000, "comparison_amount": 1_818_750},
        "lines": [
            {
                "label": "Cloud Hosting",
                "variance": 81_250,
                "current": 281_250,
                "comparison_amount": 200_000,
            }
        ],
    }
    out = attach_standard_package(evidence)
    prose = write_standard_paragraph(out)
    assert "Messages adopted, 80,000 sends, unit cost $0.02, cost $1.60k" in prose
    assert "commit" not in prose.casefold()
    assert "Platform" not in prose
    assert "Acme" not in prose


def test_loader_replaces_one_period_and_reads_it_back() -> None:
    engine = create_engine("sqlite://")
    with Session(engine) as db:
        db.execute(
            text(
                """
                create table actual_product_usage (
                    organization_id text, source_row_number int, source_filename text,
                    version text, period text, customer_id text, customer_name text,
                    product_code text, product_name text, product_role text, meter text,
                    qty real, qty_prior real, included_qty real, price_rate real,
                    overage_rate real, commit_amount real, overage_amount real,
                    unit_cost real, cost_amount real
                )
                """
            )
        )
        db.commit()
        count = replace_product_usage(
            db,
            ORG,
            "2026-07",
            [
                {
                    "customer_name": "Northwind",
                    "product_name": "Platform",
                    "product_role": "staple",
                    "meter": "seats",
                    "qty": 10,
                    "qty_prior": 8,
                }
            ],
            source_filename="customer-upload.csv",
        )
        assert count == 1
        loaded = product_usage_for_period(db, ORG, "2026-07")
        assert len(loaded) == 1
        assert loaded[0]["customer_name"] == "Northwind"
        assert product_usage_for_period(db, ORG, "2026-08") == []


def _subscription_evidence(*, product_usage: dict) -> dict:
    return {
        "period": "2026-07",
        "comparison": "2026-06",
        "comparison_kind": "mom",
        "section_id": "revenue",
        "materiality": 10000,
        "product_usage": product_usage,
        "customer_arr_history": {"ships": True},
        "arr_waterfall": {"ships": True},
        "parent": {
            "label": "Revenue",
            "variance": 462_000,
            "current": 7_000_000,
            "comparison_amount": 6_538_000,
        },
        "lines": [
            {
                "label": "Subscription Revenue",
                "variance": 462_000,
                "current": 7_000_000,
                "comparison_amount": 6_538_000,
            }
        ],
        "events": [
            {"customer": "Clearwater Software", "amount": 750_000, "bucket": "New Business"},
        ],
    }
