"""Persist report templates, scheduled snapshots and scoped alert history."""
from alembic import op
import sqlalchemy as sa

revision = "0007_report_workspace"
down_revision = "0006_price_observations"
branch_labels = None
depends_on = None


def scope():
    return (
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("account_id", sa.Integer, sa.ForeignKey("seller_accounts.id"), nullable=False),
        sa.UniqueConstraint("account_id", "id"),
    )


def upgrade():
    op.create_table("report_templates", *scope(),
        sa.Column("name", sa.String(100), nullable=False), sa.Column("revision", sa.Integer, nullable=False),
        sa.Column("spec", sa.JSON, nullable=False), sa.Column("schedule", sa.JSON, nullable=False),
        sa.Column("schedule_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("account_id", "name"))
    op.create_table("report_runs", *scope(),
        sa.Column("template_id", sa.Integer, nullable=False), sa.Column("slot", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(20), nullable=False), sa.Column("attempt", sa.Integer, nullable=False),
        sa.Column("lease_until", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)), sa.Column("spec", sa.JSON, nullable=False),
        sa.Column("snapshot", sa.JSON), sa.Column("error", sa.String(120)),
        sa.ForeignKeyConstraint(["account_id", "template_id"], ["report_templates.account_id", "report_templates.id"]),
        sa.UniqueConstraint("account_id", "template_id", "slot"),
        sa.CheckConstraint("status in ('running','complete','failed','missed')"))
    op.create_table("report_alerts", *scope(),
        sa.Column("kind", sa.String(32), nullable=False), sa.Column("subject", sa.String(180), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False), sa.Column("title", sa.String(180), nullable=False),
        sa.Column("detail", sa.String(500), nullable=False), sa.Column("path", sa.String(60), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True)), sa.Column("deliveries", sa.JSON, nullable=False),
        sa.UniqueConstraint("account_id", "fingerprint"))
    for table in ("report_templates", "report_runs", "report_alerts"):
        op.create_index("ix_" + table + "_account_id", table, ["account_id"])
    op.create_index("ix_report_runs_scope_status", "report_runs", ["account_id", "status", "slot"])
    op.create_index("ix_report_alerts_scope_kind", "report_alerts", ["account_id", "kind", "subject", "created_at"])


def downgrade():
    for table in ("report_alerts", "report_runs", "report_templates"):
        op.drop_table(table)
