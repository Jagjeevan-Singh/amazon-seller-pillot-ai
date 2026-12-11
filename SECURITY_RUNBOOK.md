# SellerPilot AI security runbook

## Policies and scope

The India English SP-API policy links were reviewed on 6 December 2026. The AUP limits use and onward disclosure to authorized purposes. The DPP specifies account governance, MFA, credential safeguards, encryption, incident notification, origin tagging and deletion. If Amazon Ads or AMC access is granted, review the terms accepted for that application separately. Keep the applicable revision and the app or instance's authorized roles with the access review record. [India SP-API AUP](https://sellercentral.amazon.com/solution-provider/policy?policyType=AUP&locale=en_IN), [India SP-API DPP](https://sellercentral.amazon.com/solution-provider/policy?policyType=DPP&locale=en_IN), [Amazon Ads API policies](https://advertising.amazon.com/resources/ad-policy/api).

SellerPilot is scoped to Bold & Brew in Amazon India with one local account per operating mode. Do not provision shared or default credentials. Buyer personal information is outside this deployment's authorized purpose. The import filter detects common buyer contact and address headers and email addresses. Review files for personal data before upload. Prior imports, mislabelled fields, workbook content outside the scanner's checks, and old backups require separate review. The project has no live Amazon dispatch.

## Data flow

~~~mermaid
flowchart LR
  U["Named operator and password"] --> B["Browser and same-origin Next.js"]
  B -->|"Loopback by default, HTTPS with configured proxy"| A["FastAPI authorization boundary"]
  A -->|"Parameterized, seller and mode scoped"| DB["SQLite or PostgreSQL on D"]
  A -->|"Authenticated encryption envelopes"| K["Windows profile DPAPI or separate private key"]
  F["Authorized, minimized reports"] -->|"Privacy screening and import validation"| A
  A -->|"Opt-in feature, loopback only"| L["Local Ollama"]
  DB -->|"Explicit authenticated encryption"| BK["Protected backup directory and separate passphrase"]
  A -.->|"Future authorized TLS adapters only"| AMZ["Official Amazon APIs"]
~~~

## Data inventory and handling

| Data | Local store | Access and retention |
| --- | --- | --- |
| Authorized reports and import lineage | Report bytes, scoped facts, mapping, digest, row history in database | Owner can retrieve original files. Operators can import and review scope. Retain active material only for documented business or legal need. Inactive sources are eligible for local purge after the configured interval |
| Campaigns, profit, inventory, listings, optimizer and audit records | Scoped database and user-initiated exports | Named users in the active mode. Review quarterly. Protect exports as confidential and remove obsolete copies |
| Operator credentials and sessions | Argon2id password hashes and password history, legacy encrypted factor column, token digests | OS administrator provisions users. Sessions expire after 30 minutes idle and eight hours absolute. Reset and rotation revoke sessions |
| Amazon service credentials | Ciphertext envelopes scoped to the account, integration and credential name | OS administrator can create, rotate or delete local entries. Browser and exports have metadata only |
| Logs, incident records and backups | D-drive runtime logs, owner-controlled incident records and protected snapshots | Preserve authorized incident evidence on hold. Regularly review logs and backup expiry. Exclude secrets, report contents and personal data from tickets and notifications |
| Demo data | Distinct mode account and fixture projections | Synthetic, with separate auth and history |
| Local browser state | Theme and operator workspace preferences or transcripts | Clear work-related storage on sign-out. Use a dedicated browser profile. Shared kiosk deployment is outside the trusted workstation model |

## Access control policy

Approve a named operator in writing with role, mode, purpose and an expiry or review date. For an authorized Amazon connection, document separately which official scopes are needed and who owns each integration. Require privacy and security training before access and annually. Review users, service identities, grants, access logs and output permissions quarterly. Revoke access on role change or termination within 24 hours and immediately on suspected compromise.

- **Owner** may access the security audit and retrieve original report attachments. Owners can perform approved workspace operations.
- **Operator** may operate the assigned workspace without access to the owner-only audit and original report downloads. Existing financial approval and emergency-stop gates still apply.
- **Viewer** may read permitted account views and rotate their credentials. Business mutations and owner-only data are denied by the API.
- **Workstation administrator** administers credentials and users from the interactive local console. Grant filesystem or OS access separately. Direct access to the database or process bypasses application roles.

Start in the project on D:. Load scripts/local-environment.ps1, then from backend run ..\.venv\Scripts\python.exe -m sellerpilot.security_admin enroll YOUR_USERNAME --role owner. Use reset to replace a password, disable to end access, and revoke-sessions to end outstanding logins. Never share the password. Application MFA is disabled by owner configuration; this is a documented security limitation and does not alter Amazon authorization.

Passwords require 12 or more characters, a special character, and by default mixed case and a digit. The default annual maximum is configurable to a shorter period, and the current and recent password hashes prevent reuse. The minimum elective rotation interval is one day. Use the local reset procedure for suspected compromise. Keep all default complexity checks enabled for an authorized India SP-API deployment.

## Incident response and Amazon notification

**Owner is the Incident Management Point of Contact.** Record a backup contact and approved contact method offline. The workstation administrator handles containment and evidence. The owner reviews the impact and owns the notification and recovery decision.

1. Open a case. Record the first detection time in UTC and IST, initial symptoms, suspected datasets, providers, host and accountable owner. Include stolen credentials, unauthorized access or disclosure, malware, anomalous exports and unexpected ad changes as incident triggers.
2. Contain. Use global emergency stop if the application is trustworthy. Otherwise disconnect the workstation from the network, stop the affected services, revoke provider grants from a clean device, and revoke local sessions or disable users. Preserve needed evidence before wiping or restoring.
3. For an incident involving Amazon Information, notify Amazon within **24 hours of detection** at **security@amazon.com** under the current India DPP. Set the deadline from first detection. Send an initial notice even while facts are incomplete. Include detection time, scope and systems, containment, known or unknown impact, a case reference and an authorized return contact. Do not place raw report data, PII, passwords or tokens in email. Record message time, recipient, delivery evidence and case follow-up. Check applicable Ads or AMC terms for any parallel reporting route. Make legally required notifications in your own capacity. [India SP-API DPP, section 1.6](https://sellercentral.amazon.com/solution-provider/policy?policyType=DPP&locale=en_IN).
4. Preserve evidence. Hash authorized copies, record collector, source, UTC time, SHA-256 and each handoff, and store them encrypted with access limited to the response team. Identify root cause, affected versions and records. Review any notification duties with the accountable owner.
5. Recover on a clean host. Rotate and verify secrets, restore to a new path, review users, compare imported totals and confirm no unapproved related actions occurred. Resume automations only after sign-off. Record corrective actions and verify evidence retention.

Review and exercise the plan **every six months** and after a major system, supplier, risk or infrastructure change. Walk through a credential-loss and data-disclosure scenario. Verify real contact addresses without sending a test incident to Amazon. Record date, attendees, findings, owners, action deadlines and the next review. Review the risk assessment at least annually.

## Credential rotation and revocation

Maintain an offline register of provider, mode, owner, purpose, authorized scopes, rotation date and expiry. Rotate programmatic credentials at least every 12 months, sooner when required by the provider, and immediately on suspected compromise. Check LWA renewal obligations in the official provider console. Do not record secrets in this register.

Use the interactive local credential-set or credential-remove command with the documented credential name. Removal affects the local encrypted value only. Revoke the old grant or secret through the official Amazon console, verify revocation there, then enter the replacement through the interactive command. Test with an approved read-only operation once a real adapter exists. Never pass a secret as a CLI argument or paste one into .env, source, tickets or chat.

Platform key handling uses DPAPI under the Windows user running the service. On POSIX, generate 32 random bytes in a separately mounted owner-only key file with mode 0600 and set SELLERPILOT_SECURITY_VAULT_KEY_FILE to its path. Back up keys separately. On Windows profile loss, reset local factors and re-enter newly issued provider credentials.

## Backup, recovery and retention

Run security_admin backup to create an AES-256-GCM SQLite snapshot on D: with an independent passphrase. Store the passphrase apart from the file. Use the restore command to verify and write to a new SQLite file, then test in an isolated environment before switching the database URL. Take a fresh backup before migrations. Protect the restored plaintext with the host controls. A copied database does not transfer Windows DPAPI access.

For PostgreSQL, use a least-privilege local backup role and a pg_dump custom-format archive on a verified encrypted D: volume. Restrict ACLs, encrypt the archive before moving it, and verify pg_restore in a fresh isolated database. Run a restore drill quarterly and after changes to storage or credentials. Check schema revision, workspace isolation and sample report reconciliation. Keep encrypted backup generations only as long as required by the documented recovery objective and legal obligations.

Set SELLERPILOT_SECURITY_REPORT_RETENTION_DAYS for eligible rolled-back or rejected report payloads. Run security_admin retention first to list candidates, check legal holds, then run retention --apply --job ID and confirm the exact ID to purge. It removes inactive originals and row payloads and retains the digest, job metadata and audit event. Active records require a documented rollback or separate data-disposal procedure. This is a scoped logical purge. File copies, WAL, snapshots, exports, old unencrypted backups and SSD media require operator disposal. Use encrypted-volume key destruction or approved media sanitization. Do not use the inactivity threshold as the Amazon deletion deadline. The current India DPP specifies deletion within 30 days for applicable requests and termination triggers, subject to legal requirements. [India SP-API DPP, section 1.7](https://sellercentral.amazon.com/solution-provider/policy?policyType=DPP&locale=en_IN).

## Host security and transport checks

Host configuration is operator-managed. The local development servers launch on loopback. Keep PostgreSQL listen_addresses on localhost and allow only the minimal local role and database in pg_hba.conf. Keep Ollama bound to 127.0.0.1:11434. Do not publish these ports through Podman, port forwarding or a router.

- **Firewall**. In Windows Defender Firewall, keep inbound default block on all active profiles. Remove broad allow rules for SellerPilot, PostgreSQL and Ollama. Check Get-NetFirewallProfile and Get-NetTCPConnection -State Listen. From a separate authorized workstation, verify the ports cannot be reached. Record the profile, ports, source and date.
- **Antivirus**. Enable Microsoft Defender real-time protection, cloud-delivered protection only if approved, signature updates and quarantine alerts. Inspect Get-MpComputerStatus. Avoid excluding the workspace or data volume. Document a locally approved detection drill.
- **IDS/IPS and segmentation**. Use a dedicated workstation or VLAN, restrict management access and deny lateral access from guest and general user networks. Use free Suricata on the gateway or a mirrored interface in detection mode first. Verify approved test signatures, local alert routing and false positives. Enable inline prevention only on the authorized gateway after testing safe rollback, throughput and service impact. Document who reviews alerts.
- **TLS**. For a supported HTTPS deployment, run a free reverse proxy such as Caddy with a trusted certificate and TLS 1.2 or later. Proxy only the Next.js port, keep FastAPI and internal databases loopback, and set SELLERPILOT_SECURITY_WEB_ORIGIN to the exact HTTPS origin in both processes. Verify the certificate, cookie Secure flag, CSP and HSTS. Keep certificate, key and proxy data on D:. Non-loopback PostgreSQL connections require sslmode=verify-full with a trusted CA and matching hostname. Verify official provider TLS and certificates before connecting.
- **Storage**. Enable and verify BitLocker or another supported full-volume encryption on the D: volume and any protected backup media. Use scripts/protect-local-data.ps1 -WhatIf to preview the data-directory ACL change, then run it under the Windows account that runs SellerPilot. Restrict existing runtime logs, keys and archived output locations separately. Review legacy .cache backups, then encrypt or dispose of them with owner approval. The application does not configure host firewall, antivirus, IDS, reverse proxy or volume encryption.

## Security verification checklist

- Run authentication and authorization tests and verify unauthenticated direct API requests return 401. Exercise MFA replay, expiry, lockout, rotation, scope boundaries, CSRF and Owner, Operator and Viewer access.
- Check the source and sanitized configuration with scripts/scan-secrets.py. Scan dependencies with pip-audit and npm audit, document unresolved advisories, and repeat after dependency changes.
- Verify privacy filtering with CSV and hidden workbook sheets. Review the intake SOP for unrecognized personal fields.
- Verify encrypted backup recovery on a disposable path and retention behavior on inactive synthetic reports.
- Record separately the OS ACLs, volume encryption, TLS and certificate verification, firewall and segmentation tests, antivirus, IDS/IPS and policy/access reviews before an owner-data deployment. Preserve evidence and gaps. No certification or API approval is asserted.
