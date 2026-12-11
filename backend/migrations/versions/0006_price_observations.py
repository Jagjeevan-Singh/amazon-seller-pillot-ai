"""Add rollback-aware, account-scoped price observations."""
from alembic import op
import sqlalchemy as sa

from sellerpilot.schema import money

revision = "0006_price_observations"
down_revision = "0005_daypart_jobs"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "price_observations",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("account_id", sa.Integer, sa.ForeignKey("seller_accounts.id"), nullable=False),
        sa.Column("sku_id", sa.Integer),
        sa.Column("asin_id", sa.Integer),
        sa.Column("day", sa.Date, nullable=False),
        money("price"),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("offer_type", sa.String(12), nullable=False),
        sa.Column("tax_basis", sa.String(12), nullable=False),
        sa.Column("evidence", sa.String(180), nullable=False),
        sa.Column("job_id", sa.Integer, nullable=False),
        sa.Column("row_no", sa.Integer, nullable=False),
        sa.UniqueConstraint("account_id", "id"),
        sa.UniqueConstraint("account_id", "job_id", "row_no"),
        sa.ForeignKeyConstraint(["account_id", "sku_id"], ["skus.account_id", "skus.id"]),
        sa.ForeignKeyConstraint(["account_id", "asin_id"], ["asins.account_id", "asins.id"]),
        sa.ForeignKeyConstraint(["account_id", "job_id", "row_no"],
                                ["import_rows.account_id", "import_rows.job_id", "import_rows.row_no"]),
        sa.CheckConstraint("(sku_id is null) <> (asin_id is null)"),
        sa.CheckConstraint("price > 0"),
    )
    op.create_index("ix_price_observations_account_id", "price_observations", ["account_id"])
    op.create_index("ix_price_history", "price_observations", ["account_id", "sku_id", "asin_id", "day"])


def downgrade():
    op.drop_table("price_observations")
