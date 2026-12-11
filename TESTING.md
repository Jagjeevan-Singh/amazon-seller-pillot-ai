# Testing

Windows lifecycle smoke checks use the inspectable D-drive scripts. Run `scripts/setup.ps1`, `scripts/start.ps1`, `scripts/health-check.ps1`, `scripts/backup.ps1`, `scripts/restore.ps1` to a new recovery path, and `scripts/stop.ps1`. `scripts/update.ps1` takes a backup before migrations. These scripts do not require a machine execution-policy change. The full deployment procedure is in [DEPLOYMENT.md](DEPLOYMENT.md).

Anonymous public-site checks cover `/`, all legal routes, `/contact`, `/support`, `/robots.txt` and `/sitemap.xml` without session cookies. The authenticated private workspace is checked separately at `/dashboard`; public pages must never be used as evidence of private API access.

The 9 December 2026 independent audit results, check boundaries and remaining acceptance work are in [AUDIT_ACCEPTANCE.md](AUDIT_ACCEPTANCE.md). The Windows audit used a production frontend build, authenticated Chromium, seeded Demo and unseeded Manual databases on D:. Dashboard coverage explicitly verifies loading while an API request is outstanding, along with failure, retry and empty states. Local AI tests also check that assistant, listing and embedding calls can fall back when the shared inference slot is busy.

Run `tests/test_integrations.py` for mocked LWA and SP-API contracts, throttling and retries, provider grants, report receipts, local checkpoints and workspace isolation. Run `integration-centre.spec.ts` with `SELLERPILOT_TEST_INTEGRATIONS=1` against a disposable Demo database with its synthetic test operator. See [INTEGRATIONS.md](INTEGRATIONS.md) for the official evidence behind the mock contracts.

The approved-API audit also runs `pytest -q tests/test_integrations.py`, `python ..\scripts\scan-secrets.py`, `python -m compileall -q sellerpilot`, `npm.cmd --prefix frontend run build` and `scripts/health-check.ps1`. Live production verification is intentionally separate: it requires owner-entered vault credentials and an explicit Integration Centre readiness action; no automated test uses real Amazon credentials.

Authentication, origin checks, roles, account isolation, password lockout/rate limiting, backup, retention and privacy tests run in `tests/test_security.py`. The business-only backend regression harness isolates route behavior from authentication. Browser flow `security.spec.ts` requires a disposable pre-enrolled Demo operator and `SELLERPILOT_TEST_SECURITY=1`. Run authenticated legacy browser scenarios using `SELLERPILOT_E2E_STORAGE_STATE` from a separately authenticated disposable browser context. Keep session state on D: out of source control.

AMC checks use `..\.venv\Scripts\python.exe -m pytest tests/test_amc.py -q` from `backend` after loading the D-drive environment. They cover query isolation and bounds, connection and mode gating, idempotency, suppression and emergency stop. Set `SELLERPILOT_TEST_AMC=1` and run `amc.spec.ts` against a disposable Demo database. Set `SELLERPILOT_TEST_AMC_MANUAL_ORIGIN` to the loopback URL of a separate disposable Manual API for the disconnected browser scenario.

For Dayparting, run `..\.venv\Scripts\python.exe -m pytest tests/test_dayparting.py -q` from `backend` after loading the project's D-drive environment. Fixtures exercise actual hourly imports, suppression of immature conversions, daylight-saving transitions, policy conflict validation, restart recovery, duplicate ticks and emergency stop.

Keyword research checks use `..\.venv\Scripts\python.exe -m pytest tests/test_keyword_intelligence.py -q` from `backend` after loading the D-drive environment. For the browser flow, run `keyword-intelligence.spec.ts` with `SELLERPILOT_TEST_KEYWORDS=1` against isolated seeded Demo data.

Campaign workspace checks run with `..\.venv\Scripts\python.exe -m pytest tests/test_campaign_workspace.py -q` from `backend` after loading the project environment. Run `campaign-workspace.spec.ts` with `SELLERPILOT_TEST_CAMPAIGNS=1` against a disposable seeded Demo database. The browser test creates and simulates a paused draft, then saves a manager view.

Run backend tests from the repository root after setup.

```powershell
. .\scripts\local-environment.ps1
Push-Location backend
..\.venv\Scripts\python.exe -m pytest -q
Pop-Location
npm.cmd --prefix frontend run build
```

Run frontend tests against the two running Demo servers. Load the local environment first so Playwright installs and launches Chromium from the workspace on D:.

```powershell
. .\scripts\local-environment.ps1
Push-Location frontend
npx.cmd playwright install chromium
npm.cmd run test:e2e
Pop-Location
```

The backend suite uses temporary SQLite databases, runs Alembic and verifies decimal arithmetic, idempotency, operating-mode isolation, throttling and the independent bid gate. It also verifies historical comparisons, custom dates and that Demo business aggregates reconcile with daily and product rows.

Playwright exercises all approved module routes, real API-backed charts, date filters, campaign sorting, global controls, keyboard navigation, empty and error states, and widths from 320 to 1440 pixels. Axe runs WCAG A/AA rules on every route in dark mode and on the mobile dashboard and Campaign Manager in light mode. Automated scans cover a subset of accessibility requirements. [Playwright accessibility guidance](https://playwright.dev/docs/accessibility-testing).

The import integration matrix sends CSV and XLSX versions of every supported report through the preview, commit, lineage and rollback endpoints. It also covers custom headers, worksheet selection, exact decimal storage, concurrent duplicates, scoped reads and missing metrics. Set `SELLERPILOT_TEST_POSTGRES_URL` to a disposable empty PostgreSQL database and run `pytest -q tests/test_imports.py` from `backend` to rerun the matrix on PostgreSQL.

Start the app in Manual mode against a disposable local database to test the browser import workflow. Set `$env:SELLERPILOT_TEST_MANUAL = '1'` and run `npm.cmd --prefix frontend run test:e2e -- manual-import.spec.ts`. This test uploads a fixture and rolls it back, retaining its original and audit history.

The Profit Intelligence backend tests exercise GST and recovery arithmetic, zero-sales storage costs, refunds, impossible targets, incomplete evidence, settlement rollback, mode isolation, bid caps and export safety. Run the profit browser test with a disposable seeded Demo database. Set `$env:SELLERPILOT_TEST_PROFIT = '1'` and run `npm.cmd --prefix frontend run test:e2e -- profit.spec.ts`. That test saves a synthetic profile version.

## AutoPilot verification

The backend suite covers open attribution windows, posterior uncertainty, sparse evidence, missing or negative product economics, stock shortages, spend limits, placement ceilings, cooldown, scope precedence, observational replay and persisted execution gates. Load `scripts/local-environment.ps1` from the root, then run `..\.venv\Scripts\python.exe -m pytest tests/test_autopilot.py -q` from `backend`.

Start the web and API against a disposable seeded Demo database. Set `$env:SELLERPILOT_TEST_AUTOPILOT = '1'` and run `npm.cmd --prefix frontend run test:e2e -- autopilot.spec.ts`. The browser test modifies synthetic settings and exercises optimization, historical replay, WCAG scans and the global emergency stop.

## Advertising planning verification

Run `..\.venv\Scripts\python.exe -m pytest tests/test_planning.py -q` from `backend` after loading the D-drive environment script. The contract suite verifies SciPy constraints, infeasible and incomplete pacing, stock and inventory limits, attribution delays, typed approval and withdrawal, account isolation and template export.

Run the planning browser tests against an isolated seeded Demo database. Set `$env:SELLERPILOT_TEST_PLANNING = '1'` and run `npm.cmd --prefix frontend run test:e2e -- planning.spec.ts`. The tests save campaign and search protections, check budget outcomes and search findings, and exercise mobile layout and the Recommendation Centre.

## Report Builder verification

Load the D-drive environment script and run `..\.venv\Scripts\python.exe -m pytest tests/test_reporting.py -q` from `backend`. Tests cover natural-language validation, source grain and account isolation, formula-safe export, restart leases, expiry, alert deduplication, cooldowns and generic opt-in delivery using fixtures.

Set `$env:SELLERPILOT_TEST_REPORTING = '1'` and run `reporting.spec.ts` against a disposable seeded Demo database. The browser workflow covers drafting, chart configuration, preview, all three exports, template persistence, alert preferences and mobile accessibility.

## Business Assistant verification

Load the D-drive environment script and run `..\.venv\Scripts\python.exe -m pytest tests/test_assistant.py -q` from `backend`. The tests check local scope, missing data, malformed tool calls, untrusted model text, unauthorized operations, attribution maturity and loopback model routing using a fixture.

Set `$env:SELLERPILOT_TEST_ASSISTANT = '1'` and run `assistant.spec.ts` against a seeded Demo workspace. The Chromium workflow checks streamed evidence, chart controls, local history persistence and mobile accessibility.

## Operations Intelligence verification

Load the D-drive environment script and run `..\.venv\Scripts\python.exe -m pytest tests/test_operations.py -q` from `backend`. The tests cover uncertainty and missing sales days, stock recovery, exact price floors and tax bases, stale price approvals, authorized import lineage and competitor rollback.

Authentication acceptance coverage includes first-owner enrollment, production-safe registration, duplicate/invalid input handling, pending approval, owner approval, local recovery-code generation, single-use password reset, session invalidation and login with the replacement password. Run `..\.venv\Scripts\python.exe -m pytest tests/test_security.py -q` from `backend`.

Set `$env:SELLERPILOT_TEST_OPERATIONS = '1'` and run `operations.spec.ts` against a disposable seeded Demo database. It tests forecasting controls, the watchlist, price approval, operational alerts and mobile accessibility.

## Listing Builder verification

Load the D-drive environment script and run `..\.venv\Scripts\python.exe -m pytest tests/test_listing.py -q` from `backend`. The checks cover template fidelity, rejected model claims, schema validation, SKU and mode isolation, import lineage, version conflicts, approval and restoration.

Set `$env:SELLERPILOT_TEST_LISTINGS = '1'` and run `listing.spec.ts` against a disposable seeded Demo database. The Chromium workflow saves a synthetic fact sheet, imports a baseline, drafts and restores a saved version and scans mobile accessibility.

## Dayparting verification

Load `scripts/local-environment.ps1` from the root, then run `..\.venv\Scripts\python.exe -m pytest tests/test_dayparting.py -q` from `backend`. The suite exercises hourly import lineage and rollback, attribution maturity, timezone transitions, event precedence, duplicate ticks, restart recovery, expiration and emergency-stop gating.

Run `dayparting.spec.ts` on a disposable seeded Demo database with `$env:SELLERPILOT_TEST_DAYPARTING = '1'`. The Chromium test saves an approved event rule, ticks twice, and checks mobile layout and accessibility.

## PostgreSQL smoke test

Create an empty PostgreSQL database and configure its URL in `.env`. If you already use Podman, start a dedicated PostgreSQL container with a local-only published port. Set the environment variable to a unique local password before running the container.

```powershell
podman machine start
podman run -d --name sellerpilot-postgres -p 127.0.0.1:5432:5432 -e POSTGRES_USER=sellerpilot -e POSTGRES_PASSWORD -e POSTGRES_DB=sellerpilot -v sellerpilot-pg:/var/lib/postgresql/data docker.io/library/postgres:17
```

Run `scripts/init-db.ps1` twice. It should migrate and seed with the same resulting totals for the same date window. Start the API and confirm readiness reports `postgresql`. Start the web app and run the same Playwright suite to exercise this database path.
The Recommendation Centre checks run with `pytest tests/test_recommendation_centre.py tests/test_campaign_workspace.py tests/test_autopilot.py -q` from `backend` after loading the D-drive environment. Tests cover priority, keyword and inventory conflicts, atomic review, evidence revisions, emergency stop, stale financial evidence, idempotency, native Campaign Workspace simulation and AutoPilot bid compensation. Set `SELLERPILOT_TEST_RECOMMENDATIONS=1` to run `recommendation-centre.spec.ts` against a disposable freshly seeded Demo database for the browser approval and execution flow and mobile accessibility.

