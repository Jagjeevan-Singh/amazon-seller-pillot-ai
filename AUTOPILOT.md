# AI AutoPilot

Open **Advertising → AI AutoPilot** in Demo or Manual mode. Under **Settings and strategy**, choose a strategy, configure limits, enable individual campaigns and save. **Run optimization** evaluates the saved settings. **Replay evidence** evaluates historical conversion forecasts. The dashboard date picker has no effect on either operation.

## Strategies and modes

Target settings take precedence over product, campaign and account settings. Scope overrides cannot relax the account bid bounds, movement limits or minimum cooldown. Profit Maximization seeks positive modeled contribution. ACoS Reduction adds an efficiency ceiling based on comparable attributed revenue. Profitable Sales Growth permits additional traffic within the contribution and account limits. Product Launch and Brand Awareness support explicitly budgeted exploration. Brand Defense requires a confirmed branded target. Inventory Clearance requires confirmed excess stock. Custom supports profit, efficiency or reach as its objective.

| Automation mode | Behavior |
| --- | --- |
| Off | Optimization runs are disabled |
| Analysis only | Computes results without persisting proposals |
| Recommendation only | Default. Stores actionable proposals for review |
| Approval required | Adds an explicit decision workflow. Demo approvals may apply simulated bids. Manual approvals record a review decision |
| Restricted automatic execution | Applies passing high-confidence bid reductions to the Demo simulation only |

Pause suspends local runs and application of pending proposals. The emergency stop persists in the active workspace and blocks both actions. Reset clears the stop and leaves AutoPilot paused until resumed. Changes to controls or evidence can invalidate earlier proposals. No scheduled optimization or Amazon dispatch is included.

## Evidence and calculations

- Metrics are evaluated at target grain. Manual mode uses normalized targeting reports, the configured attribution window, local inventory and the Profit Intelligence read model. Fresh stock needs a snapshot within seven IST calendar days. Missing evidence stays unavailable. Profit limits use the preceding 30 mature days and require a reliable comparable product cost basis.
- Record dated bids under **Bid and target observations**. Enter the largest effective placement and dynamic bidding multiplier using 10,000 for 1× and identify the promoted SKU if it cannot be resolved from the report. Manual increases also require an account spending limit and same-day confirmation that imported spend is complete. Use the attribution window supported by the source reports. [Amazon Ads attribution](https://advertising.amazon.com/help/GX7KDKHMWQYMJ385)
- The evidence window ends before the open attribution days. With prior CVR `p`, the posterior is `Beta(20p + orders, 20(1 − p) + clicks − orders)`. The 5th and 95th percentiles provide a 90% credible interval. Conversion records incompatible with a per-click model are held for review.
- The contribution cap uses maximum affordable advertising cost per attributed order multiplied by the lower CVR bound. Efficiency strategies can also impose a ceiling from target ACoS and comparable sales per attributed order. The optimizer divides the effective CPC ceiling by the worst-case bid multiplier and rounds the base ceiling down to paise.
- The default change cap is 10% per direction, with a three-day cooldown. Budget checks include observed daily spend and locally reserved modeled spend so multiple decisions do not reuse the same headroom. Exploration is opt-in, capped and retained for review. Missing evidence, stock shortages and negative or unverified economics can produce hold recommendations.
- Where enough observed bid regimes exist, a log–log response fit supplies a conditional traffic scenario. Proposed changes show the conditional effect and uncertainty when estimable, along with the metrics, dates, safety limits and approval requirement.

Historical replay scores one-day-ahead conversion predictions against later mature outcomes using a click-weighted Brier score. The conditional bid scenario assumes a traffic response and carries the conversion interval through to the contribution estimate. Observed historical bids can be confounded by budget, placement, demand, assortment and operator decisions. These records cannot establish what would have happened at a different bid or isolate incremental revenue.
