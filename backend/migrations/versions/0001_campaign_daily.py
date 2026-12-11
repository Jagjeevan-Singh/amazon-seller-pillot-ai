"""Initial daily campaign facts."""

from alembic import op
import sqlalchemy as sa

revision = "0001_campaign_daily"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "campaign_daily",
        sa.Column("dataset", sa.String(20), primary_key=True),
        sa.Column("marketplace", sa.String(2), primary_key=True),
        sa.Column("campaign_id", sa.String(60), primary_key=True),
        sa.Column("day", sa.Date(), primary_key=True),
        sa.Column("attribution_days", sa.Integer(), primary_key=True),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("campaign_name", sa.String(120), nullable=False),
        sa.Column("campaign_type", sa.String(40), nullable=False),
        sa.Column("spend_minor", sa.BigInteger(), nullable=False),
        sa.Column("sales_minor", sa.BigInteger(), nullable=False),
        sa.Column("impressions", sa.BigInteger(), nullable=False),
        sa.Column("clicks", sa.BigInteger(), nullable=False),
        sa.Column("orders", sa.BigInteger(), nullable=False),
        sa.CheckConstraint("attribution_days between 1 and 30", name="valid_attribution"),
        sa.CheckConstraint("spend_minor >= 0 and sales_minor >= 0", name="nonnegative_money"),
        sa.CheckConstraint("impressions >= clicks and clicks >= 0 and orders >= 0", name="valid_counts"),
    )


def downgrade() -> None:
    op.drop_table("campaign_daily")
