"""The forecast export keeps loaded detail and does not copy the prior statements."""

from app.services.forecast_export_book import (
    ENGINE_OWNED,
    is_export_table,
    one_version_rows,
    period_column,
    row_is_open,
    with_snapshot_dates,
)


def test_statements_stay_with_the_engine() -> None:
    assert not is_export_table("forecast_income_statement")
    assert not is_export_table("forecast_mrr_waterfall")
    assert not is_export_table("forecast_cash_flow_bridge")
    assert not is_export_table("forecast_marketing_pipeline")
    assert not is_export_table("forecast_gl_detail")
    assert "forecast_income_statement" in ENGINE_OWNED
    assert "forecast_marketing_pipeline" in ENGINE_OWNED
    assert "forecast_gl_detail" in ENGINE_OWNED


def test_detail_tables_are_exported() -> None:
    for name in (
        "forecast_opportunities",
        "forecast_pipeline_waterfall",
        "forecast_renewal_pipeline",
        "forecast_payroll_register",
        "forecast_invoice_billing_schedule",
        "forecast_customers",
    ):
        assert is_export_table(name)


def test_registry_and_validation_stay_out() -> None:
    assert not is_export_table("forecast_versions")
    assert not is_export_table("forecast_file_manifest")
    assert not is_export_table("forecast_marketing_pipeline_validation")
    assert not is_export_table("not_forecast")


def test_open_months_only() -> None:
    assert period_column({"forecast_period", "organization_id"}) == "forecast_period"
    assert period_column({"period", "organization_id"}) == "period"
    assert period_column({"organization_id"}) is None
    assert row_is_open("2026-10-01", "2026-09")
    assert not row_is_open("2026-09-01", "2026-09")
    assert not row_is_open("2026-08", "2026-09")
    assert not row_is_open(None, "2026-09")


def _deal(**over):
    return {"opportunity_id": "A", "period": "2026-10", "forecast_version_id": None, "created_at": "2026-10-16", **over}


def test_opportunities_keep_the_date_their_snapshot_was_taken() -> None:
    upload = _deal()
    copy = _deal(forecast_version_id="v1", created_at="2026-12-30")
    assert with_snapshot_dates([upload], [upload])[0]["snapshot_date"] == "2026-10-16"
    assert with_snapshot_dates([copy], [upload, copy])[0]["snapshot_date"] == "2026-10-16"
    dated = _deal(snapshot_date="2026-10-12")
    assert with_snapshot_dates([dated], [dated])[0]["snapshot_date"] == "2026-10-12"
    assert "created_at" not in with_snapshot_dates([upload], [upload])[0]


def test_a_newer_import_does_not_date_an_older_copy() -> None:
    copy = _deal(forecast_version_id="v1", created_at="2026-12-30")
    newer = _deal(created_at="2027-01-04")
    assert with_snapshot_dates([copy], [newer, copy])[0]["snapshot_date"] is None
    assert with_snapshot_dates([copy], [copy])[0]["snapshot_date"] is None


def test_a_loaded_version_does_not_double_the_pipeline() -> None:
    upload = {"opportunity_id": "A", "forecast_version_id": None}
    in_use = {"opportunity_id": "A", "forecast_version_id": "v1"}
    other = {"opportunity_id": "A", "forecast_version_id": "v2"}
    assert one_version_rows([upload, in_use, other], "v1") == [in_use]
    assert one_version_rows([upload, other], "v1") == [upload]
    assert one_version_rows([upload, in_use], None) == [upload]
    assert one_version_rows([{"customer_id": "C"}], "v1") == [{"customer_id": "C"}]
