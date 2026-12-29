"""The forecast export keeps loaded detail and does not copy the prior statements."""

from app.services.forecast_export_book import (
    ENGINE_OWNED,
    is_export_table,
    period_column,
    row_is_open,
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
