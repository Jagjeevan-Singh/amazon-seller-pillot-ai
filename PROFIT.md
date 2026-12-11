# Profit Intelligence

Open **Business Operations → Profit Analytics**. Use reporting dates to select the same inclusive IST period for sales, advertising and settlement evidence. Compare SKUs or group mapped variants by ASIN. Select a SKU to see its full calculation, source labels, warnings, cost editor and simulator. CSV and XLSX exports follow the selected grouping.

## Configure a cost profile

A profile applies from its effective date and each save records a version. Select a period covered by a single version. A profile or mapped unit cost that changes within a period can make contribution unavailable until the date range is narrowed.

Enter manufacturing or procurement, packaging, shipping, referral, closing, fulfillment, storage, promotion, refund, return handling, other variable costs and optional overhead. Each component can use an amount per unit, order or calendar day, a percentage, an imported unit cost or an imported settlement total. Leave an unknown component blank. Enter an explicit zero for a known non-applicable cost.

- An imported unit cost uses an exact component name on the SKU's cost sheet. An entered amount is labeled an estimate.
- Settlement actuals require a directly matched SKU, exact component name and compatible transaction type. The period confirmation means the operator has matched sales and settlement timing and checked the coverage for duplication and omissions. Unmatched amounts remain unavailable. Fees, refund principal and promotion lines are classified separately. Unallocated account fees require a user-specified allocation.
- Set each revenue source's actual GST basis. When an amount includes GST, enter the rate from your records. Input costs can specify the included GST rate and the recoverable share of that GST. The calculator applies your inputs and does not infer a tax rate or credit entitlement. Amounts already net of refunds or discounts are recorded once. [CBIC input tax credit rules](https://cbic-gst.gov.in/input-tax-credit-rules.html).
- Confirm SKU-only attributed purchases before using incremental estimates or bid ceilings. An advertised-product report can contain credit for purchases beyond the advertised SKU. ACoS divides ad spend by ad-attributed sales and is an attribution measure. [Amazon ACoS guide](https://advertising.amazon.com/en-gb/library/guides/acos-advertising-cost-of-sales) · [Amazon Ads attribution](https://advertising.amazon.com/help/GX7KDKHMWQYMJ385).

The app reads complete daily or exact-period SKU sales and advertised-product reports, mapped cost sheets and reconciled SKU settlement lines. Marketing attribution requires the workspace's configured click window. There is no connected fee-estimate API in this release. Demo amounts and allocations are synthetic.

The Command Centre retains its account-level Demo illustration. Use Profit Intelligence for SKU cost-profile results.

## Calculation basis

| Measure | Basis |
| --- | --- |
| Gross and net sales | Reported gross normalized to tax-exclusive values. Net subtracts only discounts and refund principal still outside the reported amount |
| Contribution before / after ads | Net sales minus variable costs, then minus ad spend after any declared recoverable GST |
| Estimated operating profit and profit per order | Contribution after ads minus allocated overhead when available. The per-order measure divides contribution after ads by observed orders |
| Return-adjusted profitability | Contribution includes net refund principal and return handling. The detail view displays their known combined impact and margin |
| Break-even and target ACoS | Break-even and target cost per attributed order divided by matched attributed sales per order |
| Maximum ad cost per attributed order | Positive contribution per observed order after reserving the target margin on net sales, multiplied by the estimated incremental share |
| Estimated profitable CPC | Maximum ad cost per attributed order × matched ad conversion rate, floored to a paise |
| TACoS | Ad cost divided by tax-exclusive net sales in the same period |
| Estimated incremental sales | Matched tax-exclusive attributed sales × the stated incremental share |

A missing component can withhold dependent outputs. Zero sales preserves a known cost or loss and makes revenue ratios unavailable. A multi-SKU ASIN view adds the available SKU amounts only when all constituent values are known. It withholds per-order metrics and ad ceilings because variants can share orders and economics.

## Simulator and optimization

Enter a gross selling price before discounts or refunds, baseline orders, units per order, ad clicks, conversion, spend and an incremental share. Expected attributed orders are clicks × conversion. Only their estimated incremental share is added to baseline orders. Scenario overrides can vary manufacturing, referral, fulfillment and closing costs. Matched historical settlement amounts are scaled by baseline order count as planning assumptions where available. Scenarios never update profiles.

The advisory optimization endpoint provides a floored CPC ceiling and a reason when the evidence is incomplete. The deterministic bid validator checks a supplied signal independently of other bid controls. No Amazon mutations are available.
