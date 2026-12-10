"""A CSV load writes rows. It does not alter a table that already has the columns."""

from unittest.mock import MagicMock

from app.services.demo_csv.loader import _sync_physical_version_table


def test_loaded_table_is_not_altered_again() -> None:
    session = MagicMock()
    columns = [
        "organization_id",
        "source_row_number",
        "source_filename",
        "created_at",
        "updated_at",
        "account_name",
    ]
    listed = MagicMock()
    listed.mappings.return_value = [{"column_name": name, "data_type": "text"} for name in columns]
    session.execute.return_value = listed

    out = _sync_physical_version_table(
        session,
        table_name="actual_chart_of_accounts",
        headers=["account_name"],
    )

    assert out == ["account_name"]
    assert session.execute.call_count == 1
    assert "alter table" not in str(session.execute.call_args[0][0]).lower()
