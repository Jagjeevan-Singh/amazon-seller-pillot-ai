"""Revisioned connection metadata and account-scoped integration job receipts."""
from alembic import op
import sqlalchemy as sa

revision = "0011_integration_centre"
down_revision = "0010_security"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("external_api_connections", sa.Column("revision", sa.Integer, nullable=False, server_default="0"))
    op.add_column("external_api_connections", sa.Column("configuration", sa.JSON, nullable=True))
    op.add_column("external_api_connections", sa.Column("last_verified_at", sa.DateTime(timezone=True), nullable=True))
    op.create_table(
        "integration_jobs",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("account_id", sa.Integer, sa.ForeignKey("seller_accounts.id"), nullable=False),
        sa.Column("request_key", sa.String(40), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("source", sa.String(24), nullable=False),
        sa.Column("state", sa.String(24), nullable=False),
        sa.Column("cursor", sa.BigInteger, nullable=False),
        sa.Column("summary", sa.JSON, nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("account_id", "id"),
        sa.UniqueConstraint("account_id", "request_key"),
    )
    op.create_index("ix_integration_jobs_account_id", "integration_jobs", ["account_id"])
    op.create_index("ix_integration_jobs_history", "integration_jobs", ["account_id", "source", "kind", "id"])


def downgrade():
    op.drop_table("integration_jobs")
    with op.batch_alter_table("external_api_connections") as batch:
        batch.drop_column("last_verified_at")
        batch.drop_column("configuration")
        batch.drop_column("revision")
