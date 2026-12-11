"""Local identity, revocable sessions and credential envelopes."""
from alembic import op
import sqlalchemy as sa

revision = "0010_security"
down_revision = "0009_amc_workspace"
branch_labels = None
depends_on = None


def scope():
    return [
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("account_id", sa.Integer, sa.ForeignKey("seller_accounts.id"), nullable=False),
        sa.UniqueConstraint("account_id", "id"),
    ]


def upgrade():
    op.create_table("security_users", *scope(),
        sa.Column("username", sa.String(64), nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("password_hash", sa.String(256), nullable=False),
        sa.Column("password_history", sa.JSON, nullable=False),
        sa.Column("totp_envelope", sa.LargeBinary, nullable=False),
        sa.Column("changed", sa.BigInteger, nullable=False),
        sa.Column("totp_step", sa.BigInteger, nullable=False),
        sa.Column("failures", sa.Integer, nullable=False),
        sa.Column("locked_until", sa.BigInteger, nullable=False),
        sa.Column("active", sa.Boolean, nullable=False),
        sa.UniqueConstraint("account_id", "username"),
        sa.CheckConstraint("role in ('owner','operator','viewer')"),
    )
    op.create_table("security_sessions", *scope(),
        sa.Column("user_id", sa.Integer, nullable=False),
        sa.Column("token_digest", sa.String(64), nullable=False),
        sa.Column("created", sa.BigInteger, nullable=False),
        sa.Column("seen", sa.BigInteger, nullable=False),
        sa.Column("rotation_only", sa.Boolean, nullable=False),
        sa.ForeignKeyConstraint(["account_id", "user_id"], ["security_users.account_id", "security_users.id"]),
        sa.UniqueConstraint("token_digest"),
        sa.Index("ix_security_sessions_user", "account_id", "user_id"),
    )
    op.create_table("security_vault", *scope(),
        sa.Column("name", sa.String(48), nullable=False),
        sa.Column("envelope", sa.LargeBinary, nullable=False),
        sa.Column("rotated", sa.BigInteger, nullable=False),
        sa.UniqueConstraint("account_id", "name"),
    )
    for name in ("security_users", "security_sessions", "security_vault"):
        op.create_index(f"ix_{name}_account_id", name, ["account_id"])


def downgrade():
    for name in ("security_vault", "security_sessions", "security_users"):
        op.drop_table(name)
