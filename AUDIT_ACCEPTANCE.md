# SellerPilot AI acceptance audit · 9 December 2026

The audit ran the Next.js production build, FastAPI and migrated SQLite databases on Windows. Browser tests used independent seeded Demo and empty Manual databases, synthetic MFA users, loopback listeners and Chromium. Windows tools, databases, temporary files and test artifacts stayed on D:. Amazon requests in provider tests used mocked responses. No live advertising, listing, pricing or audience change was submitted.

**Passed** means the listed check ran and produced the expected result in its stated environment. **Failed** records an observed defect or failed first run. **Blocked** identifies an unavailable prerequisite. **Unverified** identifies acceptance evidence still missing.

The final full Pytest run passed 193 checks. Demo and Manual Chromium runs passed 22 distinct scenarios. The updated loading/error/empty scenario also passed on its own. The Manual-only AMC case was skipped in Demo and passed in Manual.

## Functional acceptance

| Area | Status | Evidence and scope |
| --- | --- | --- |
| Authentication and MFA | Passed | Chromium sign-in through an enrolled synthetic operator, anonymous API denial, sign-out and session revocation. Backend checks cover TOTP replay, password expiry and rotation, role restrictions, lockout, login throttling, origin enforcement and cookie attributes. |
| Navigation and responsive layouts | Passed | Registered workspace route and unavailable-route checks, dashboard chart and date controls, command palette, mobile drawer, keyboard focus return, theme switch and overflow checks at 320, 390, 768, 1024 and 1440 px. |
| Loading, errors and empty states | Passed | Chromium holds the dashboard response to verify the loading state, injects a 503, retries successfully and checks Manual empty-state rendering without Demo values. |
| Accessibility | Passed | Axe WCAG A/AA checks in Chromium on the registered workspace routes and light-mode mobile dashboard and campaigns. Playwright checks keyboard navigation and mobile focus. |
| Demo separation | Passed | Independent databases in the browser, with backend checks for account, workspace, marketplace, Demo, Manual and Production data scope. |
| CSV, XLSX and lineage | Passed | Manual browser CSV preview, mapping, commit, original-file retrieval and rollback. Backend import matrix exercises CSV and XLSX across report types, including sheet mappings, validation, exact decimals, original bytes and lineage. |
| Deduplication and rollback | Passed | Import suite covers duplicate and concurrent submissions, limits on overlapping facts, scoped retrieval and cleanup after rollback. |
| Metrics and contribution profit | Passed | Decimal-backed metric, attribution, Demo reconciliation, tax-basis, refund, cost provenance, ad-cost, scenario and export tests. Chromium compares products and saves a synthetic cost version. |
| Campaign management and launch | Passed | Chromium saves a view, creates and simulates a paused synthetic draft. Backend covers local hierarchy, scope, proposals and offline bulk template validation. |
| Bid recommendations | Passed | Chromium runs optimization and historical replay. Backend checks posterior uncertainty, economics and independent safeguards. Replay uses observational evidence. |
| Budget allocation | Passed | SciPy constraints, reserved allocations, incomplete pacing and inventory protections in Pytest. Chromium changes local policy and checks allocation output. |
| Smart negation and harvesting | Passed | Pytest covers protected phrases, delayed attribution, reviewed actions and available export templates. Chromium checks search-term results, keyword research and Recommendation Centre navigation. |
| Dayparting | Passed | Browser heatmap and schedule workflow. Pytest checks hourly source requirements, confidence, timezones, conflicts, stale evidence and restart-safe execution. |
| Inventory, pricing and competitors | Passed | Chromium checks inventory forecasting, observed competitor evidence and local price approval without dispatch. Backend covers missing counts, stockouts, manual floors, scoped watchlists, imported evidence and rollback. |
| Listing Builder and audit | Passed | Chromium imports existing content, drafts from facts, approves locally and restores a version. Pytest exercises claims, quantities, category schemas and mocked Ollama plans. |
| Business Assistant | Passed | Chromium runs the read-only chat and history workflow. Pytest checks evidence use, invalid-tool and prompt-injection handling, missing data and deterministic fallback. |
| Reporting and exports | Passed | Chromium builds, exports and schedules a report. Backend tests cover validated report specs, PDF/CSV/XLSX rendering, periods, local jobs and formula neutralization. |
| Notifications | Passed | Browser exercises notification controls and durable preferences. Backend checks thresholds, deduplication, cooldown and disclosure gating. |
| Recommendation decisions | Passed | Chromium reviews and records a synthetic outcome. Pytest covers bulk-review atomicity, revisions, conflicts, fenced execution and supported Demo compensation. |
| Emergency stop and audit history | Passed | Chromium sets and resets the global stop. Backend verifies execution refusal, scoped events, before-and-after receipts, unsafe input redaction and idempotent actions. |
| Provider switching and AMC | Passed | Demo and Manual readiness, separate local capability boundaries, disabled live states, synthetic AMC aggregates and disconnected Manual AMC in the browser. Pytest covers bounded mocked LWA/SP-API transport, retries, gates and reconciliation. |
| First browser startup attempts | Failed, resolved | Two Manual cases initially ran before Next.js finished building. The same cases passed after frontend readiness. Demo waiting for build readiness was also retried successfully. |
| Exhaustive interaction acceptance | Unverified | The browser suite navigated the registered module routes and exercised the workflows above. Every filter combination, input, tooltip, control state, screen-reader workflow and alternate browser still requires separate evidence. |

## Financial safeguards and fault handling

| Case | Status | Observed check |
| --- | --- | --- |
| Missing costs, zero sales or negative margins | Passed | Profit and optimizer tests keep unknown contribution unavailable, preserve evidenced costs and block or withhold unsafe recommendations. |
| Sparse conversions or delayed attribution | Passed | Fixture-driven optimizer, negation and scheduling tests check minimum evidence and exclude immature windows. |
| Unexpected spend or large bids | Passed | Local monitoring and admission tests check spend limits, overspending, bid step and placement ceilings. Amazon billing and delivery remain external. |
| Stockouts or stale reports | Passed | Inventory, AutoPilot, schedule and action-fence tests verify stock and recency gates where applicable. |
| Duplicate execution | Passed | Concurrent import and schedule tests, durable recommendation receipts and provider-contract mocks check duplicate handling. |
| Failed authorization or API errors | Passed | Test coverage includes permission and expired or invalid state, rate limits, retryable failures, timeouts and ambiguous result reconciliation using local or mocked providers. |
| Conflicting recommendations | Passed | Priority and collision tests cover stock precedence, overlapping negatives and incompatible actions. |
| Interrupted background jobs | Passed | Local recovery, coalescing, stale or expired work, emergency stop and duplicate-tick tests. Physical shutdown of the workstation during a job remains unverified. |

## Security and performance

| Check | Status | Evidence |
| --- | --- | --- |
| Access control, injection prevention and validation | Passed | Authentication and role tests, cross-account denial, typed validation, SQLAlchemy queries and closed assistant tool enumeration. SQL safety was checked using source and application tests. |
| Credential, report and log handling | Passed | Source secret scan, vault/rotation, request validation redaction, report minimization, encrypted backup and retention tests. A synthetic invalid password returned 401 with zero body-marker matches in the captured QA API logs. |
| Dependencies | Passed | `pip check`, `pip-audit` and `npm audit` reported no broken requirements or known vulnerabilities during the audit. The existing Starlette test-client deprecation warning remains. |
| Network binding | Passed | QA web/API and portable Ollama listened on loopback. Windows reported Defender real-time protection and all firewall profiles enabled. |
| Host security | Unverified | Firewall rule effectiveness, network segmentation, drive encryption, production TLS paths and end-to-end secret store or backup operations with owner data were outside the verified environment. |
| Excess inventory history work | Failed, fixed | Six summary-only paths materialized inventory chart history. These paths now skip it. In 20 paired calls over the same Demo database, output parity held for four SKU forecast summaries. The history path produced 244 chart points and averaged 68.20 ms with a 200,894-byte Python allocation peak. The summary path produced zero chart points and averaged 53.83 ms with a 163,598-byte peak. These measurements apply to the SQLite audit fixture. |
| Local AI memory contention | Failed, fixed | Previously, embeddings, listing and assistant requests could contend and use the daemon’s default retention. They now share a nonblocking inference slot per API process, fall back on contention and request configurable retention. The portable daemon limits parallel inference and resident models to one each. Contract and fallback tests cover the policy. |
| Local model environment | Passed | Portable Ollama responded on loopback and listed the installed `qwen2.5:7b` model at 4,683,087,332 bytes. |
| Local model resource measurements | Unverified | The workstation had roughly 3 GiB free at the model check. Peak inference memory, warm/cold latency and model quality were not measured on this run. |
| SQL query plans | Passed | SQLite EXPLAIN used `ix_inventory_lookup` for account-scoped inventory and `ix_integration_jobs_history` for scoped provider-job history. Retained those existing indexes. |
| PostgreSQL, rendering and cache load | Blocked / Unverified | PostgreSQL service was unavailable for import parity, migration and EXPLAIN ANALYZE. Chromium responsive charts and backend scheduler behavior were exercised. Sustained throughput, realistic owner-scale chart and cache profiling, and browser frame timing remain unverified. |

## Amazon-dependent acceptance

| Integration | Status | Remaining acceptance evidence |
| --- | --- | --- |
| Amazon Ads production and supported sandboxes | Blocked | Approved Ads API credentials, regional profile and grants, operation-specific authorization, report schemas, external bulk acknowledgement and executed change reconciliation. |
| SP-API production and operation-specific sandboxes | Blocked | Approved authorization and seller-role grants, account-specific catalog/fees/listing/finance/inventory/Brand Analytics coverage, contract validation and external reconciliation. |
| AMC production and Marketing Stream | Blocked | Eligible instance or subscription, privacy thresholds and grants, verified hourly delivery, reconciliation, audience activation authorization and acknowledgement. |
| Optional external notifications | Unverified | Owner consent and verified email or Telegram delivery were outside the audit. Local reporting and notifications remained available. |
