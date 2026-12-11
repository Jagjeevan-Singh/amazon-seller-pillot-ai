# Inventory, pricing and competitor intelligence

These modules operate on the Amazon India Demo or Manual workspace. Demo contains synthetic observations. Manual uses the current account's committed report rows. Live Amazon connections remain unconnected.

## Inventory Intelligence

Open [Inventory Intelligence](http://127.0.0.1:3000/inventory). Import dated inventory snapshots and daily SKU-level Sales and Traffic rows with units ordered. The inventory view keeps fulfillable, reserved and inbound quantities separate. An explicit aggregate takes precedence over location rows. When multiple locations have no reliable total, the SKU total stays unavailable.

The forecast uses up to 28 consecutive daily observations ending within three days of the current IST business date. It requires 14 usable days and excludes days with observed stockouts. Missing sales dates do not count as zero. Displayed uncertainty comes from a Student-t interval for daily velocity and a lead-time prediction buffer. The model assumes recent demand is representative. Stockouts without inventory coverage and changes to demand can make forecasts inaccurate.

Configure supplier lead time, review cadence, service level, critical thresholds and recovery hold by SKU. The reorder point equals expected lead-time demand plus safety stock. Suggested replenishment covers lead and review time and deducts fulfillable and reported inbound units. Reserved units are tracked separately. Verify shipment arrival dates before placing a replenishment order.

AutoPilot blocks growth and experimentation on critically low stock and withholds bid changes through a brief interruption. Budget Optimizer holds during confirmed outages and recovery, and blocks budget increases at critical cover. Excess stock prompts review of Inventory Clearance. Advertising controls still apply profitability, eligibility, approvals and spending limits. [Amazon FBA inventory definitions](https://developer-docs.amazon.com/sp-api/lang-en_EN/docs/fba-inventory-api).

## Pricing Intelligence

Open [Pricing Intelligence](http://127.0.0.1:3000/pricing). Use the Import Centre to load a dated own offer by SKU. An observed offer is distinct from historical revenue per unit. Complete the forward product cost profile in Profit Intelligence and review the reported tax basis before comparing prices.

The price floor is the first INR paise at which modeled contribution after ads meets the selected margin on net sales. The model holds the stated volume fixed, applies the recorded fee, discount and refund rules, and uses the configured GST rate only for an inclusive price. It shows separate observed margin and scenario margin. Scenario volumes default to complete observations over the latest 28 days. You can enter volumes and tax-adjusted ad cost directly. Where cost coverage is incomplete, changing in-period, or settlement-only, the forward floor stays unavailable.

Preview and approve a price locally. Approval requires a recent changed item offer with the same tax basis. The API rechecks the scenario against the source quote and the cost and sales evidence before staging an auditable record. Nothing is sent to Amazon.

## Competitor Monitor

Open [Competitor Monitor](http://127.0.0.1:3000/competitors), enter an ASIN and optionally label it. The monitor shows eligible authorized catalog and quote observations after import. Stop tracking to hide the ASIN from active monitoring and retain its source history. Demo examples **DEMOCP0001** and **DEMOCP0002** are synthetic.

Use the Import Centre's **Authorized price observations** report type to map CSV or XLSX columns.

| Column | Meaning |
| --- | --- |
| Date | Observation date in IST |
| SKU or ASIN | Fill only SKU for an own offer or only ASIN for a competitor observation |
| Price | Positive observed INR price with up to two decimal places |
| Offer Basis | **item** for the item price or **landed** for the landed offer |
| Tax Basis | **inclusive**, **exclusive**, or **unknown** |
| Evidence | Authorized source or a record reference |
| Currency / Marketplace | Optional scope columns, validated as INR / Amazon India |

Import catalog attributes using **Authorized catalog observations**. Forecasts and charts honor rollback immediately on refresh. Prices are grouped by offer and tax basis for meaningful comparisons. Pricing scenarios may display compatible watched item quotes for context. Competitor sales, rankings and unobserved attributes stay unavailable. The watchlist reads local imports and makes no Amazon requests. [Amazon SP-API onboarding and authorized use cases](https://developer-docs.amazon.com/sp-api/docs/onboarding-overview).

Open the notification centre to review current stock changes, price moves, offers below their margin floor and material declines in contribution. Alerts link to their workspaces and refresh from committed local observations.
