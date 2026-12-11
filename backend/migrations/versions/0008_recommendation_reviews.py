"""Account-scoped review state for the unified recommendation queue."""
from alembic import op
import sqlalchemy as sa

revision = "0008_recommendation_reviews"
down_revision = "0007_report_workspace"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "recommendation_reviews",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("account_id", sa.Integer, sa.ForeignKey("seller_accounts.id"), nullable=False),
        sa.Column("item_key", sa.String(180), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("state", sa.String(24), nullable=False),
        sa.Column("revision", sa.Integer, nullable=False),
        sa.Column("note", sa.Text, nullable=False),
        sa.Column("snoozed_until", sa.DateTime(timezone=True)),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("snapshot", sa.JSON, nullable=False),
        sa.UniqueConstraint("account_id", "id"),
        sa.UniqueConstraint("account_id", "item_key"),
    )
    op.create_index("ix_recommendation_reviews_account_id", "recommendation_reviews", ["account_id"])


def downgrade():
    op.drop_table("recommendation_reviews")
