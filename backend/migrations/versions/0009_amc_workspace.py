"""Persist local, scoped AMC metadata and Demo workspace activity."""
from alembic import op
import sqlalchemy as sa

revision = "0009_amc_workspace"
down_revision = "0008_recommendation_reviews"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "amc_records",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("account_id", sa.Integer, sa.ForeignKey("seller_accounts.id"), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("record_key", sa.String(40), nullable=False),
        sa.Column("state", sa.String(24), nullable=False),
        sa.Column("revision", sa.Integer, nullable=False),
        sa.Column("payload", sa.JSON, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("account_id", "id"),
        sa.UniqueConstraint("account_id", "kind", "record_key"),
    )
    op.create_index("ix_amc_records_account_id", "amc_records", ["account_id"])
    op.create_index("ix_amc_records_history", "amc_records", ["account_id", "kind", "updated_at"])


def downgrade():
    op.drop_table("amc_records")
