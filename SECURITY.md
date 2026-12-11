# Security

The Integration Centre accepts non-secret configuration only. Verified grants bind the account, marketplace, external principal, mode and revision. Local configuration and sandbox fixtures cannot enable production dispatch. The LWA and Sellers transports have fixed HTTPS allowlists and disabled redirects. Credential rotation and provider-side revocation are independent of local connection settings. [INTEGRATIONS.md](INTEGRATIONS.md).

SellerPilot enforces named local operator authentication, Argon2id password hashing, password history and expiry, server-side sessions, lockout/rate limiting and account-scoped authorization. Application MFA is disabled by owner configuration; this is a documented security limitation and does not change Amazon's own authentication or authorization. Read the [security runbook](SECURITY_RUNBOOK.md) for the data inventory and flow, access policy, incident and notification procedures, backup and credential lifecycle, host configuration and verification checklist.

The public Next.js website layer is informational only. It does not import the private API proxy, database, Ollama connection, Amazon credentials or owner datasets. The private workspace is served at `/dashboard` and remains behind the existing authentication and backend authorization guards.

Registration is available in Demo, Manual, Sandbox and Production. The first account is an Owner; later registrations are active but pending approval and are limited to a non-owner role after approval. Owner account-management endpoints can approve, deactivate, delete accounts and generate one-time recovery codes. Password reset tokens are hashed, single-use and expire after 15 minutes. Recovery requests return a generic response to reduce account enumeration. SMTP delivery is attempted only when explicitly configured; the application never claims an email was sent when SMTP is unavailable. Password reset invalidates existing sessions.

The local API blocks unauthenticated business access and checks browser origins on mutations. The browser uses a nonce-based production script policy and HttpOnly, SameSite cookies. HTTPS deployments use Secure cookies. Windows DPAPI or a separately managed POSIX key protects API credential envelopes; legacy TOTP columns remain encrypted for schema compatibility but are not used by password-only application login. SQLite supports independently encrypted backups and an explicit inactive-report purge. Host controls remain separately configured and verified.

The AMC Demo SQL console has an ephemeral synthetic fixture database. It authorizes SELECT and a fixed set of scalar and aggregate functions, fences table access, and limits runtime and result size. The application database and file system are outside its SQL connection. AMC metadata and activity stay account-scoped. An instance reference cannot grant capabilities. Demo audience approval and simulation use revision checks and the global emergency stop.

Recommendation Centre writes require a same-origin local request marker and the active Demo or Manual dataset. The account lock, evidence fingerprint and review revision fence approvals and execution. Emergency stop and pause independently block centre approval, execution and compensation. The plan receipt prevents duplicate execution. Plan and compensation audit events append before and after values with results and the local actor. Amazon acknowledgement requires a real provider record.

- Reporting specs allow declared datasets, metrics, dimensions and scoped filters only. Report exports neutralize spreadsheet formulas. Optional external alerts require explicit configuration and disclosure confirmation. They send a generic notice without seller data, and an uncertain attempt is not sent again automatically.

- Business Assistant accepts only a fixed set of typed read tools. Ollama can select tools but cannot receive evidence rows, supply queries, or execute application actions. The assistant rejects cross-site submissions, logs no prompts or metrics, and keeps completed chat history in the current browser. Use Clear history on a shared workstation.

- Operations Intelligence uses the active seller scope and committed evidence only. Pricing approvals require a local browser marker, explicit approval and a matching evidence fingerprint. Competitor tracking reads local observations. No scraping or outbound price writes are registered.

- Listing drafts and original import files are seller-scoped. Writes require the local listing header. Ollama can choose a validated editorial plan without mutation tools. Approval revalidates current facts and schema constraints, then stages a local proposal. Product Type Definition validation resolves local references only.

- Dayparting requires explicit enablement and rejects conflicting rules. An account lock and a durable unique campaign-slot-revision key guard staging. Global stop or pause invalidates pending actions and prevents later staging until resumed. The configured provider only simulates or creates expiring local review records.

- Keyword research reads authorized local files and requires the workspace keyword header for changes. Optional embeddings contact only the configured loopback Ollama service and do not follow redirects or use ambient proxies. Research has no ad execution capability. Harvest approvals expire and supporting import rollbacks remove them from the active handoff queue.

- Campaign planning and export require the local campaign header and reject cross-site writes. Simulation and export revalidate immutable proposals and workspace scope inside the account lock. New campaigns start paused. Template output writes imported IDs as text and neutralizes spreadsheet formulas. Export records never serve as Amazon receipts.

The trust boundary is a controlled workstation with named Owner, Operator and Viewer accounts. Both servers bind to loopback by default. Use native OS access controls for the machine, environment file, database and backup files.

Amazon client secrets and refresh tokens are entered only through the local security-admin console or the local OAuth exchange utility and are encrypted with the Windows DPAPI-backed vault. Client identifiers may be stored in the local `.env` because they are not bearer credentials. Do not place callback codes, client secrets or refresh tokens in chat, source, frontend state, logs or exports. See [AMAZON_PRODUCTION.md](AMAZON_PRODUCTION.md).

- API inputs have bounded ranges and typed schemas. Operational errors return generic messages. Request logs record correlation ID, route template, status and latency.
- The API rate limiter uses one process-wide sliding window. Run a single API worker. Health probes are exempt.
- Database writes use unique daily fact keys and conflict-safe inserts. Demo queries enforce dataset, marketplace, currency and attribution window.
- A pure bid validator applies approval, absolute limits, movement limits and economic ceilings. AutoPilot rechecks current evidence and account state inside the locked transaction before committing a Demo simulation. Manual review records never dispatch a bid.
- AutoPilot mutations require the workspace header and reject cross-site browser requests. Pause and emergency stop persist per workspace, invalidate outstanding plans and block local execution. Reset requires a separate resume action. No Amazon dispatch or AI mutation tool is registered.
- Advertising planning writes require the local planning header. Approval and export re-evaluate live local evidence through the same AutoPilot stop and account gates. XLSX export reads only the supplied template header, limits ZIP expansion, writes campaign and ad group IDs as strings and prevents formula evaluation in keyword cells. Review CSV neutralizes formula prefixes. Withdrawal records local intent and never claims Amazon accepted a compensating operation.
- Manual report writes require the workspace request header and reject cross-site browser requests. Import reads and report files are scoped to Manual mode and the local seller account. Original bytes can contain order identifiers and other sensitive fields, so protect the database and backups using OS access controls and disk encryption.
- Import limits apply to file size, workbook expansion and record count. XLSX formulas are never evaluated, and mapped formula cells must be replaced with values. Original files download as attachments.
- Profit profile edits require a local request header and create an audit event. Exported identifiers are protected against CSV and Excel formula evaluation. Scenarios cannot update profiles or issue advertising changes.
- Before remote writes ship, verify approved provider scopes and add provider-state reconciliation and a dispatch ledger.
- Keep `.env`, database files and report artifacts out of source control. Store real owner data apart from demo fixtures.
