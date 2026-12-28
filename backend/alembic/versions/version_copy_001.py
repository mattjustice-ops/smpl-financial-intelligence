"""Version id columns so an approved copy can sit beside the book in use.

Revision ID: version_copy_001
Revises: version_approve_001
Create Date: 2026-12-28

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect

revision: str = "version_copy_001"
down_revision: Union[str, None] = "version_approve_001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

FORECAST_TABLES = (
    "forecast_mrr_waterfall",
    "forecast_income_statement",
    "forecast_cash_flow_statement",
    "forecast_balance_sheet",
    "forecast_bookings_summary",
    "forecast_deferred_revenue_waterfall",
    "forecast_gl_detail",
    "forecast_marketing_pipeline",
    "forecast_opportunities",
    "forecast_headcount_plan",
    "forecast_headcount_plan_upload",
    "forecast_pipeline_waterfall",
    "forecast_cash_flow_bridge",
    "forecast_open_requisitions",
)

BUDGET_TABLES = (
    "budget_mrr_waterfall",
    "budget_income_statement",
    "budget_cash_flow_statement",
    "budget_balance_sheet",
    "budget_bookings_summary",
    "budget_marketing_pipeline",
    "budget_commission_schedule",
    "budget_deferred_commissions_rollforward",
    "budget_cash_flow_bridge",
    "budget_headcount_plan",
)


def _add_column(table: str, column: str) -> None:
    bind = op.get_bind()
    inspector = inspect(bind)
    if table not in inspector.get_table_names():
        return
    existing = {col["name"] for col in inspector.get_columns(table)}
    if column not in existing:
        op.add_column(table, sa.Column(column, sa.Text(), nullable=True))


def upgrade() -> None:
    for table in FORECAST_TABLES:
        _add_column(table, "forecast_version_id")
    for table in BUDGET_TABLES:
        _add_column(table, "budget_version_id")


def downgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)
    names = set(inspector.get_table_names())
    for table in FORECAST_TABLES:
        if table in names and "forecast_version_id" in {col["name"] for col in inspector.get_columns(table)}:
            op.drop_column(table, "forecast_version_id")
    for table in BUDGET_TABLES:
        if table in names and "budget_version_id" in {col["name"] for col in inspector.get_columns(table)}:
            op.drop_column(table, "budget_version_id")
