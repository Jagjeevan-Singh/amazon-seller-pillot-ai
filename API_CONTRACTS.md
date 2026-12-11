# API contracts

## Amazon API Integration Centre

Production authorization is configured locally with `scripts/amazon-authorization.ps1`, the encrypted Ads fields in the Integration Centre, or the interactive vault commands in [API_SETUP.md](API_SETUP.md). The first production adapters are read-only: Ads can verify India profiles and list Sponsored Products campaigns when the approved profile grants those operations; SP-API can verify India marketplace participation. Reporting, writes and browser OAuth callbacks remain explicitly gated until their official contracts and deployment callback are configured. See [API_CAPABILITIES.md](API_CAPABILITIES.md).

The prefix is `/api/v1/integrations`. Sign-in is required. Writes require the configured browser origin and `X-SellerPilot-Integration: 1`.

| Endpoint | Contract |
| --- | --- |
| GET | Existing capability summary plus India routing, connection states, operation grants and recent scoped jobs |
| PUT /{family}/configuration | Owner records scoped metadata. Ads also accepts client ID, redirect URI, profile ID, client secret and refresh token; the two secrets go directly to the encrypted vault and are never returned |
| DELETE /{family}/configuration/{revision} | Owner clears local configuration and invalidates cached verification |
| POST /{family}/validate | Owner checks readiness. Reports whether a real provider request was performed. Production performs only the verified read-only discovery for an explicitly configured provider; Demo and Manual never call Amazon |
| GET /ads/oauth/start | Owner-only. Creates an HTTPS EU consent URL with `advertising::campaign_management`, state and PKCE S256, and sets a short-lived HttpOnly state cookie |
| GET /ads/oauth/callback | Validates the state cookie, exchanges the one-time authorization code server-side and redirects to the Integration Centre. Client secrets and tokens never enter the frontend |
| GET /ads/profiles | Owner-only. Calls the authorized Ads Profiles resource and returns profile metadata for marketplace selection |
| POST /local/jobs | Demo or Manual reconciliation and report coverage. A UUID makes an exact replay idempotent |

The [integration contract register](INTEGRATIONS.md) documents official evidence, typed provider boundaries, and the operations pending verification.

## Authentication and security

`GET /api/v1/auth/status` reports enrollment and session state. On an unenrolled mode-scoped workspace, `POST /api/v1/auth/enroll` creates the first Owner and issues a session; it returns 409 once an active account exists. `POST /api/v1/auth/login` accepts username and password, then issues a server-side session cookie. `POST /api/v1/auth/password`, `/logout` and `/activity` use that session and require `X-SellerPilot-Auth: 1`. All browser writes require the configured origin. Business APIs return HTTP 401 without a valid session and 403 for unavailable roles or a session limited to rotation. Owner-only `GET /api/v1/security/status` returns settings, security events and vault metadata. Application MFA is disabled by owner configuration; Amazon's own authorization remains separate.

## Amazon Marketing Cloud

The prefix is `/api/v1/amc`. Mutations require `X-SellerPilot-Amc: 1` and reject cross-site requests. Disabled or unavailable operations return HTTP 409. Demo query and audience results are local synthetic aggregates.

| Method and suffix | Contract |
| --- | --- |
| GET | Mode, access, capability registry, Demo report catalog, schema and scoped activity summaries |
| PUT /connection or DELETE /connection/{revision} | Save or clear an unverified local connection reference |
| GET /reports/{report} | One of the five built-in aggregate Demo reports |
| POST /queries or GET /queries/{key} | Run SQL with a UUID for safe retry, or read the saved aggregate result |
| POST /templates or DELETE /templates/{key}/{revision} | Validate and save by name, or revision-check and archive a local template |
| POST /audiences | Create a UUID-bound Demo segment preview including suppression state |
| POST /audiences/{key}/{action} | Approve or simulate with explicit approval and the current revision |

## Report Builder and Notifications

The prefix is `/api/v1/reports`. Submissions require `X-SellerPilot-Reports: 1`. Demo and Manual use their own seller-scoped templates, runs and alerts.

| Method and suffix | Contract |
| --- | --- |
| GET | Dataset registry, saved template revisions and scheduled run history |
| POST /draft or /preview | Generate a validated specification or evaluate configured widgets |
| POST /export | Export live results with `format=pdf`, `csv`, or `xlsx` |
| PUT /templates | Create or update a version-checked report and IST schedule |
| POST /run-due | Reconcile durable due slots and refresh local alerts |
| GET /runs/{id} or /runs/{id}/export | Read or export a completed immutable snapshot |
| GET /notifications | Read history, unread count, preferences and configured channel availability |
| PUT /notifications/preferences or /notifications/read | Change thresholds and enabled channels or acknowledge scoped alerts |

## Business Assistant

`GET /api/v1/assistant` lists suggested questions, mode and Ollama configuration. `POST /api/v1/assistant/ask` requires `X-SellerPilot-Assistant: 1`. It accepts a bounded `question`, optional `sku` or `campaign` scope and prior validated tool names in `context`. Demo and Manual are supported. The response uses `application/x-ndjson` with `status`, `evidence`, and `complete` events. Each evidence record declares columns, matching row keys, scope dates, source, confidence, and a fixed workspace link. Decimal money serializes as strings. Analysis never creates approvals or executions.

## Operations Intelligence

The prefix is `/api/v1/operations`. Mutations and price previews require `X-SellerPilot-Operations: 1`. They run in Demo or Manual mode. SKU paths use the local numeric SKU ID.

| Method and suffix | Contract |
| --- | --- |
| GET /inventory | Current snapshots, dated history, SKU policies, forecast evidence, uncertainty and replenishment |
| PUT /inventory/{sku} | Save supplier lead time, coverage thresholds and recovery limits |
| GET /pricing | Latest item quotes, historical contribution, reference floors and local approvals |
| POST /pricing/{sku}/preview | Evaluate an editable Decimal price scenario and return its review token |
| POST /pricing/{sku}/approve | Recheck evidence and record an explicitly approved local proposal |
| GET or PUT /competitors | Read the watchlist or track/untrack an ASIN |
| GET /alerts | Review current material inventory, competitor pricing and profitability changes |

## Listing Builder

The prefix is `/api/v1/listings`. Submissions require `X-SellerPilot-Listings: 1`. Read and write scope binds to the current Demo or Manual account and Amazon India. Versioned requests carry the current `revision` and stale writes return 409.

| Method and suffix | Contract |
| --- | --- |
| GET with optional q | Search seller SKUs and ASINs and report adapter availability |
| POST /products | Register a known Manual seller SKU and optional owned ASIN |
| GET /{sku} | Latest baseline and proposal, version history, facts, constraints and audits. The path uses the local numeric SKU ID |
| PUT /{sku}/settings | Record operator-confirmed facts and local editorial limits |
| POST /{sku}/import or /definition | Store supplied JSON as a scoped version and retain its digest |
| POST /{sku}/generate or /audit | Generate verified-facts draft previews or evaluate edited copy |
| PUT /{sku}/draft | Append editable content to version history |
| POST /{sku}/approve | Explicitly approve the latest saved draft and stage a local proposal |
| POST /{sku}/restore/{version} | Copy a version's content into a new draft |
| GET /{sku}/versions/{version}/source | Download the original imported JSON |

## Dayparting

`GET /api/v1/dayparting` lists owned Sponsored Products campaigns and capabilities. `GET /api/v1/dayparting/{campaign}` returns saved policy, its revision, mature hourly evidence, recommendations, calendar, simulation and job history. `POST /api/v1/dayparting/{campaign}/preview` evaluates an unsaved policy. `PUT /api/v1/dayparting/{campaign}` saves its current revision and explicit approval. `POST /api/v1/dayparting/tick/now` reconciles the local worker. Writes require `X-SellerPilot-Dayparting: 1`. Multipliers are basis points.

## Keyword research

The prefix is `/api/v1/keyword-intelligence`. Mutations and research submissions use `X-SellerPilot-Keywords: 1`. The research routes operate on the current Demo or Manual account.

| Method and suffix | Contract |
| --- | --- |
| GET | Catalog choices, saved items, product context, tracked ASINs and embedding configuration |
| POST /research | Explicit inclusive IST scope, source-tagged observations and local analysis |
| PUT /product/{sku_id} | Save user-provided product and listing context |
| PUT /competitor | Save a manual ASIN note separate from imported catalog facts |
| GET /reverse/{asin} | Exact ASIN associations, owned targeting and supported listing gaps by date |
| POST /bulk | Favorite, tag, list, assign, remove, approve or revoke selected keywords |
| GET /handoffs/{sku_id} | Recent approved and still-supported local draft handoffs |

Each reported metric carries value, source, date coverage, confidence and available import row references. Unknown values are null. The source contracts are documented in the [keyword research guide](KEYWORDS.md).

## Campaign workspace

The prefix is `/api/v1/campaign-workspace`. Writes require `X-SellerPilot-Campaigns: 1`. Reporting dates use inclusive IST dates and INR values are decimal strings. Proposed bids and budgets use integer paise.

| Method and suffix | Contract |
| --- | --- |
| GET | Channel capabilities, date-scoped campaign hierarchy, launch catalog and local history |
| POST /launch/{preview\|save} | Validate and preview a Sponsored Products rollout or persist it as a pending proposal |
| POST /edit/{preview\|save} | Preview or save an account-scoped edit |
| POST /proposals/{id}/{approve\|simulate\|withdraw} | Record explicit approval, apply an approved Demo simulation or withdraw a pending or approved draft |
| POST /file/{id} | Validate an XLSX template with multipart `template` and `validate=true`, or download an approved Manual workbook |
| GET /proposals/{id}/observations | Match eligible operations against later dated imports and return source row references |

The history field `amazon_confirmation` stays null without an official acknowledgement. Export and Demo simulation have distinct local states. See the [campaign workspace guide](CAMPAIGNS.md).

FastAPI serves OpenAPI at `/openapi.json` and interactive docs at `/docs` on port 8000. Next.js uses the same-origin `/local-api` proxy.

| Method and route | Behavior |
| --- | --- |
| GET /health/live | Process liveness |
| GET /health/ready | Confirms database connectivity and the expected Alembic revision. Returns 503 on failure |
| GET /api/v1/overview?days=14 | Inclusive IST window ending today. Accepts 1–90 days. Returns source mode, date range, marketplace, currency, attribution window, totals, daily series and campaign rows |
| GET /api/v1/dashboard?days=30 | Current overview, equal-length prior overview when complete, business totals and inventory where supported, latest local fact date and Amazon synchronization status |
| GET /api/v1/integrations | Mode and capability availability for local data, Ads API, SP-API, AMC and Ollama |
| GET /api/v1/imports/types | Report identifiers, fields, required field groups and upload limit |
| POST /api/v1/imports/preview | Validate mapping, show up to 12 source rows, report date coverage and locate duplicates |
| POST /api/v1/imports/commit | Atomically create a committed or rejected import job and return its ID and counts |
| GET /api/v1/imports?limit=30&offset=0 | Paginated import history |
| GET /api/v1/imports/{id} | Job details, mappings, SHA-256, coverage and validation errors |
| GET /api/v1/imports/{id}/original | Byte-identical source file attachment |
| POST /api/v1/imports/{id}/rollback | Idempotently remove active projections from a committed job |
| GET /api/v1/profit | SKU observations, effective cost profiles, contribution metrics, evidence, warnings and ASIN totals |
| POST /api/v1/profit/{sku_id}/profile | Save an effective-dated cost profile version in the current account |
| POST /api/v1/profit/{sku_id}/simulate | Run a price, cost and advertising scenario without altering the profile |
| GET /api/v1/profit/{sku_id}/optimization | Scoped eligibility, estimated CPC ceiling in integer paise, target and break-even ACoS, and maximum ad cost per attributed order |
| GET /api/v1/profit/export | Download report as `format=csv` or `xlsx`, grouped by `grain=sku` or `asin` |

Both overview responses include decimal-string INR spend, ad sales and CPC, plus counts for orders, clicks and impressions. ACoS, CTR and ad CVR are percentage strings. ROAS is a multiplier string. Missing measures and undefined ratios return null. Ratios summarize known complete inputs before rounding. An empty data series and empty campaign array indicate no facts for the active window. Scope in this release is Amazon India only.

The dashboard accepts `days=1…90` or both `start=YYYY-MM-DD&end=YYYY-MM-DD`. Custom windows are inclusive, span at most 90 days and end by today's IST date. The prior window immediately precedes the selected dates and is withheld when either period lacks full daily coverage. The Demo business object includes total sales, orders, TACoS and contribution profit. `inventory` describes a synthetic snapshot independent of the reporting window. `latest_fact_day` is the latest fact in the local dataset at the configured attribution window. `last_sync_at` is null until remote synchronization is implemented.

Report writes require Manual mode and `X-SellerPilot-Import: 1`. Preview and commit receive multipart `file` and JSON-string `options`. Column mappings use zero-based indices and explicit null for an unmapped field. See the [Manual import guide](IMPORTS.md). Commit returns 201 when it creates a job, including rejected jobs with issues. Exact active duplicate uploads return 409 and the existing job ID. No partial facts from a rejected job are served.

Responses have `X-Request-ID` and `Cache-Control: no-store`. Invalid request or file format returns 422. Oversize uploads return 413. API throttling returns 429 with `Retry-After`. Datastore failures return 503.

Profit reads, scenarios and exports require `start` and `end` (inclusive IST) and accept `settlements_reconciled=true` to include compatible settlement lines after operator review. Demo and Manual data remain scoped separately. Profile writes require `X-SellerPilot-Profit: 1`. Financial amounts and ratios return decimal strings or null. See the [Profit Intelligence guide](PROFIT.md).

## AutoPilot

The prefix is `/api/v1/autopilot`. Writes require `X-SellerPilot-Autopilot: 1`. INR bids, costs and limits use integer paise. Strategy overrides use `campaign:<id>`, `product:<sku_id>` or `target:<provider_key>`.

| Method and suffix | Contract |
| --- | --- |
| GET | Current settings, scope choices, recorded bid observations, controls, observed spend and recent stored proposals |
| PUT /settings | Replace saved settings and eligible campaign IDs for the active account |
| PUT /observation/{target} | Record an effective-dated bid, worst-case multiplier and optional target evidence |
| POST /control/{action} | Persist `pause`, `resume`, `stop` or `reset` |
| POST /run | Compute recommendations from the saved settings and current local evidence |
| POST /approve/{identifier} | Record the decision in Manual or apply an eligible local Demo simulation. Retries reuse the recorded decision |
| GET /backtest | Return mature walk-forward prediction scores for enabled targets |

Proposal results include current and suggested values, action, data period, supporting metrics, posterior interval, applicable limits, conditional effect and approval requirement. Missing evidence and non-estimable effects return null. Stopped or stale mutations can return 409. The API supports Demo and Manual only. See the [AutoPilot guide](AUTOPILOT.md).

## Budget and search-term planning

The prefix is `/api/v1/planning`. The two kinds are `budget` and `negation`. Mutations require `X-SellerPilot-Planning: 1`. Money values are integer INR paise. Settings, sources, proposals and decisions are scoped to the active Demo or Manual account.

| Method and suffix | Contract |
| --- | --- |
| GET /{kind} | Saved settings, local scope, prerequisites and recent activity |
| PUT /{kind}/settings | Save budget and campaign constraints or keyword protections and harvest destinations |
| POST /{kind}/run | Generate a budget preview or search-term findings and save actionable proposal IDs |
| POST /{kind}/{id}/approve | Recompute and record local approval |
| POST /{kind}/{id}/withdraw | Withdraw a proposal or record withdrawal after export |
| GET /recommendations | Recent plans and decisions across AutoPilot, budgets and negation |
| POST /negation/review-file | Approved search operations as CSV with JSON `ids` |
| POST /negation/bulk-file | Approved search operations as XLSX. Manual only. Uses multipart `template` and `selection` with JSON `ids` |

An infeasible budget preview includes an explanation and no proposal IDs. Stale evidence, an active stop or missing approval returns 409. A proposal owned by a different account returns 404. See the [advertising planning guide](ADVERTISING_PLANNING.md).
## Recommendation Centre

The local prefix is `/api/v1/recommendation-centre`. Requests use the active account and mode. Sandbox and Production return HTTP 409. Writes require `X-SellerPilot-Recommendations: 1` and reject cross-site requests.

| Endpoint | Contract |
| --- | --- |
| GET `/` | Categories, scored opportunities, source status, overlapping changes, emergency state and the latest 100 centre audit events |
| POST `/review` | Apply `approve`, `reject`, `edit`, `snooze` or `reopen` to 1–40 references. Each reference has `key`, `revision` and `fingerprint`. A stale or invalid member aborts the batch |
| POST `/plan` | Preview ordered steps and exclusions for selected `keys`. A digest binds the eligible evidence, review revisions and control revision |
| POST `/execute` | Apply a fresh plan using its `keys` and `token`. The same receipt returns the original outcome. Failed source validations are recorded |
| POST `/revert` | Compensate a centre-managed Demo bid simulation using its current reference when the source snapshot still matches |

