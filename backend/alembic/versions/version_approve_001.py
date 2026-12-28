"""Approval mark on forecast and budget versions.

Revision ID: version_approve_001
Revises: product_usage_001
Create Date: 2026-12-28

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "version_approve_001"
down_revision: Union[str, None] = "product_usage_001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("forecast_versions", sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("budget_versions", sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True))
    op.execute("update forecast_versions set approved_at = promoted_at where promoted_at is not null and approved_at is null")
    op.execute("update budget_versions set approved_at = promoted_at where promoted_at is not null and approved_at is null")


def downgrade() -> None:
    op.drop_column("budget_versions", "approved_at")
    op.drop_column("forecast_versions", "approved_at")
