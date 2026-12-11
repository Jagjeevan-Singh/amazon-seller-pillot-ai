from datetime import date

from sqlalchemy import Engine, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from sellerpilot.config import CURRENCY, MARKETPLACE, Mode
from sellerpilot.db import CampaignDaily
from sellerpilot.domain.metrics import CampaignFact


class DemoCampaignRepository:
    def __init__(self, engine: Engine):
        self.engine = engine

    def daily_rows(self, start: date, end: date, attribution_days: int) -> list[CampaignFact]:
        statement = (
            select(CampaignDaily)
            .where(
                CampaignDaily.dataset == Mode.DEMO.value,
                CampaignDaily.marketplace == MARKETPLACE,
                CampaignDaily.currency == CURRENCY,
                CampaignDaily.attribution_days == attribution_days,
                CampaignDaily.day.between(start, end),
            )
            .order_by(CampaignDaily.day, CampaignDaily.campaign_id)
        )
        with Session(self.engine) as session:
            return [
                CampaignFact(
                    spend_minor=row.spend_minor, sales_minor=row.sales_minor,
                    impressions=row.impressions, clicks=row.clicks, orders=row.orders,
                    day=row.day, campaign_id=row.campaign_id,
                    campaign_name=row.campaign_name, campaign_type=row.campaign_type,
                )
                for row in session.scalars(statement)
            ]

    def latest_fact_day(self, attribution_days: int) -> date | None:
        statement = select(func.max(CampaignDaily.day)).where(
            CampaignDaily.dataset == Mode.DEMO.value,
            CampaignDaily.marketplace == MARKETPLACE,
            CampaignDaily.currency == CURRENCY,
            CampaignDaily.attribution_days == attribution_days,
        )
        with Session(self.engine) as session:
            return session.scalar(statement)

    def insert_day_facts(self, rows: list[dict]) -> None:
        insert = pg_insert if self.engine.dialect.name == "postgresql" else sqlite_insert
        with self.engine.begin() as connection:
            statement = insert(CampaignDaily).on_conflict_do_nothing(
                index_elements=list(CampaignDaily.__table__.primary_key.columns)
            )
            connection.execute(statement, rows)
