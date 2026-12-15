"""A blank collections month is not filled from the invoice column's zero."""

from app.services.reporting.three_statement_payload import _loaded_collections


def test_invoice_zero_is_not_a_loaded_collection():
    assert _loaded_collections({
        "cash_collections": None,
        "collections": None,
        "cash_collections_from_invoices": "0.00",
    }) is None


def test_a_named_collection_is_kept_including_zero():
    assert _loaded_collections({"cash_collections": "0", "cash_collections_from_invoices": "12"}) == 0
    assert _loaded_collections({"cash_collections": "10710984.87"}) == 10710984.87


def test_a_nonzero_invoice_amount_is_used_when_the_named_fields_are_blank():
    assert _loaded_collections({
        "cash_collections": None,
        "collections": "",
        "cash_collections_from_invoices": "2500",
    }) == 2500
