# SellerPilot AI architecture

The Integration Centre injects the existing Demo and Manual repositories behind local adapters. Ads, SP-API, AMC and Stream use independent provider contracts. A scoped grant and report ledger sit between provider verification and the business workflows. The default composition has no remote dispatcher. [INTEGRATIONS.md](INTEGRATIONS.md).

The local API authorizes the active account with server-side sessions, Argon2id password hashing, lockout/rate limiting and role checks. Browser writes must originate from the configured workspace, and credential envelopes use a key outside the application database. Application MFA is disabled by owner configuration; Amazon authorization remains separate. [SECURITY.md](SECURITY.md).

Amazon Marketing Cloud separates the operation capability registry, an authorized provider protocol, the local Demo SQL engine, and account-scoped workspace records. The Demo SQL connection contains only in-memory synthetic aggregates. Official provider verification and Amazon privacy enforcement would govern any future live adapter. See [AMC.md](AMC.md).

The Recommendation Centre projects account-scoped source proposals and derived signals into a common decision contract. The pure domain planner ranks and resolves conflicts. A revisioned review store and the account audit ledger capture decisions independently of source proposals. Execution uses the existing module handlers under the same account lock and revalidates the plan against current data and automation controls. See [RECOMMENDATIONS.md](RECOMMENDATIONS.md).

Reporting translates user intent into allowlisted report specifications and uses existing normalized metrics and finance services. Persisted IST schedule slots use fenced leases and immutable output snapshots. Local alerts use seller-scoped evidence, fingerprints, cooldowns and a notification ledger. See [REPORTING.md](REPORTING.md).

Business Assistant separates question scope, an optional loopback Ollama tool selector, fixed read-only evidence services, and deterministic response rendering. It streams validated NDJSON status, evidence and completion records. The model sees the question and prior tool names only. Completed transcripts persist in mode-scoped browser storage. See [ASSISTANT.md](ASSISTANT.md).

Operations Intelligence uses a shared account-scoped inventory projection for the workspace, bid recommendations and budget allocation. Pricing applies Decimal scenario calculations to the Profit Intelligence cost model. Observed prices retain import lineage, and approval binds the scenario to its source evidence under the seller lock. See [OPERATIONS.md](OPERATIONS.md).

Listing Builder separates verified facts, pure draft and audit rules, scoped append-only listing versions, a loopback Ollama planner, and a local SP-API proposal adapter. Approval rechecks the current revision, product facts and loaded definition under the account lock. See [LISTINGS.md](LISTINGS.md).

Dayparting uses account-scoped hourly evidence, a pure weekday and timezone evaluator, a transactional SQL cursor and job ledger, and a local action provider. The optional APScheduler worker reconciles from durable state and skips expired time windows. An optional verified Amazon Marketing Stream reader is defined at the provider boundary. See [DAYPARTING.md](DAYPARTING.md).

Keyword research reads account-scoped normalized source facts and original import lineage through a local provider. Query, ASIN, recommendation and catalog rows preserve their separate source grains. Language scoring and profitability are derived locally. The workspace stores account-scoped collections and approvals in the policy ledger. Later draft handoffs verify that supporting import jobs remain committed. See the [keyword research guide](KEYWORDS.md).

The Windows workstation runs a Next.js App Router frontend, a loopback FastAPI process and a local database. Next proxies API calls on the same origin. Alembic owns schema changes. Native PostgreSQL is the primary store. SQLite is an explicit demo/test configuration.

| Layer | Responsibility |
| --- | --- |
| Frontend | One persistent workspace shell, shared route registry, interactive analytics, account scope and integration status |
| API | Typed requests, mode gates, health checks, request correlation and throttling |
| Domain | Decimal metrics and deterministic proposal validation |
| Repositories | SQLAlchemy records, scoped reads and transactional seed writes |
| Providers | Capability and typed read interface for Amazon and local data sources |
| Jobs | Optional single-process APScheduler maintenance |

Daily campaign facts use integral paise and explicit attribution windows. Paise avoids binary floating-point drift on SQLite and PostgreSQL. Application totals, ACOS, ROAS and CTR come from the same metric function. Ad-attributed sales are a separate measure from business sales. Dashboard date ranges use IST and include both endpoints.

Each mode has a distinct account scope. Demo fixtures and Manual imports use separate account IDs, and composite foreign keys keep projections, dimensions and provenance within their scope. Sandbox and Production return unavailable data until their own authorized adapters are implemented. Amazon Ads and SP-API grants are independent. [Amazon Ads API access](https://advertising.amazon.com/about-api) · [SP-API onboarding and sandbox](https://developer-docs.amazon.com/sp-api/docs/onboarding-overview).

The dashboard endpoint reads the selected and prior windows through the advertising provider. Demo uses deterministic source campaign facts and derives its normalized fixtures from them. Manual reads only campaign-grain daily ad facts for its advertising dashboard and selects one snapshot per campaign/date. Manual business figures use account-level sales, and inventory uses observed stock snapshots. The existing overview endpoint remains available. The metrics service computes ratios before display rounding and preserves unknowns. Data freshness uses the latest local fact date. The last Amazon synchronization timestamp stays empty until an official adapter records it.

The import pipeline applies a shared report specification to CSV and XLSX. Preview and commit use the same parser. Commit stores bytes and SHA-256, source rows, mappings and typed projections in one transaction. Job and row keys enforce lineage. Account-level locking serializes import writes. Active semantic keys protect against overlapping rows across compatible report types. Rollback removes serving projections and active keys while retaining source bytes, row lineage and audit outcomes.

New normalized monetary columns use PostgreSQL `NUMERIC(18,4)` and the SQLite compatibility path uses exact scaled integers. The original Demo advertising store continues to use integer paise. Each report grain, organizational scope and attribution basis is explicit in the active projections.

The global emergency-stop entry persists the active workspace's local execution gate. The backend enforces pause and emergency stop inside an account-level transaction before any simulation or approval can be committed.

Profit Intelligence uses account-scoped effective-dated SKU cost profiles. The repository reads complete SKU periods, exact-matched unit costs and operator-reconciled settlement lines. The Decimal profit domain normalizes tax, preserves source evidence and calculates return-adjusted contribution and advisory CPC ceilings. ASIN views roll up matched SKU values. Scenarios reuse the profit domain with explicit planning inputs and never persist profile updates. The deterministic bid validator can check a profit ceiling alongside approval and bid movement limits.

AutoPilot uses a typed local optimization provider, a statistical domain layer and an independent deterministic bid safety check. The provider joins mature daily targeting facts, inventory and Profit Intelligence without leaking another workspace's data. Existing automation and audit tables store settings, deduplicated proposals, approval outcomes and simulated executions. Future Amazon dispatch requires separate provider acknowledgement and reconciliation. Ollama has no execution authority. See the [AutoPilot guide](AUTOPILOT.md).

Advertising planning reads account-scoped normalized campaign budgets, daily performance, search terms, ad-group product mappings and stock. It reuses the Profit Intelligence read model and AutoPilot's attribution metrics, account safety controls and proposal tables. Pure domain functions perform SciPy allocation and search-term evidence checks. The planning API revalidates immutable proposals and serializes decisions using the account lock. The export adapter reads the supplied Amazon template header and produces an approved Sponsored Products workbook. See the [advertising planning guide](ADVERTISING_PLANNING.md).

The campaign workspace has a local reporting adapter with channel capability metadata. A deterministic launch domain builds paused Sponsored Products operations. The service validates scope, profitability, stock, budget bounds and AutoPilot controls before persisting proposal decisions. Simulations overlay Demo records at read time. Manual XLSX export reuses the template renderer and records a local export event. Imported state observations carry source lineage separate from Amazon acknowledgements. See the [campaign workspace guide](CAMPAIGNS.md).
