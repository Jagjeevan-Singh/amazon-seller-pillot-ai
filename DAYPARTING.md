# Dayparting and schedule optimization

Open **Advertising → Dayparting** and select an owned Sponsored Products campaign. The module works in Demo and Manual mode. Demo schedules create simulated records. Manual schedules stage local pending records for review. Neither sends an Amazon update.

## Hourly evidence

Import a **Hourly campaign performance** report in the Import Centre. Use actual campaign-level hourly records, convert exported dates and hour-start values to IST before import, and map the click attribution basis and window. Keep one currency and campaign identity per row. Daily reports never populate the heatmap. Demo has no hourly observations until a genuine or explicitly synthetic hourly fixture is supplied. All scopes are account-isolated.

The heatmap shows CPC and spend from observed traffic. CVR, attributed orders, attributed sales and spend efficiency use mature, matching click-attribution observations. Bins exclude the report day until the full attribution window has elapsed. A campaign must have a uniquely linked product with a Profit Intelligence signal to receive recommendations. The default needs at least 60 mature clicks, three distinct traffic dates in the weekday/hour bin, three conversions for an increase, and hourly recency within seven IST days. Configure the window and thresholds in the policy. A beta-binomial 90% CVR interval is compared against the product's target cost per attributed order and observed CPC. Mixed evidence stays unchanged. Estimates are conditional on the campaign and cost evidence.

Heatmaps and calendars use the configured IANA timezone. A full observed source hour must fit a single target hour with a consistent offset. Cells on incompatible grids do not receive partial or fabricated observations. Regional fall-back may repeat a real hour with a different offset. Spring-forward skips nonexistent hours.

## Policy and calendar

- Manual schedules use weekly weekday and hour windows. End hours are exclusive. Split overnight windows at midnight.
- Recommended schedules recompute from source evidence when a new hour begins. Missing, stale or ambiguous data withholds scheduling recommendations.
- Holiday and promotion overrides use inclusive local dates and take precedence for that entire date range. Conflicting weekly windows or overlapping events are rejected.
- Multipliers are absolute relative to the baseline and capped from 80% to 120%. Preview and simulation show which observed hours a policy would have covered, their historical spend and a spend-weighted multiplier. They give no estimate of incremental orders or savings.
- Enabling a policy requires explicit local approval. An AutoPilot campaign in Approval required or Restricted automatic mode owns bid changes and blocks Dayparting. Global stop or pause blocks proposed actions. Pending records are superseded when policies are revised.

## Scheduler and recovery

**Run scheduler now** reconciles saved policies on demand. Set `SELLERPILOT_ENABLE_DAYPARTING_JOBS=true` in the project's `.env` and restart the API to enable the optional 30-second APScheduler worker. The project does not require a persistent external queue or AWS infrastructure. [APScheduler background and misfire behavior](https://apscheduler.readthedocs.io/en/3.x/userguide.html)

The SQL ledger and campaign policy cursor commit atomically under the account lock. Each campaign, policy revision and UTC hour has one durable job. Restart reconciles the current active slot and records eligible elapsed manual or override slots as missed within a 48-hour recovery horizon. Historical recommendations cannot be reconstructed from current evidence. No elapsed changes are sent to a provider. Records show simulated, pending, blocked, missed, expired and superseded states. A missing or rolled-back observed import invalidates affected pending records on reconciliation. Pending actions expire at the hour boundary. The worker retries failed transactions on later polls. Machine shutdown suspends processing until the API returns.

## Amazon Marketing Stream

The optional verified-hour reader contract accepts reconciled, scoped hourly observations from a future authorized adapter. A configured adapter's data would stay separate from imported facts, especially where the hourly grids differ. An unconnected capability is shown in the Integration Centre. SellerPilot ships no subscription, AWS infrastructure, ingestion credentials or Amazon mutation provider. [Amazon Marketing Stream](https://advertising.amazon.com/solutions/products/amazon-marketing-stream)
