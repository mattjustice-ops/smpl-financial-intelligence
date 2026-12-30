"""Cash-bridge spine: non-cash out of vendor purchases; Mapping heuristics."""

from __future__ import annotations

from decimal import Decimal
from unittest.mock import MagicMock

import pytest

from app.services.warehouse.compile_schedules import is_noncash_account_name
from app.services.warehouse import cash_bridge_residual as residual_mod


def test_noncash_tokens_skip_stock_comp_and_bad_debt() -> None:
    assert is_noncash_account_name("Stock-Based Compensation COGS")
    assert is_noncash_account_name("Bad Debt Expense")
    assert is_noncash_account_name("Depreciation and Amortization")
    assert not is_noncash_account_name("Cloud Hosting COGS")


def test_mapping_candidates_do_not_hint_vendor_cor_as_other_operating(
    monkeypatch,
) -> None:
    """Open residual must not flood CoR/marketing into other_operating."""
    residual = Decimal("-79689.77")
    monkeypatch.setattr(residual_mod, "read_bridge_residual", lambda *_a, **_k: residual)
    monkeypatch.setattr(residual_mod, "table_exists", lambda *_a, **_k: True)
    monkeypatch.setattr(residual_mod, "load_account_maps", lambda *_a, **_k: {})

    rows = [
        {
            "account_number": "5000",
            "account_name": "Cloud Hosting COGS",
            "account_group": "COGS",
            "expense_type": "COGS",
            "statement": "Income Statement",
            "amount": Decimal("717000"),
        },
        {
            "account_number": "6330",
            "account_name": "Paid Search",
            "account_group": "Marketing Expense",
            "expense_type": "Marketing",
            "statement": "Income Statement",
            "amount": Decimal("80000"),
        },
        {
            "account_number": "5040",
            "account_name": "Stock-Based Compensation COGS",
            "account_group": "COGS",
            "expense_type": "Stock-Based Compensation",
            "statement": "Income Statement",
            "amount": Decimal("7540"),
        },
        {
            "account_number": "6900",
            "account_name": "Other Income",
            "account_group": "Other Income",
            "expense_type": "Other",
            "statement": "Income Statement",
            "amount": Decimal("1200"),
        },
    ]

    db = MagicMock()
    db.execute.return_value.mappings.return_value.all.return_value = rows
    monkeypatch.setattr(
        residual_mod,
        "_unbucketed_gl_rows",
        lambda *_a, **_k: [],
    )

    found = residual_mod.cash_bridge_mapping_candidates(
        db, MagicMock(), "2026-07", residual=residual
    )
    by_acct = {row["account_number"]: row for row in found}
    assert "5000" not in by_acct
    assert "6330" not in by_acct
    assert by_acct["5040"]["statement_hint"] == "exclude"
    assert by_acct["5040"]["reason"] == "noncash_in_cash_bucket"
    assert by_acct["6900"]["statement_hint"] == "other_operating"


def test_a_mapped_account_is_not_asked_again(monkeypatch: pytest.MonkeyPatch) -> None:
    residual = Decimal("15858.12")
    rows = [
        {
            "account_number": "5040",
            "account_name": "Stock-Based Compensation COGS",
            "account_group": "COGS",
            "expense_type": "Stock-Based Compensation",
            "statement": "Income Statement",
            "amount": Decimal("7730"),
        }
    ]
    db = MagicMock()
    db.execute.return_value.mappings.return_value.all.return_value = rows
    monkeypatch.setattr(residual_mod, "load_account_maps", lambda *_a, **_k: {"5040": "cogs"})
    found = residual_mod.cash_bridge_mapping_candidates(
        db, MagicMock(), "2026-08", residual=residual
    )
    assert [row["account_number"] for row in found] == []


def test_cost_of_revenue_stock_comp_is_not_asked_again(monkeypatch: pytest.MonkeyPatch) -> None:
    residual = Decimal("15858.12")
    rows = [
        {
            "account_number": "5040",
            "account_name": "Stock-Based Compensation COGS",
            "account_group": "COGS",
            "expense_type": "Stock-Based Compensation",
            "statement": "Income Statement",
            "statement_category": "Cost of Revenue",
            "category": "Cost of Revenue",
            "department": "Customer Success",
            "amount": Decimal("47646.66"),
        }
    ]
    db = MagicMock()
    db.execute.return_value.mappings.return_value.all.return_value = rows
    monkeypatch.setattr(residual_mod, "load_account_maps", lambda *_a, **_k: {})
    found = residual_mod.cash_bridge_mapping_candidates(
        db, MagicMock(), "2026-08", residual=residual
    )
    assert [row["account_number"] for row in found] == []
