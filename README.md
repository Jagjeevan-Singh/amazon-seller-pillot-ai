# SellerPilot AI

The [Integration Centre guide](INTEGRATIONS.md) covers local connection configuration, reconciliation, provider contracts and verified wire references.

## Public website

The Next.js frontend includes an anonymous public layer at `/` with About, Features, Privacy Policy, Terms, Data Protection, Security, Cookie, Acceptable Use, Data Deletion, Contact and Support pages. The authenticated private workspace is available at `/dashboard`; public pages do not require FastAPI, PostgreSQL, Ollama or Amazon credentials. See [PUBLIC_WEBSITE.md](PUBLIC_WEBSITE.md), [LEGAL_PAGES.md](LEGAL_PAGES.md), [VERCEL_DEPLOYMENT.md](VERCEL_DEPLOYMENT.md) and [AMAZON_REGISTRATION.md](AMAZON_REGISTRATION.md) before publishing.

Each operating mode requires a named local operator. On a fresh workspace, the sign-in page offers **Create account** for the first Owner. Once an Owner exists, the same page supports registration in every mode; new accounts are pending and receive no confidential access until an Owner approves them. Application login uses the owner-configured username and password; Amazon API authorization remains separate.

```powershell
. .\scripts\local-environment.ps1
Set-Location backend
..\.venv\Scripts\python.exe -m sellerpilot.security_admin enroll YOUR_USERNAME --role owner
```

Choose a strong password and sign in with the named local operator. Forgot Password uses configured SMTP when available; otherwise an Owner can issue a one-time local recovery code from the account-management API. Provisioning, recovery and host hardening are documented in the [security runbook](SECURITY_RUNBOOK.md).

The [AMC guide](AMC.md) covers the optional local marketing measurement workspace, Demo SQL and audience simulation, and prerequisites for a future authorized connector.

The [Recommendation Centre guide](RECOMMENDATIONS.md) covers cross-module review, priority scoring, conflicts, approval, local execution and compensation.

The [reporting guide](REPORTING.md) covers natural-language reports, widget configuration, exports, local schedules, notifications and the D-drive Ollama launcher.

The [Business Assistant guide](ASSISTANT.md) covers supported questions, optional local Ollama, evidence and conversation history.

The [operations guide](OPERATIONS.md) covers SKU replenishment, contribution-based price scenarios and authorized competitor observations.

The [Listing Builder guide](LISTINGS.md) covers verified product facts, local Ollama drafting, listing imports, audits and approvals.

The [Dayparting guide](DAYPARTING.md) covers actual hourly reports, schedule approval, simulation, and the optional local scheduler.

The [keyword research guide](KEYWORDS.md) covers authorized reports, optional local embeddings, keyword collections and evidence-based Reverse ASIN.

The [campaign workspace guide](CAMPAIGNS.md) covers channel capabilities, Sponsored Products launch drafts, bulk edits, workbook exports and confirmation status.

The [AutoPilot guide](AUTOPILOT.md) covers strategy configuration, attribution maturity, bid observations, historical replay and local controls for Demo and Manual mode.

The [advertising planning guide](ADVERTISING_PLANNING.md) covers budget allocation, Smart Negation, same-SKU keyword harvesting, approvals and bulk workbooks.

Local Amazon India workspace for Bold & Brew. The Command Centre combines advertising, synthetic business performance, product rankings and stock alerts in Demo mode. The Manual Import Centre previews, maps, validates and tracks CSV and XLSX reports.

See the [Windows deployment guide](DEPLOYMENT.md) for the inspectable start, stop, health, backup, restore and update scripts. The [user guide](USER_GUIDE.md) explains every module and identifies Amazon-dependent capabilities.

Approved Amazon connections are configured through the [local production runbook](AMAZON_PRODUCTION.md). Do not paste client secrets or refresh tokens into chat. Production adapters are opt-in and start read-only.

## Start the Windows demo

Use Python 3.11+, Node.js 20.9+ and npm on D:. The Windows scripts default to `D:\video-tools\Python311\python.exe` and the Node distribution in the project's `.cache/toolchains/node`. For different D-drive installations, set the PowerShell environment variables `SELLERPILOT_PYTHON_EXE` and `SELLERPILOT_NODE_EXE` to their full executable paths. Put npm beside Node at `node_modules/npm/bin/npm-cli.js`.

Open PowerShell at the project root. Setup downloads dependencies into `.venv` and `frontend/node_modules`, initializes the local database in `data` and directs development caches, browser binaries and temporary files to the project's `.cache`. Subsequent Demo sessions can run offline. [Next.js system requirements](https://nextjs.org/docs/app/getting-started/installation).

```powershell
powershell -File scripts/setup.ps1
```

Run each server in its own PowerShell window at the project root.

```powershell
powershell -File scripts/start.ps1
```

For separate development terminals, the lower-level commands remain available.

```powershell
powershell -File scripts/start-api.ps1
```

Open [SellerPilot AI](http://127.0.0.1:3000) or run `powershell -File scripts/health-check.ps1`. Use `powershell -File scripts/stop.ps1` to stop owned services. Re-run `powershell -File scripts/init-db.ps1` to refresh the Demo through today's IST date or extend older 90-day datasets to 180 days for comparisons. Seed writes are idempotent. For a no-console workflow, double-click `SellerPilot.cmd` in the project folder; it starts the local services and opens the external browser automatically.

Open the command palette with Ctrl+K or Cmd+K. Date presets and custom ranges apply across workspace routes during the current session. The Compare control overlays the preceding equal-length period where both periods have complete coverage. Theme, sidebar state and Demo alert read state are saved in the browser.

## Use local PostgreSQL

1. Install PostgreSQL for Windows with its application data directory on D:. Create a dedicated local login and an empty database owned by it. Use pgAdmin or psql. [PostgreSQL Windows installers](https://www.postgresql.org/download/windows/).
2. On a fresh checkout, run `powershell -File scripts/setup.ps1 -PostgreSQL`. If `.env` already exists, edit it directly. Set `SELLERPILOT_DATABASE_URL` to the PostgreSQL URL in `.env.example`, replacing the user, database and URL-encoded password with your choices.
3. Run `powershell -File scripts/init-db.ps1` and start both servers as above. Use `-SkipSeed` with `init-db.ps1` or `setup.ps1` in other modes.

Optional local Podman PostgreSQL is also documented in [TESTING.md](TESTING.md). Add `-Analytics` to setup to install Pandas, NumPy, SciPy and scikit-learn for future optimization work.

## Operating modes

Set `SELLERPILOT_MODE` in `.env` and restart the API.

| Mode | Current behavior |
| --- | --- |
| Demo | Synthetic advertising, sales, profit, product and inventory figures, with an optional daily seed job |
| Manual | Local report and bulksheet imports with history and rollback. Campaign, account sales and inventory views read supported imported facts |
| Sandbox | Official providers show unconnected |
| Production | Opt-in official adapters perform only verified read-only discovery. SP-API marketplace participation and Ads profile/Sponsored Products campaign listing are currently supported; all writes and unverified resources remain locked |

For existing installations, run setup to install the additional import dependencies and apply the new migration. If the API is already configured for Manual mode, pass `-SkipSeed` to setup. Follow the [Manual import guide](IMPORTS.md) for report types, mappings and limits. Open **Business Operations → Profit Analytics** to compare product contribution, configure costs and run scenarios. See the [Profit Intelligence guide](PROFIT.md), [Architecture](ARCHITECTURE.md), [API contracts](API_CONTRACTS.md), [Security](SECURITY.md), [Testing](TESTING.md), [Roadmap](ROADMAP.md) and [Progress](PROGRESS.md).
