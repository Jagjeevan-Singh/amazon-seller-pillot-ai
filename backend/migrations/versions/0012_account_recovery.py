"""Account registration, approval and local password recovery."""
from alembic import op
import sqlalchemy as sa

revision = "0012_account_recovery"
down_revision = "0011_integration_centre"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("security_users", sa.Column("email", sa.String(320), nullable=True))
    op.add_column("security_users", sa.Column("full_name", sa.String(160), nullable=True))
    op.add_column("security_users", sa.Column("approved", sa.Boolean, nullable=False, server_default=sa.true()))
    op.add_column("security_users", sa.Column("created_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("security_users", sa.Column("last_login", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_security_users_email", "security_users", ["account_id", "email"])
    op.create_table(
        "security_password_resets",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("account_id", sa.Integer, sa.ForeignKey("seller_accounts.id"), nullable=False),
        sa.Column("user_id", sa.Integer, nullable=False),
        sa.Column("token_digest", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("method", sa.String(24), nullable=False),
        sa.ForeignKeyConstraint(["account_id", "user_id"], ["security_users.account_id", "security_users.id"]),
        sa.UniqueConstraint("account_id", "id"), sa.UniqueConstraint("account_id", "token_digest"),
    )
    op.create_index("ix_security_resets_expiry", "security_password_resets", ["account_id", "expires_at"])
    op.create_table(
        "security_recovery_codes",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("account_id", sa.Integer, sa.ForeignKey("seller_accounts.id"), nullable=False),
        sa.Column("user_id", sa.Integer, nullable=False),
        sa.Column("code_digest", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["account_id", "user_id"], ["security_users.account_id", "security_users.id"]),
        sa.UniqueConstraint("account_id", "id"), sa.UniqueConstraint("account_id", "code_digest"),
    )


def downgrade():
    op.drop_table("security_recovery_codes")
    op.drop_table("security_password_resets")
    op.drop_index("ix_security_users_email", table_name="security_users")
    with op.batch_alter_table("security_users") as batch:
        for name in ("last_login", "created_at", "approved", "full_name", "email"):
            batch.drop_column(name)
