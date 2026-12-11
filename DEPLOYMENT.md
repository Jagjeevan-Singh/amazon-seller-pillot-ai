# Windows deployment

SellerPilot is designed to run locally on Windows with all project files, runtimes, caches, reports, database files and model data on D:. The scripts do not change the machine execution policy, disable Defender or open a network listener. They bind the API, frontend and optional Ollama service to loopback.

## First setup

Open PowerShell in the repository root and run the following under the current user policy.

```powershell
.\scripts\setup.ps1
.\scripts\onboarding.ps1 -Demo
```

`setup.ps1` creates the D-drive virtual environment, installs pinned project dependencies, installs the frontend lockfile and applies migrations. `onboarding.ps1` creates a local Demo profile and records non-secret onboarding choices in `.cache/onboarding.json`. It never asks for or stores Amazon credentials. Use `-Force` only after taking a backup.

The guided wizard covers business, marketplace, mode, budget, margin, AI preference and the remaining product, cost, report, security and optional API steps are completed inside the application. Demo mode is immediately usable without Amazon credentials.

## Start, stop and health

```powershell
.\scripts\start.ps1
.\scripts\health-check.ps1 -Detailed
.\scripts\stop.ps1
```

Use `.\scripts\start.ps1 -Production` only to serve the already-built frontend. Use `-StartOllama` to start the D-drive portable Ollama process. The startup script runs `alembic upgrade head`, waits for API readiness, then waits for the frontend. It records owned process IDs and logs in `.cache/runtime`.

For a no-console workflow, double-click `SellerPilot.cmd` in the project folder. It invokes the same checked-in startup script, waits for API and frontend readiness, and opens the external default browser at `http://127.0.0.1:3000`. It does not contain credentials or modify Windows execution policy.

If the machine is restarted, run `start.ps1` again. For optional startup-at-login, create a shortcut to `powershell.exe -NoProfile -File D:\BoldAndBrew_SellerPilotAI\scripts\start.ps1` in the current user's Startup folder, or create a Task Scheduler task that runs only after the user logs on. Keep the task scoped to the user and do not store credentials in the task. Scheduled APScheduler jobs cannot execute while the machine is offline. Inspect `.cache/runtime` logs after recovery.

## Backups and recovery

```powershell
.\scripts\backup.ps1 -Keep 7
.\scripts\restore.ps1 -Backup .cache\backups\sellerpilot-20261209-120000.db.enc -Output .cache\recovery\verified.db
```

Backups use the existing authenticated encrypted SQLite format and prompt for an independent passphrase. The script rotates old encrypted generations only inside `.cache/backups`. Restore always writes a new verified database and does not replace the active database. Review the recovered file and update `.env` manually after stopping services if a controlled activation is required. Keep the passphrase separate from the backup file. PostgreSQL deployments should use a local least-privilege `pg_dump` role and restore drill documented in `SECURITY_RUNBOOK.md`.

## Safe updates

```powershell
.\scripts\update.ps1 -BuildFrontend
```

The update takes an encrypted backup, applies migrations, optionally builds the frontend and runs health checks. Dependency installation is opt-in with `-InstallDependencies`. If a build or migration fails, the existing installation is not replaced. Stop the services before changing `.env` or activating a recovery database.

## Optional Podman PostgreSQL

Install Podman using its official Windows distribution, keep the Podman machine and volume on D:, and set a local password and data path in the current PowerShell session.

```powershell
$env:SELLERPILOT_POSTGRES_PASSWORD = 'use-a-local-secret-manager'
$env:SELLERPILOT_PODMAN_PG_DATA = 'D:\SellerPilotData'
podman machine start
podman compose -f podman-compose.yml up -d postgres
```

Set `SELLERPILOT_DATABASE_URL` in `.env` to the local PostgreSQL URL, then run `.\scripts\init-db.ps1 -SkipSeed`. Podman is optional and no cloud account, Docker Desktop or recurring service is required. The manifest exposes PostgreSQL only on `127.0.0.1`.

## Production and Amazon connections

Production mode stays capability-locked until authorized credentials, verified permissions, connection checks and safety gates pass. Amazon APIs, AMC, Marketing Stream, outbound notifications and live advertising changes remain explicitly disconnected until configured by the owner. The application remains fully functional in Demo and Manual modes.
