from dataclasses import dataclass
from datetime import date
from typing import Protocol

from sellerpilot.config import Mode
from sellerpilot.domain.metrics import CampaignFact


class AdvertisingReadProvider(Protocol):
    def daily_rows(self, start: date, end: date, attribution_days: int) -> list[CampaignFact]:
        """Read scoped Amazon India daily facts within an inclusive window."""


@dataclass(frozen=True)
class InventoryBalance:
    seller_sku: str
    fulfillable_units: int


class SellingPartnerReadProvider(Protocol):
    def inventory_balances(self) -> list[InventoryBalance]:
        """Read fulfillable inventory for the configured Amazon India seller."""


@dataclass(frozen=True)
class Capability:
    name: str
    status: str
    detail: str


def capabilities(mode: Mode) -> list[Capability]:
    local_status = "available" if mode is Mode.DEMO else "manual" if mode is Mode.MANUAL else "planned"
    amazon_status = "unconnected" if mode in {Mode.SANDBOX, Mode.PRODUCTION} else "disabled"
    return [
        Capability("Local dataset", local_status, "Synthetic fixtures" if mode is Mode.DEMO else
                   "CSV and XLSX report imports" if mode is Mode.MANUAL else "Official provider unconnected"),
        Capability("Amazon Ads API", amazon_status, "Requires an authorized adapter and Amazon Ads approval"),
        Capability("Selling Partner API", amazon_status, "Requires an authorized SP-API adapter"),
        Capability("Amazon Marketing Cloud", "planned", "Requires an eligible AMC instance and authorized connector"),
        Capability("Amazon Marketing Stream", "unconnected", "Optional verified hourly data provider. Local scheduling requires no AWS services."),
        Capability("Ollama", "optional", "Loopback models assist business questions, report planning and listing drafts. Local fallbacks are available."),
    ]
