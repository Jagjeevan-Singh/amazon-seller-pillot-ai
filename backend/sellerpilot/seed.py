from datetime import date, datetime, timedelta
from hashlib import blake2s
from math import sin
from random import Random

from sellerpilot.config import CURRENCY, IST, MARKETPLACE, Mode, Settings
from sellerpilot.db import open_engine
from sellerpilot.demo_seed import seed_normalized
from sellerpilot.repository import DemoCampaignRepository

CAMPAIGNS = (
    ("sp-brand", "Brand Defence · Exact", "Sponsored Products", 1300, 6, 1350),
    ("sp-coffee", "Coffee Discovery · Auto", "Sponsored Products", 1850, 12, 840),
    ("sp-cold", "Cold Brew · Category", "Sponsored Products", 950, 9, 740),
    ("sb-store", "Bold & Brew · Store", "Sponsored Brands", 1500, 13, 1030),
    ("sp-broad-waste", "Instant Coffee · Broad Test", "Sponsored Products", 750, 24, 630),
)


def seed(repository: DemoCampaignRepository, attribution_days: int, end: date) -> None:
    rows = []
    for offset in range(180):
        day = end - timedelta(days=offset)
        seasonal = 1 + 0.24 * sin(day.toordinal() / 2.1)
        for campaign_id, name, kind, base_clicks, cpc, price in CAMPAIGNS:
            key = f"{day}:{campaign_id}:{attribution_days}".encode()
            rng = Random(int.from_bytes(blake2s(key).digest(), "big"))
            clicks = round(base_clicks * seasonal * rng.uniform(0.08, 0.16))
            low, high = (0.004, 0.014) if campaign_id == "sp-broad-waste" else (0.032, 0.066)
            orders = round(clicks * rng.uniform(low, high))
            rows.append(dict(
                dataset=Mode.DEMO.value, marketplace=MARKETPLACE, currency=CURRENCY,
                campaign_id=campaign_id, campaign_name=name, campaign_type=kind, day=day,
                attribution_days=attribution_days, spend_minor=clicks * cpc * 100,
                sales_minor=orders * price * 100, impressions=clicks * rng.randint(62, 108),
                clicks=clicks, orders=orders,
            ))
    repository.insert_day_facts(rows)


def seed_all(repository, attribution_days, end):
    seed(repository, attribution_days, end)
    seed_normalized(repository, attribution_days, end)


if __name__ == "__main__":
    settings = Settings()
    if settings.mode is not Mode.DEMO:
        raise SystemExit("Seeding is available only in Demo mode")
    engine = open_engine(settings.database_url)
    try:
        seed_all(DemoCampaignRepository(engine), settings.attribution_days, datetime.now(IST).date())
    finally:
        engine.dispose()
