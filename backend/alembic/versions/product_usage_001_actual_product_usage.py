"""Empty actual_product_usage for grouped customer product meters.

Revision ID: product_usage_001
Revises: close_flux_001
Create Date: 2026-12-08

One row is period × customer × product × meter. No per-user events.
No demo rows. Budget and Forecast twins wait until those engines need them.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect
from sqlalchemy.dialects.postgresql import UUID

revision: str = "product_usage_001"
down_revision: Union[str, None] = "close_flux_001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "actual_product_usage"


def upgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)
    if TABLE in set(inspector.get_table_names()):
        return
    op.create_table(
        TABLE,
        sa.Column("organization_id", UUID(as_uuid=True), nullable=False),
        sa.Column("source_row_number", sa.Integer(), nullable=False),
        sa.Column("source_filename", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=True),
        sa.Column("version", sa.Text(), nullable=True),
        sa.Column("period", sa.Text(), nullable=False),
        sa.Column("customer_id", sa.Text(), nullable=False, server_default=""),
        sa.Column("customer_name", sa.Text(), nullable=False, server_default=""),
        sa.Column("product_code", sa.Text(), nullable=False, server_default=""),
        sa.Column("product_name", sa.Text(), nullable=False, server_default=""),
        sa.Column("product_role", sa.Text(), nullable=False, server_default=""),
        sa.Column("meter", sa.Text(), nullable=False),
        sa.Column("qty", sa.Numeric(18, 4), nullable=True),
        sa.Column("qty_prior", sa.Numeric(18, 4), nullable=True),
        sa.Column("included_qty", sa.Numeric(18, 4), nullable=True),
        sa.Column("price_rate", sa.Numeric(18, 6), nullable=True),
        sa.Column("overage_rate", sa.Numeric(18, 6), nullable=True),
        sa.Column("commit_amount", sa.Numeric(18, 2), nullable=True),
        sa.Column("overage_amount", sa.Numeric(18, 2), nullable=True),
        sa.Column("unit_cost", sa.Numeric(18, 6), nullable=True),
        sa.Column("cost_amount", sa.Numeric(18, 2), nullable=True),
        sa.PrimaryKeyConstraint("organization_id", "source_row_number", name="pk_actual_product_usage"),
        sa.UniqueConstraint(
            "organization_id",
            "period",
            "customer_id",
            "customer_name",
            "product_code",
            "product_name",
            "meter",
            name="uq_actual_product_usage_grain",
        ),
    )
    op.create_index(
        "ix_actual_product_usage_org_period",
        TABLE,
        ["organization_id", "period"],
    )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)
    if TABLE not in set(inspector.get_table_names()):
        return
    op.drop_index("ix_actual_product_usage_org_period", table_name=TABLE)
    op.drop_table(TABLE)
