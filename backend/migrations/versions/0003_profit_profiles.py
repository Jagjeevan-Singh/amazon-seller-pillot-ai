"""Effective-dated product economics profiles."""

from alembic import op
import sqlalchemy as sa

revision = "0003_profit_profiles"
down_revision = "0002_normalized_data"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "profit_cost_profiles",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("account_id", sa.Integer, sa.ForeignKey("seller_accounts.id"), nullable=False),
        sa.Column("sku_id", sa.Integer, nullable=False),
        sa.Column("effective_from", sa.Date, nullable=False),
        sa.Column("configuration", sa.JSON, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("account_id", "id"),
        sa.ForeignKeyConstraint(["account_id", "sku_id"], ["skus.account_id", "skus.id"]),
    )
    op.create_index("ix_profit_cost_profiles_account_id", "profit_cost_profiles", ["account_id"])
    op.create_index("ix_profit_profiles_lookup", "profit_cost_profiles", ["account_id", "sku_id", "effective_from", "id"])


def downgrade():
    op.drop_table("profit_cost_profiles")
