from collections import defaultdict
from datetime import date

from pydantic import BaseModel

from sellerpilot.config import CURRENCY, MARKETPLACE, Mode
from sellerpilot.domain.metrics import CampaignFact, Metrics, summarize


class DailyMetrics(BaseModel):
    day: date
    metrics: Metrics


class CampaignMetrics(BaseModel):
    id: str
    name: str
    kind: str
    metrics: Metrics


class Overview(BaseModel):
    mode: Mode
    marketplace: str = MARKETPLACE
    currency: str = CURRENCY
    timezone: str = "Asia/Kolkata"
    attribution_days: int
    start: date
    end: date
    metrics: Metrics
    series: list[DailyMetrics]
    campaigns: list[CampaignMetrics]


def overview(rows: list[CampaignFact], mode: Mode, start: date, end: date, days: int) -> Overview:
    by_day: dict[date, list[CampaignFact]] = defaultdict(list)
    by_campaign: dict[str, list[CampaignFact]] = defaultdict(list)
    campaigns: dict[str, CampaignFact] = {}
    for row in rows:
        by_day[row.day].append(row)
        by_campaign[row.campaign_id].append(row)
        campaigns[row.campaign_id] = row
    return Overview(
        mode=mode, start=start, end=end, attribution_days=days, metrics=summarize(rows),
        series=[DailyMetrics(day=day, metrics=summarize(group)) for day, group in sorted(by_day.items())],
        campaigns=[
            CampaignMetrics(id=key, name=row.campaign_name, kind=row.campaign_type, metrics=summarize(by_campaign[key]))
            for key, row in sorted(campaigns.items())
        ],
    )
