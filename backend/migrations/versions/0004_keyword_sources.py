"""Scoped keyword source observations."""
from alembic import op
import sqlalchemy as sa

from sellerpilot.schema import Money

revision = "0004_keyword_sources"
down_revision = "0003_profit_profiles"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "keyword_source_facts",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("account_id", sa.Integer, sa.ForeignKey("seller_accounts.id"), nullable=False),
        sa.Column("term_id", sa.Integer), sa.Column("asin_id", sa.Integer),
        sa.Column("day", sa.Date, nullable=False), sa.Column("end_day", sa.Date, nullable=False),
        sa.Column("query_volume", sa.BigInteger), sa.Column("impressions", sa.BigInteger),
        sa.Column("clicks", sa.BigInteger), sa.Column("orders", sa.BigInteger),
        sa.Column("title", sa.String(500)), sa.Column("brand", sa.String(180)), sa.Column("category", sa.String(180)),
        sa.Column("suggested_bid", Money()), sa.Column("job_id", sa.Integer, nullable=False),
        sa.Column("row_no", sa.Integer, nullable=False),
        sa.UniqueConstraint("account_id", "id"), sa.UniqueConstraint("account_id", "job_id", "row_no"),
        sa.CheckConstraint("end_day >= day"),
        sa.ForeignKeyConstraint(["account_id", "term_id"], ["search_terms.account_id", "search_terms.id"]),
        sa.ForeignKeyConstraint(["account_id", "asin_id"], ["asins.account_id", "asins.id"]),
        sa.ForeignKeyConstraint(["account_id", "job_id", "row_no"], ["import_rows.account_id", "import_rows.job_id", "import_rows.row_no"]),
    )
    op.create_index("ix_keyword_source_facts_account_id", "keyword_source_facts", ["account_id"])
    op.create_index("ix_keyword_source_lookup", "keyword_source_facts", ["account_id", "asin_id", "day"])


def downgrade():
    op.drop_table("keyword_source_facts")
