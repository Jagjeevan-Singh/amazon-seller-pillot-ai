"""Durable local dayparting action history."""
from alembic import op
import sqlalchemy as sa

revision = "0005_daypart_jobs"
down_revision = "0004_keyword_sources"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "daypart_jobs",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("account_id", sa.Integer, sa.ForeignKey("seller_accounts.id"), nullable=False),
        sa.Column("campaign_id", sa.Integer, nullable=False),
        sa.Column("policy_id", sa.Integer, nullable=False),
        sa.Column("revision", sa.BigInteger),
        sa.Column("slot", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("multiplier", sa.BigInteger),
        sa.Column("reason", sa.String(220), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("import_jobs", sa.JSON, nullable=False),
        sa.UniqueConstraint("account_id", "id"),
        sa.UniqueConstraint("account_id", "campaign_id", "slot", "revision"),
        sa.ForeignKeyConstraint(["account_id", "campaign_id"], ["campaigns.account_id", "campaigns.id"]),
        sa.ForeignKeyConstraint(["account_id", "policy_id"], ["automation_policies.account_id", "automation_policies.id"]),
        sa.CheckConstraint("status in ('simulated','pending','blocked','missed','expired','superseded')"),
    )
    op.create_index("ix_daypart_jobs_account_id", "daypart_jobs", ["account_id"])
    op.create_index("ix_daypart_jobs_history", "daypart_jobs", ["account_id", "campaign_id", "slot"])


def downgrade():
    op.drop_table("daypart_jobs")
