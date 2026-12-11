# SellerPilot AI progress

## 11 December 2026 · Public website and Amazon registration preparation

- Added an anonymous public homepage and legal information layer with About, Features, Privacy Policy, Terms of Service, Data Protection, Security, Cookie Policy, Acceptable Use, Data Deletion, Contact and Support routes. `/privacy` and `/terms` resolve to canonical pages.
- Moved the authenticated private workspace entry point to `/dashboard` while preserving existing workspace components and API protection. Public pages do not call the private backend, database, Ollama or Amazon credentials.
- Added responsive dark/light public styling, synthetic dashboard artwork labelled Demo data, legal-document anchor navigation, footer links, robots.txt, sitemap.xml and configurable `NEXT_PUBLIC_SITE_URL`.
- Added [PUBLIC_WEBSITE.md](PUBLIC_WEBSITE.md), [LEGAL_PAGES.md](LEGAL_PAGES.md), [PRIVACY_DATA_INVENTORY.md](PRIVACY_DATA_INVENTORY.md), [VERCEL_DEPLOYMENT.md](VERCEL_DEPLOYMENT.md) and [AMAZON_REGISTRATION.md](AMAZON_REGISTRATION.md). Operator legal name, jurisdiction and final HTTPS domain remain to be confirmed before publication.

| Verification | Result |
| --- | --- |
| Next.js production build | Passed; 45 routes generated |
| Anonymous public route check | Passed: homepage, legal pages, contact/support, robots and sitemap returned HTTP 200 |
| Private data boundary | Public pages contain no private dataset or API dependency; private APIs remain protected by the existing AuthGate and backend guard |

## 11 December 2026 · Account registration and password recovery

- Added production-safe registration in all four modes. The first account remains the mode-scoped Owner; subsequent self-registrations are pending approval and cannot become administrators.
- Added full name, username, email and password validation in the premium login gate, with confirmation matching, Create Account, Sign in and Forgot Password actions. Fixed the Chromium invalid `/v` pattern error that prevented the form from submitting.
- Added hashed, single-use 15-minute reset tokens, optional real SMTP delivery, generic recovery responses, one-time Owner-issued local recovery codes and session invalidation after reset. SMTP is never reported as sent when unconfigured.
- Added Owner account-management endpoints for listing, approving, activating/deactivating, deleting accounts with last-Owner protection and rotating recovery codes. Existing Amazon credentials and business data are untouched.
- Added migration `0012_account_recovery` for user profile/approval metadata and recovery records. The existing D-drive database was migrated successfully.

| Verification | Result |
| --- | --- |
| Authentication tests | 8 focused tests passed, including registration, approval, recovery-code reset and session invalidation |
| Full backend suite | **196 passed**, 1 existing Starlette/httpx deprecation warning |
| Frontend build | Next.js production compilation and TypeScript checks passed |
| Runtime | Production services restarted; registration endpoint returned validation (422) instead of the previous unauthenticated 401; health check passed liveness, readiness and frontend |

SMTP configuration remains optional. Without SMTP, an Owner must issue a recovery code from the local account-management controls; no hidden master password or bypass exists.

### 11 December 2026 runtime follow-up

- Resolved a stale Next.js production process serving an obsolete HTML chunk manifest after the account UI build. Restarted the frontend from the current build; every JavaScript chunk referenced by the live page now returns HTTP 200. The earlier chunk 500 was a deployment-process mismatch, not an authentication failure.
- At the owner's explicit request, promoted the verified local account `theboldandbrew` from pending Viewer to approved Owner. The password and Amazon credential vault were not read or changed; the promotion was recorded in the local audit history.
- Confirmed the Production SP-API adapter currently verifies marketplace participation only. It does not yet fetch sales, inventory, orders, catalog or reports; the Integration Centre now states this explicitly instead of implying that “Authorized” means full data synchronization.
- Added [LIVE_INTEGRATION_REPORT.md](LIVE_INTEGRATION_REPORT.md) documenting the trace from authorization to the empty Production serving tables and the exact remaining adapter, role and synchronization work. No fabricated Production records were created.

## 9 December 2026 · Approved Amazon API read-only stage

- Verified current official Amazon Ads and SP-API authorization and endpoint references. Added local-only Ads consent URL and callback exchange tooling, separate Ads and SP-API client identifiers, and opt-in Production adapter composition. Secrets remain in the Windows DPAPI-backed local vault.
- Added a read-only Amazon Ads adapter for the EU India route. It validates the configured India profile through `GET /v2/profiles`, then verifies Sponsored Products campaign listing through `POST /sp/campaigns/list`. It exposes no write, report or unsupported-resource operation.
- Retained the existing SP-API LWA refresh and India marketplace participation probe. Catalog, listings, inventory, orders, finance, report, Brand Analytics, AMC and Marketing Stream operations stay permission-limited until their current operation-specific roles and schemas are verified.
- Added [AMAZON_PRODUCTION.md](AMAZON_PRODUCTION.md) and [PRODUCTION_READINESS.md](PRODUCTION_READINESS.md) with local secret handling, authorization steps, shadow-optimization gates, official references, evidence and remaining owner verification.
- Added [API_SETUP.md](API_SETUP.md), [API_AUDIT_REPORT.md](API_AUDIT_REPORT.md) and [API_CAPABILITIES.md](API_CAPABILITIES.md), and aligned README/API contract language with the actual opt-in read-only Production adapters.
- Added a Production-only Integration Centre notice showing the local DPAPI vault commands without accepting secrets in the browser. Frontend production build passed after the change.
- Added `SellerPilot.cmd` and an `-OpenBrowser` startup option for one-click Windows launch; the checked-in launcher starts both loopback services and opens the external default browser without interactive PowerShell commands.
- Revised application authentication to owner-configured password-only login. Argon2id hashing, password history/expiry, lockout, rate limiting, secure sessions and role isolation remain active. Legacy encrypted TOTP columns are retained for database compatibility but are no longer required or read. Amazon authentication is unchanged; password-only application login is a documented security limitation.
- Restarted the Production workspace after the authentication change. Password-only security tests passed (6), combined security/provider tests passed (15), frontend production build passed, secret scan found 0 issues, and runtime health passed for API liveness/readiness, frontend and listeners.
- Added a first-run website **Create account** flow at `POST /api/v1/auth/enroll`. It creates only the first mode-scoped Owner, applies the existing password policy and Argon2id hashing, issues a secure session, and refuses subsequent enrollment attempts.

| Check | Result |
| --- | --- |
| Provider contracts | 9 integration tests passed, including mocked Ads India profile/campaign discovery, retry behavior, token rotation, pagination and fail-closed write handling |
| Secrets | No credentials used or requested in chat. Source secret scan remains clean after the new tooling |
| Live Amazon calls | Skipped pending local owner vault configuration and explicit profile/seller verification. No production request was issued by this session |

## 9 December 2026 · Windows local deployment

- Added inspectable `scripts/start.ps1`, `stop.ps1`, `health-check.ps1`, `backup.ps1`, `restore.ps1`, `update.ps1` and `onboarding.ps1`. Startup validates D-drive tools, applies migrations, starts owned loopback services, waits for readiness and records runtime logs and PIDs. Stop checks process ownership before terminating anything.
- Added encrypted backup rotation and non-destructive recovery verification wrappers around the existing security-admin implementation. Added optional `podman-compose.yml` for loopback PostgreSQL with a D-drive volume.
- Added [DEPLOYMENT.md](DEPLOYMENT.md) and [USER_GUIDE.md](USER_GUIDE.md), and removed the need for an execution-policy bypass from the primary README procedures. Amazon production features remain clearly disconnected until credentials and capability checks pass.
- Added [DEPLOYMENT_COMPLETION.md](DEPLOYMENT_COMPLETION.md) with delivered lifecycle controls, verification evidence and explicit operator sign-off items.
- Final lifecycle smoke completed. Health returned 200 for API liveness, API readiness and frontend, the controlled web restart returned the same results, and an encrypted synthetic SQLite backup restored successfully to a separate D-drive file before the disposable artifacts were removed. The first PowerShell health attempt exposed and then fixed non-interactive `Invoke-WebRequest` confirmation handling.
- Hardened `health-check.ps1` with an exact loopback `netstat` fallback for Windows hosts where `Get-NetTCPConnection` is restricted; the final runtime check passed all endpoints and listener checks.

## 9 December 2026 · Independent acceptance audit

- Ran the production Next.js build and FastAPI on Windows, with independently migrated seeded Demo and empty Manual SQLite databases on D:. Exercised the registered workspace routes and available workflows through authenticated Chromium. See the [acceptance matrix](AUDIT_ACCEPTANCE.md) for exact scope, adverse cases and remaining coverage.
- Removed chart history materialization from six inventory summary paths and narrowed stock queries to required columns. In the audit fixture, all four SKU summaries reconciled and summary wall time averaged 53.83 ms compared with 68.20 ms with history. Chart routes retain their time series.
- Bounded optional Ollama work to one active application inference per process with deterministic fallback on contention. The portable daemon accepts one parallel inference and keeps one model resident. The configurable idle retention defaults to 60 seconds.
- Added a browser check for dashboard loading and a test for all three local inference fallbacks under contention. The log canary confirmed that an invalid synthetic password request returned 401 and its body marker did not appear in captured API logs.

| Check | Result |
| --- | --- |
| Pytest | 193 passed on SQLite. One existing Starlette test-client deprecation warning |
| Playwright Chromium | 22 scenarios passed across Demo and Manual. The updated loading/error/empty scenario also passed in an independent rerun. The one Manual-only AMC case skipped in the Demo execution passed in Manual |
| Build and runtime | Production build passed. On the restored default ports, the web app and proxied readiness returned 200 and anonymous dashboard access returned 401 |
| Dependency and secret checks | Package consistency check, Python dependency audit, npm audit and source secret scan passed |
| Optional runtime | Portable Ollama advertised the installed local Qwen 7B model. Live inference and peak memory measurements remain unverified |

Next acceptance work includes PostgreSQL migration and import parity, owner-scale query and browser profiling, additional control states and manual assistive-technology coverage. Amazon live and sandbox acceptance depends on separately verified eligibility, grants and external acknowledgements. The [audit matrix](AUDIT_ACCEPTANCE.md) lists the required evidence.

## 6 December 2026 · Amazon API Integration Centre

- Added account-scoped connection configuration, regional marketplace validation, safe readiness checks, a capability registry and a local job history. Demo reconciliation and Manual import coverage remain available with no Amazon connection.
- Added separate Ads, SP-API, AMC, Stream, Manual and Demo interfaces. Demo and Manual are injected into existing application paths. Added scoped grant verification and a production operation guard.
- Verified the SP-API India mapping, Sellers v1 marketplace participation and LWA refresh contracts against Amazon documentation. The bounded HTTPS client has account-scoped token caches, a Sellers rate budget, safe retry behavior and guarded pagination.
- Added durable report reservation, idempotent receipts and reconciliation of ambiguous provider outcomes. The application records local jobs until a verified live adapter is installed. Production dispatch remains locked.
- Next, confirm the exact Ads India profile contract and operation-specific wire contracts, verify Bold & Brew’s authorized identity and grants, and exercise each registered adapter under approved scopes. Live Amazon calls, sandbox execution and PostgreSQL runtime remain outside this verification. See [INTEGRATIONS.md](INTEGRATIONS.md).

| Check | Result |
| --- | --- |
| Pytest | 192 passed. The eight integration tests cover mocked OAuth and Sellers requests, scope and permission checks, retries, pagination, idempotent provider receipts and Demo/Manual isolation. Restored pre-migration capability discovery after the initial regression run. The existing Starlette test-client warning remains |
| Playwright Chromium | Passed the authenticated Demo workflow for configuring a provider, checking readiness without a provider request, recording reconciliation and report coverage, and checking mobile layout and accessibility |
| Build and runtime | Next.js production build passed. Created an encrypted pre-migration backup on D:, applied `0011_integration_centre`, and found no Alembic drift. The restored local frontend returned HTTP 200, API readiness passed, and anonymous registry access returned HTTP 401 |
| Secret scan | No matching secrets in 197 source and template files |

## 6 December 2026 · Application security

- Added mandatory local sign-in with Argon2id, replay-resistant TOTP, configurable password rules, annual expiry, password history, persistent lockout, login throttling and revocable sessions. Added account-scoped Owner, Operator and Viewer authorization. The API denies unauthenticated access directly as well as through Next.js.
- Added same-origin write enforcement, nonce-based browser script policy, redacted validation failures, protected cookies and the Owner-only security settings and audit view.
- Added Windows DPAPI and separate-key POSIX vault envelopes, interactive credential lifecycle commands, encrypted SQLite backup and verified restore, restricted data ACL tooling and an explicit purge workflow for inactive report payloads. CSV and XLSX intake screen common buyer contacts and address fields.
- Reviewed the current India SP-API AUP and DPP. The [security runbook](SECURITY_RUNBOOK.md) contains the data flow and inventory, access policy, credential and data handling procedures, backup process, incident escalation within 24 hours and the six-month review cycle.
- Next, enroll the owner's named operator, verify D-drive volume encryption and legacy backup handling, and document any TLS proxy, network segmentation and IDS/IPS checks required for the intended deployment. Live Amazon access and PostgreSQL runtime were outside this phase's verification.

| Check | Result |
| --- | --- |
| Backend and build | 184 Pytest tests passed, including password and TOTP controls, revocation, role and mode isolation, body minimization, vault, retention and encrypted backup recovery. Next.js production build passed. The existing Starlette test-client warning remains |
| Playwright Chromium | 3 passed. Covered sign-in, API access gating, owner security audit, cookie protection, sign-out, CSP, the all-route accessibility scan and responsive mobile navigation |
| Dependencies and secrets | First Python audit found advisories affecting pip, setuptools and cryptography. Upgraded all three. The repeat Python audit and npm audit found no known vulnerabilities. The source and template scan found no matching secrets |
| Local migration and host | Encrypted the pre-migration SQLite snapshot, applied `0010_security` and verified Alembic consistency. The main workspace returned HTTP 200, the protected direct dashboard returned HTTP 401, and no default operator was enrolled. Verified restricted ACLs on the data directory and database, loopback listeners and Defender real-time protection. Windows Firewall profiles were enabled. Volume encryption, TLS termination, firewall ingress policy, network segmentation and IDS/IPS were unverified |

## 5 December 2026 · Amazon Marketing Cloud framework

- Added the optional AMC workspace with five synthetic aggregate reports, a bounded read-only Demo SQL console, named templates, query history and local connection metadata.
- Added the Audience Builder with aggregate previews, suppression for a small Demo cohort, explicit approval and a separate simulation step. Approval and simulation honor the global emergency stop.
- Added a capability registry that separates verified instance ownership, supported and granted operations, aggregate access and authorized activation destinations. Saving an instance reference never grants access. The provider protocol defines the future verified integration.
- Verified Amazon's public AMC documentation for reporting, audience operations and direct Sponsored Ads console access in India. Live integration still needs authorization for the Bold & Brew instance and current dataset and destination grants. No paid dataset or AWS dependency was added. See [AMC.md](AMC.md).
- Next, verify Bold & Brew instance and API access before implementing an official adapter. PostgreSQL runtime and live AMC were outside this verification run.

| Check | Result |
| --- | --- |
| Pytest | 178 passed overall. The 19 AMC tests also passed after tightening the future activation destination gate. The existing Starlette HTTPX client deprecation warning remains |
| Playwright Chromium | 4 passed. Both AMC scenarios and the workspace all-route WCAG A/AA and mobile navigation checks passed. Inspected the desktop AMC report layout |
| Build, schema and runtime | Next.js production build passed. Backed up SQLite on D:, applied `0009_amc_workspace` and found no Alembic schema drift. The restored Demo dashboard and AMC page returned HTTP 200 |

## 5 December 2026 · Recommendation Centre

- Added a unified, account-scoped queue for nine business categories. Recommendations show weighted priority factors, source evidence, current and proposed values, estimates or missing impact, risk, strategy and data period.
- Added individual and bulk approval, rejection, snoozing, reopening, review-note editing and audit history. Financial edits use the source module and generate a fresh proposal.
- Added deterministic conflict planning for inventory protection, campaign changes and overlapping harvest and negative targets. Plans bind current evidence and controls, apply one native change per run, reuse specialist safeguards, and return the original receipt on retry.
- Added distinct local review, approval, simulation, export and provider lifecycle states. Centre-managed Demo bid simulations support audited compensation if the latest bid and evidence still match. The global emergency stop fences approval, execution and compensation.
- Backed up the workspace SQLite database on D:, applied migration `0008_recommendation_reviews` and verified Alembic schema consistency. The production Next.js build and TypeScript checks passed.
- Authorized live dispatch and acknowledgements, owner-data calibration and PostgreSQL runtime verification remain pending. The centre supports local Demo simulation and Manual review or specialist export. See [RECOMMENDATIONS.md](RECOMMENDATIONS.md).

| Check | Result |
| --- | --- |
| Pytest | 159 passed, including atomic approval, stale evidence, emergency stop, account isolation, a native campaign simulation, Demo bid compensation and replay safety. The existing Starlette HTTPX client deprecation warning remains |
| Playwright Chromium | 5 passed. The centre flow, Budget Optimizer and Smart Negation passed, along with the all-route WCAG A/AA scan and responsive mobile navigation |
| Database and runtime | SQLite integrity check, Alembic migration and schema consistency passed. The running Demo workspace returned HTTP 200 for readiness and the Recommendation Centre page and API |
| Resolved during verification | Fixed the campaign-to-SKU account join, missing defaults in older budget forms and the browser status filter selector. The final checks above passed with these corrections |

## 3 December 2026 · AI Report Builder and automated notifications

- Added natural-language report drafting, 13 validated datasets, editable and reorderable widgets, comparable date windows, saved templates and PDF, CSV and XLSX exports. Existing normalized data and metric services supply the results.
- Added daily, weekly and monthly IST schedules with APScheduler, durable slots, fenced restart recovery, missed and failed statuses, and immutable downloadable snapshots.
- Added scoped notification history, unread state, threshold preferences, deduplication and cooldowns. In-app delivery is enabled. Desktop notices require browser permission. Optional email and Telegram require configuration and explicit disclosure confirmation and carry generic content only.
- Installed the official portable Ollama release and pulled `qwen2.5:7b` using the CLI. The executable, model, process profile and keys are on D:. Enabled local planning in the existing workspace configuration and verified an ambiguous prompt through the report drafting API.
- Next, validate owner report coverage and alert thresholds. Live external notification credentials, PostgreSQL and live Amazon integrations were outside this verification run. See [REPORTING.md](REPORTING.md).

| Check | Result |
| --- | --- |
| Pytest | 152 passed overall. All 15 reporting and assistant tests passed again after the final planner compatibility update. Starlette emitted its existing HTTPX test-client deprecation warning |
| Playwright Chromium | The reporting flow passed for natural-language drafting, reordering, charts, all three downloads, template scheduling, notification preferences and mobile accessibility. The workspace notification regression passed. The first reporting run exposed a select locator ambiguity, which passed after the locator was scoped by role |
| PDF inspection | Rendered and visually inspected a five-page comparison export after improving chart labels and keeping short tables with their charts |
| Schema and runtime | Backed up the local SQLite database on D:, applied the reporting migration and passed Alembic schema consistency. Both native routes returned HTTP 200 with the reporting worker enabled |
| Ollama | Verified `qwen2.5:7b` in the loopback registry and a live typed tool call. The updated report API selected a campaign widget using Ollama for an ambiguous request |

## 3 December 2026 · AI Business Assistant

- Added 11 scoped read tools for account, campaign, profit, search-term, inefficient spend, budget, inventory, listing, sales, recommendation and coverage evidence. Date handling uses completed IST business days, and attribution-sensitive screens use mature click outcomes.
- Added a loopback-only Ollama selector with a typed tool allowlist and deterministic fallback. The model receives the current question and previous tool categories. SellerPilot validates evidence, calculates metrics and renders the response. Free-form model text is discarded.
- Added streamed evidence cards, interactive charts, source workspaces, evidence-based strategy priorities, suggested questions and mode-scoped browser conversation history. Review priorities lead to existing approval workflows.
- Next, verify the optional tool-calling path against an installed Ollama model and calibrate answer coverage with the owner's authorized imports. See [ASSISTANT.md](ASSISTANT.md).

| Check | Result |
| --- | --- |
| Pytest | 145 passed, including eight assistant tests. Coverage includes hallucinated output, unauthorized mutation attempts, prompt injection, missing data, account isolation, maturity and authorized budget joins. An initial test fixture used the singular budget import key and passed after correction. Starlette emitted its existing HTTPX test-client deprecation warning |
| Playwright Chromium | Streamed evidence, chart switching, browser history, denied injection and mobile accessibility passed on a seeded Demo database |
| Build and runtime | Production build and TypeScript passed. No migration was required, and Alembic reported no schema drift on SQLite. The native D-drive assistant returned HTTP 200 and streamed a strategy with two evidence-backed priorities |
| External verification | A live Ollama service did not respond locally. The model contract used fixtures. Owner reports, live Amazon services and PostgreSQL were outside this verification run |

## 3 December 2026 · Inventory, pricing and competitor intelligence

- Added SKU-level stock history, available, reserved and inbound balances, demand forecasting with uncertainty, configurable supplier policies, stock coverage, safety stock, reorder points and replenishment quantities.
- Connected shared inventory evidence to AutoPilot and Budget Optimizer. Critical stock blocks bid and budget growth. Confirmed outages and recent recovery hold bid changes and budget reallocations. Excess stock prompts controlled clearance review.
- Added authorized CSV and XLSX price observations with source lineage, Decimal contribution price floors, adjustable GST and volume scenarios, current-offer rechecks and idempotent local approvals.
- Added an ASIN watchlist for scoped price and catalog observations. The notification centre surfaces material stock changes, below-floor prices, declines in contribution and observed competitor price moves.
- Next, validate owner report coverage and review forecast calibration against owner demand and supplier receipts. Live Amazon inventory, pricing and catalog adapters, price dispatch and Amazon reconciliation remain pending. See [OPERATIONS.md](OPERATIONS.md).

| Check | Result |
| --- | --- |
| Pytest | 137 passed. Coverage included inventory gaps and recovery, exact price floors, stale approvals, mode isolation, price imports in CSV and XLSX and competitor rollback. Starlette emitted its existing HTTPX test-client deprecation warning |
| Playwright Chromium | The operations workflow passed across all three routes with mobile and accessibility checks. Four workspace regressions passed in the suite and the notification regression passed on rerun after preventing acknowledgement before refresh completed |
| Build and runtime | Next.js build and TypeScript passed. The SQLite database was backed up on D: before migration, Alembic found no schema drift, and the native loopback app returned HTTP 200 for all three routes |
| External verification | Verification used synthetic and Manual fixture data. Owner reports, PostgreSQL and authorized Amazon services were outside this run |

## 3 December 2026 · Listing Builder and Listing Audit

- Added SKU and ASIN selection, Manual SKU registration, authorized Listings Items and simple JSON imports, and downloadable source versions with SHA-256 digests.
- Added verified product facts, side-by-side editing, optional loopback Ollama planning, templates for all copy and creative formats, and proprietary audits for existing and proposed copy. Generation carries the recorded composition, ingredients and net weight directly into the draft.
- Added configurable SKU-level limits, offline Product Type Definition checks, append-only draft and approval history, restoration and local SP-API proposals. A changed baseline, limit or fact sheet requires a fresh review before a current proposal preview is shown.
- Next, verify the owner's product facts and Product Type Definitions and test with a locally installed Ollama model. Authorized SP-API dispatch and Amazon issue reconciliation remain pending. See [LISTINGS.md](LISTINGS.md).

| Check | Result |
| --- | --- |
| Pytest | 128 passed overall. The seven listing tests passed again after adding the stale-approval assertion. Starlette emitted its existing HTTPX test-client deprecation warning |
| Playwright Chromium | The listing import, draft, approval and restoration flow passed on a fresh Demo database after correcting the audit meter markup. The mobile width and automated accessibility scan passed. Five workspace regression tests passed, including the all-route scan. The separate campaign launch workflow was skipped by its opt-in flag |
| Build and runtime | Next.js production build and TypeScript passed. Alembic found no schema changes. The native D-drive service returned HTTP 200 for `/listings`, and the API returned four Demo SKUs |
| Integration verification | Ollama adapter and Product Type Definition behavior were tested using fixtures. A running Ollama model, owner listing data, live SP-API and PostgreSQL were outside this verification run |

## 3 December 2026 · Dayparting and advertising schedules

- Added campaign-level schedules, an hourly evidence heatmap, a seven-day calendar, holiday and promotion overrides, bounded bid multipliers and historical schedule previews. Recommendations use actual hourly observations, mature attribution, Bayesian conversion intervals and a scoped Profit Intelligence signal.
- Added explicit schedule approval and an optional APScheduler worker. The durable ledger deduplicates campaign hours, logs missed manual windows on restart, expires stale pending actions and respects the shared AutoPilot emergency stop. Demo stages simulations and Manual stages local pending actions.
- Added an injectable Marketing Stream reader contract. Live Marketing Stream ingestion, Amazon dispatch, and validation against the owner's hourly data remain pending. See the [dayparting guide](DAYPARTING.md).

| Check | Result |
| --- | --- |
| Pytest | 121 passed, including eight Dayparting tests covering actual hourly report lineage and rollback, timezone transitions, insufficient or delayed evidence, approval, conflict and stop controls, restart, expiry and deduplication. Starlette emitted its existing HTTPX deprecation warning |
| Playwright Chromium | The Dayparting workflow passed, including preview, approval, Demo tick deduplication, mobile layout and the route accessibility scan |
| Next.js and schema | Production build, TypeScript, SQLite migration and Alembic schema consistency check passed |
| Native Windows startup | Existing SQLite data was backed up before migration. `/dayparting` returned HTTP 200, and its API listed four Demo campaigns. Node.js and Python listener executables were on D: |
| Git | Diff validation could not run because this workspace has no Git checkout metadata |
| External verification | PostgreSQL, owner hourly reports and live Amazon Marketing Stream were outside this verification run |

## 3 December 2026 · Keyword Intelligence and Reverse ASIN

- Added source-separated Keyword Intelligence from Ads search terms, Brand Analytics, Search Query Performance, Search Catalog Performance, recommendations and authorized catalog uploads. Report metrics retain dates, confidence and import row references.
- Added local clustering, search intent, branded labels, listing coverage, market association and campaign overlap indicators, long-tail ideas, profitability ranges and optional loopback Ollama relevance.
- Added Reverse ASIN tracking, authorized catalog and query associations, owned targeting evidence and supported listing gaps. Competitor sales, organic ranks, private advertising and unreported volumes remain unavailable.
- Added account-scoped favorites, tags, lists, campaign assignments and approved harvest handoffs to Campaign Launcher and AutoPilot. Handoffs are advisory, expire and honor import rollback.
- Next, validate owner export mappings and optional local models with a real authorized dataset. See the [keyword research guide](KEYWORDS.md).

| Check | Result |
| --- | --- |
| Pytest | 113 passed, including CSV and XLSX report mappings, source lineage, evidence isolation, unavailable competitor data and harvest rollback. Starlette emitted its existing HTTPX deprecation warning |
| Schema and startup | Alembic upgrade and schema consistency check passed on SQLite. The local database was backed up before upgrade. Both pages returned HTTP 200, and local Demo research returned three observed terms |
| Playwright Chromium | The keyword workflow and all five workspace regressions passed. The all-route WCAG check passed after increasing the native API keep-alive and repeating it against the running production build |
| Next.js | Production build and TypeScript passed |
| External verification | Owner reports, PostgreSQL and a running Ollama embedding model were outside this verification run |

## 3 December 2026 · Campaign Manager and Campaign Launcher

- Added a capability-aware campaign workspace with campaign and ad-group hierarchy, separate target and product performance, budget and state snapshots, date comparisons, stock and profit evidence, column controls, saved views and bulk selection.
- Added Sponsored Products launch plans for discovery, keyword research and performance, product and category targeting, brand defense and product launch. The wizard reconciles budgets, checks duplicate and conflicting targets and previews paused campaign creation.
- Added local approval, Demo simulation, Manual bulksheet preview and export, audit records and later imported-state matching. Amazon acknowledgements remain unavailable and separate from export status. The import adapter supports reads for Sponsored Brands and Sponsored Display.
- Next, test the owner's workbook with Amazon and add authorized integration, creative and audience eligibility. See the [campaign workspace guide](CAMPAIGNS.md).

| Check | Result |
| --- | --- |
| Pytest | 100 passed overall, including 13 campaign workspace tests. Fixtures covered scoped Manual import, approval and export, stock and bid rules, targeting-template examples and Demo simulation. Starlette emitted its existing HTTPX deprecation warning |
| Playwright Chromium | The new launch and saved-view flow and all five workspace checks passed. The comparison test passed after its campaign table locator was scoped to the performance panel |
| Next.js and Windows runtime | Production build and TypeScript passed. Both campaign pages returned HTTP 200 and the API was ready in Demo mode |
| External validation | Automated verification used SQLite and fixture workbooks. PostgreSQL campaign checks, owner-template acceptance and Amazon acknowledgement were not exercised |

## 1 December 2026 · Budget Optimizer and Smart Negation

- Added SciPy allocation with account and monthly pacing limits, launch and awareness reserves, campaign priority, commitments, inventory restrictions, fresh evidence and bounded budget movement. The workspace shows before-and-after amounts and conditional contribution and spend ranges.
- Added a local Sponsored Products search-term engine with attribution maturity, Bayesian CVR bounds, relevance and protection checks, exact and phrase exclusions, overlap review and same-SKU exact harvesting.
- Added immutable proposals, stale-evidence rechecks, account-level AutoPilot stop and scope controls, local approval and withdrawal, review CSV and template-derived Manual bulk XLSX. The Recommendation Centre surfaces bid, budget and search-term history together.
- Next, validate owner report coverage, Amazon bulk template variants and observable campaign delivery at different budgets. Amazon upload and external reconciliation are operator workflows. See the [advertising planning guide](ADVERTISING_PLANNING.md).

| Check | Result |
| --- | --- |
| Pytest | 87 passed, including nine planning tests covering normalized Manual imports, SciPy constraints, keyword safeguards, decisions, emergency-stop gating and workbook output. Starlette emitted its existing HTTPX test-client deprecation warning |
| Playwright Chromium | Both new planning tests and all five workspace regression tests passed. Dashboard comparison initially exposed a stale Demo fixture and passed after reseeding |
| Next.js and local startup | Production build and TypeScript passed. Budget Optimizer, Smart Negation and Recommendation Centre returned HTTP 200, with the local API ready in Demo mode |
| PostgreSQL and Amazon | Planning migrations were unnecessary. Automated verification ran on SQLite. Owner workbook acceptance, PostgreSQL planning and Amazon upload were outside this verification run |

## 1 December 2026 · AI AutoPilot and bid optimization

- Added a deterministic target optimizer with eight strategies and account, campaign, SKU and target configuration. It uses mature attribution data, Bayesian conversion intervals, scoped Profit Intelligence, placement multipliers, stock checks, spending limits and cooldowns.
- Added local campaign eligibility, dated bid observations, conditional bid scenarios, walk-forward conversion replay, five automation modes and persisted emergency-stop controls. Manual approvals are advisory. Restricted automatic changes are high-confidence reductions in the Demo simulation.
- Reused normalized reporting, approval, execution and audit tables. The optimization provider is local. Sandbox and Production stay unavailable on this route.
- Next, validate owner report coverage and reconcile observed placement multipliers, costs, attribution and bid histories. Scheduled runs, separate Budget Optimizer, Dayparting, negative-target automation and authorized Amazon dispatch remain pending. See the [AutoPilot guide](AUTOPILOT.md).

| Check | Result |
| --- | --- |
| Pytest | 78 passed overall. The focused AutoPilot suite passed all 15 tests, including the approval state and a real Manual report import against SQLite. Starlette emitted its HTTPX test-client deprecation warning |
| Next.js | Production build and TypeScript passed |
| Playwright Chromium | 6 passed on isolated Demo data, including optimizer and replay controls, persisted emergency stop, all-route accessibility and responsive workspace regression checks |
| Native Windows startup | Both services verified on loopback with D-drive runtimes. The AutoPilot page returned HTTP 200 and the API returned 10 Demo targets |
| PostgreSQL and Amazon | No AutoPilot-specific run against PostgreSQL or Amazon in this phase |

## 29 November 2026 · D-drive runtime

- Rebased the existing workspace virtual environment onto Python on D: and copied Node.js and npm into the workspace toolchain on D:.
- Updated the Windows scripts to keep project caches, Chromium, temporary files and runtime package paths on D:.
- Restarted both local services and confirmed their listening executables are on D:. Profit Intelligence loaded with four Demo products, including in Chromium from the D-drive cache. All 63 backend tests and the frontend type check passed.
- Found no SellerPilot-owned C-drive files to relocate or remove. The C-drive Playwright cache identified during the audit belongs to a different workspace.

## 29 November 2026 · Product Profit Intelligence

- Added effective-dated, account-scoped SKU cost profiles with input GST recovery, optional overhead and source evidence for entered costs, imported cost sheets and reconciled settlement lines.
- Added SKU and ASIN comparisons, tax-aligned gross and net revenue, before/after-ad contribution, operating profit, return adjustments, TACoS and break-even and target advertising limits.
- Added a planning-only price, conversion, spend and fee simulator, formula-safe CSV and XLSX exports, and a scoped advisory profit signal for the deterministic bid validator.
- SKU-level Manual reconciliation requires matching source reports and operator review. Account-level fee allocation and authorized fee-estimate adapters are still pending. The Command Centre retains its separate account-level Demo illustration.

| Verification | Result |
| --- | --- |
| SQLite backend | 63 tests passed, with the existing Starlette HTTPX deprecation warning |
| PostgreSQL 18.7 | Migration and schema drift check passed. Demo profit, profile save, advisory signal and XLSX export verified |
| Playwright Chromium | 6 passed, including SKU and ASIN comparison, scenario, cost edit, exports, mobile layout and axe checks |
| Next.js production build | Passed compilation and TypeScript checks |

See [PROFIT.md](PROFIT.md) for reconciliation, formulas and startup guidance.

## 29 November 2026 · Data foundation and Manual imports

- Added 48 normalized tables for account-scoped catalog, advertising, commerce, inventory, operations, import lineage and audit data. Alembic preserves the existing Demo facts.
- Added 18 report pipelines and an Import Centre with drag-and-drop, worksheet and header selection, positional column mapping, source preview, validation, overlaps, coverage, history and rollback. Original files remain downloadable after rollback.
- Connected Manual mode to eligible daily campaign, account-level sales and imported inventory facts. Shared metrics preserve nulls for unknown observations and distinguish them from known zeros. Advertising summaries exclude alternate reporting grains.
- Added 180 days of normalized Demo campaigns, search terms, sales, inventory, fees and costs. The fixtures include a low-return campaign, a zero-conversion search term, stock shortages and an incomplete targeting report.

| Verification | Result |
| --- | --- |
| SQLite backend | 53 tests passed, with the existing Starlette HTTPX deprecation warning |
| PostgreSQL 18.7 | 44 import and metrics tests passed against a disposable instance. Alembic detected no schema drift |
| Playwright Chromium | 5 workspace tests and 1 Manual import test passed, including accessibility, drag-and-drop, column mapping, commit, source download and rollback |
| Next.js production build | Passed compilation and TypeScript checks |

The report matrix uses synthetic fixtures informed by Amazon report definitions. Real owner exports remain untested in this workspace and may require remapping. Current Manual profitability still needs settlement and cost reconciliation. Bulk exports and Amazon execution remain pending. See [IMPORTS.md](IMPORTS.md) for source coverage and setup.

## 29 November 2026 · Workspace frontend

- Added an original dark and light workspace, a collapsible sidebar with seven groups, and 23 direct module routes.
- Added the global account selector, reporting dates, prior-period comparison, command palette, theme preferences, local stock alerts, data freshness and connection status.
- Connected the Command Centre and campaign views to the reporting API. Demo includes reconciled sales and contribution profit, product rankings, inventory, a conversion funnel and rule-based recommendations. Ads metrics include ACoS, TACoS, ROAS, CPC, CTR and ad CVR.
- Preserved the existing overview API, migration and provider boundaries. Expanded Demo ad history to 180 days so a full 90-day view can compare against the prior 90 days.
- Added prerequisite explanations for unavailable modules. Amazon synchronization and the emergency-stop execution gate remain unavailable. Recommendations use deterministic Demo rules while Ollama is pending.

| Workspace check | Result |
| --- | --- |
| Pytest | 9 passed, with the existing Starlette HTTPX deprecation warning |
| Playwright Chromium | 5 passed across all 23 routes, including keyboard controls, both themes, 320–1440 px layouts, and error and empty states |
| Automated axe scans | No violations in the configured WCAG A/AA checks across all dark routes and the light mobile dashboard and Campaign Manager |
| Next.js production build | Passed compilation and TypeScript checks, including all approved routes |
| Local preview | API readiness and desktop, light and mobile rendering verified against the seeded SQLite Demo |

The next backend phase remains Amazon India Sponsored Products report ingestion and import provenance. The workspace routes are ready to host those capabilities as they ship.

## 10 December 2026 · Independent 20-point implementation audit

The audit used the current source tree and running local services, not the roadmap alone. The attached architecture image was treated as reference material only.

| # | Area | Audit status | Evidence or limitation |
|---:|---|---|---|
| 1 | Architecture and foundation | Complete | Layered FastAPI/Next.js application, migrations, local modes and provider boundaries inspected. |
| 2 | Professional UI/UX | Complete with prior browser baseline | Responsive workspace, themes, module routes and accessibility checks are implemented; current production build passes. |
| 3 | Database and report imports | Complete for Demo/Manual | Normalized schema, lineage, validation, deduplication and rollback are covered; owner exports still require source-specific mapping. |
| 4 | Profitability engine | Complete for available evidence | Decimal-safe calculations, costs, taxes, returns, scenarios and exports are implemented; unreconciled fees remain unavailable rather than fabricated. |
| 5 | AutoPilot and bid optimization | Complete for Demo/Manual recommendations | Statistical recommendations and deterministic limits are present; no live write is enabled by default. |
| 6 | Budget optimizer and smart negation | Complete for advisory workflows | Constrained allocation, protected terms and approval states are implemented; Amazon delivery is not treated as a billing guarantee. |
| 7 | Campaign manager and launcher | Complete for local/proposed workflows | Tables, launcher preview and bulk export are present; creation or edits are not reported as confirmed by Amazon. |
| 8 | Keyword intelligence and Reverse ASIN | Complete for authorized/imported/manual inputs | No scraping, private competitor metrics or fabricated search volume. |
| 9 | Dayparting | Complete when hourly evidence exists | Schedules require actual hourly/imported data; daily totals are not expanded into fake hourly metrics. |
| 10 | AI listing builder | Complete as draft/audit workflow | Ollama/template fallback and approval/versioning work; SP-API publishing remains capability-gated. |
| 11 | Inventory and pricing intelligence | Complete as advisory workflow | Forecasts, stock protection and price scenarios work; autonomous price changes are disabled. |
| 12 | Local AI business assistant | Complete with deterministic fallback | Read-only validated tools and local-model fallback are present; no LLM action execution. |
| 13 | Reporting and notifications | Complete locally | Report specifications, exports, APScheduler jobs and local alerts are implemented; offline machines cannot run jobs. |
| 14 | Recommendation/decision centre | Complete locally | Consolidation, prioritization, conflict checks, approval, idempotency and audit states are implemented. |
| 15 | Amazon Marketing Cloud | Framework/demo only | Capability registry and disabled states exist; live AMC access, schemas and activation are unverified and not enabled. |
| 16 | Security implementation | Implemented and tested with documented limitation | Argon2id, sessions, lockout, RBAC, validation, redacted logs and secret scan pass. Application MFA is disabled by owner configuration; Amazon/provider authorization remains separate. |
| 17 | Amazon API provider framework | Partial, intentionally read-only | Ads profile/campaign discovery and SP-API marketplace participation adapters are implemented with official allowlists; operation-specific permissions and write contracts remain gated. |
| 18 | Testing and optimization | Partial audit complete | Full backend suite, compilation, secret scan and health checks pass. A new full browser matrix, live PostgreSQL run and live Amazon calls were not repeated in this audit. |
| 19 | Local deployment | Complete and verified | Windows scripts, production launcher and loopback health checks pass. |
| 20 | Approved production API integration | Partial/read-only | Authorization configuration and discovery are present, but production readiness still requires the owner to validate Ads and SP-API roles, marketplaces, token storage and a controlled read-only sync. |

### Audit verification

| Check | Result |
|---|---|
| Backend unit/integration suite | **195 passed**, 1 existing Starlette/httpx deprecation warning, 185.58 seconds |
| Python compilation | Passed (`compileall`) |
| Secret scan | Passed; 0 findings across 218 source/template files |
| Next.js production build | Passed compilation and TypeScript checks |
| Local health check | Passed API liveness, API readiness and frontend HTTP 200 |
| Prior Playwright baseline | 22 Chromium scenarios documented as passing across routes, responsive layouts, imports and accessibility; a complete re-run was not claimed here |

### Remaining manual or Amazon-dependent work

- Validate the owner’s live Ads and SP-API authorization, permissions and marketplace in the local Integration Centre; no secrets belong in chat or source files.
- Run a controlled read-only synchronization and reconcile its coverage against imported reports before enabling any write capability.
- AMC, Marketing Stream, Brand Analytics eligibility, listing publication, campaign writes and other advanced operations remain explicitly disconnected until their official capability and permission checks pass.
- PostgreSQL production-style verification and a fresh full Playwright run should be performed on the owner’s workstation after any environment-specific configuration changes.

### Exact local verification

```powershell
cd D:\BoldAndBrew_SellerPilotAI
. .\scripts\local-environment.ps1
.\SellerPilot.cmd
# or: powershell -NoProfile -File .\scripts\start.ps1 -SkipMigrations -Production -OpenBrowser
powershell -NoProfile -File .\scripts\health-check.ps1
```

Open `http://127.0.0.1:3000`. Stop services with `powershell -NoProfile -File .\scripts\stop.ps1`. The application remains local-first and does not require a paid service or cloud dependency.

## 29 November 2026 · Foundation

The workspace started empty. This release delivers a local, read-only advertising demo for Bold & Brew, scoped to Amazon India.

| Completed | What works |
| --- | --- |
| Business Command Centre | Date-filtered advertising KPIs, daily spend and attributed sales, and responsive charts |
| Campaign Manager | Four synthetic campaigns with sortable spend, ad sales, orders and ACOS |
| API Integration Centre | Demo, Manual, Sandbox and Production modes with explicit capability status |
| Backend and database | FastAPI, SQLAlchemy, Alembic, PostgreSQL and an explicit SQLite demo alternative, plus structured request logs and throttling |
| Metrics and safety | INR stored in integer paise, Decimal reporting, IST business days, configurable attribution and a deterministic bid policy with approval and change limits |
| Local operations | Windows setup and startup scripts, idempotent demo seed, optional daily APScheduler job and optional analytics libraries |

## Verification

| Check | Result |
| --- | --- |
| Windows PowerShell setup and startup | Configured SQLite Demo, seeded data, and launched both services on loopback |
| API liveness and readiness | Verified against the running demo |
| Pytest | 7 passed. Starlette emitted a deprecation warning about the installed HTTPX test client |
| Next.js production build | Passed compilation and TypeScript checks |
| Playwright Chromium | 2 passed. Covered date filtering, table sorting, provider status, and horizontal overflow at 320, 375 and 390 px |
| PostgreSQL 18.7 | Temporary password-protected loopback database passed migration, repeat seeding, readiness, summary reads and Alembic schema drift check |
| Optional Podman workflow | Documented. Not executed on this host |

## Foundation backlog at that release

Manual report imports and bulk exports, campaign writes and simulations, the optimizer suite, the audit ledger, Ollama inference and all official Amazon and AMC adapters are pending. The remaining seller, listing, inventory, profitability, reporting and keyword modules are tracked in [ROADMAP.md](ROADMAP.md). No Amazon calls or financial changes were made during verification.

## Next steps identified at that release

Implement Amazon India Sponsored Products report ingestion with explicit attribution mapping, file deduplication, import provenance and a separate owner dataset. Build bulk exports against a user-supplied official template before enabling simulated optimization workflows.

## 11 December 2026 · Ads connection configuration

Completed: Added authenticated Amazon Ads Client ID, masked Client Secret, Refresh Token, HTTPS Redirect URI and Profile ID fields to the Production Integration Centre. Client ID and OAuth metadata are scoped to the Ads connection; Client Secret and Refresh Token are written to the encrypted vault and never returned. The existing production Ads adapter can refresh tokens, call the EU Profiles endpoint and list Sponsored Products campaigns when the authorized profile grants those reads. SP-API rejects Ads-only credential fields. Focused integration/security tests: 17 passed. Frontend production build: passed.

Incomplete or externally dependent: A browser OAuth callback still requires an HTTPS deployment callback route registered in the Amazon security profile. Ads reporting ingestion, asynchronous report polling and all live writes remain gated until the corresponding official Ads contracts and account permissions are verified. No production success is simulated.

OAuth follow-up: Added EU consent URL generation, HttpOnly state validation, PKCE S256, server-side authorization-code exchange, callback redirect and authorized Ads profile retrieval. The exact return path is `/local-api/api/v1/integrations/ads/oauth/callback`; the deployed HTTPS hostname must be supplied by the operator. Integration tests: 9 passed; frontend build: passed.
