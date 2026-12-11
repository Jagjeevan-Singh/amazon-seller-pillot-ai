from datetime import date

from sqlalchemy import BigInteger, CheckConstraint, Date, String, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class CampaignDaily(Base):
    __tablename__ = "campaign_daily"
    __table_args__ = (
        CheckConstraint("attribution_days between 1 and 30", name="valid_attribution"),
        CheckConstraint("spend_minor >= 0 and sales_minor >= 0", name="nonnegative_money"),
        CheckConstraint("impressions >= clicks and clicks >= 0 and orders >= 0", name="valid_counts"),
    )

    dataset: Mapped[str] = mapped_column(String(20), primary_key=True)
    marketplace: Mapped[str] = mapped_column(String(2), primary_key=True)
    campaign_id: Mapped[str] = mapped_column(String(60), primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    attribution_days: Mapped[int] = mapped_column(primary_key=True)
    currency: Mapped[str] = mapped_column(String(3))
    campaign_name: Mapped[str] = mapped_column(String(120))
    campaign_type: Mapped[str] = mapped_column(String(40))
    spend_minor: Mapped[int] = mapped_column(BigInteger)
    sales_minor: Mapped[int] = mapped_column(BigInteger)
    impressions: Mapped[int] = mapped_column(BigInteger)
    clicks: Mapped[int] = mapped_column(BigInteger)
    orders: Mapped[int] = mapped_column(BigInteger)


def open_engine(url: str):
    engine = create_engine(url, pool_pre_ping=True, hide_parameters=True)
    if engine.dialect.name == "sqlite":
        @event.listens_for(engine, "connect")
        def sqlite_foreign_keys(connection, _record):
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA secure_delete=ON")
    return engine
