# SellerPilot AI user guide

SellerPilot manages the Bold & Brew Amazon India workspace locally. Use Demo mode to explore synthetic coffee sales and advertising, Manual mode to import owner reports, and the provider centre only after an authorized Amazon connection has been verified.

## Workspace map

- Business Command Centre shows sales, contribution profit, advertising efficiency, inventory health and freshness.
- Campaign Manager and Campaign Launcher review Sponsored Products hierarchy, launch drafts, targets and local bulk exports.
- AutoPilot, Bid Optimizer, Budget Optimizer, Smart Negation and Dayparting produce evidence-backed recommendations subject to deterministic safety gates.
- Keyword Intelligence and Reverse ASIN use imported or otherwise authorized evidence. Unsupported competitor facts remain unavailable.
- Profit Analytics stores evidence-backed costs and models contribution before and after advertising, scenarios, break-even and target ACoS.
- Inventory Intelligence forecasts coverage and replenishment. Pricing Intelligence proposes floors and scenarios. Competitor Monitor records authorized observations.
- Listing Builder audits verified facts and drafts local content. Ollama is optional and template fallback remains available.
- Business Assistant answers through read-only evidence tools. It cannot change campaigns, prices or credentials.
- Report Builder creates saved reports, exports and local schedules. Notification Centre records local alerts with thresholds and cooldowns.
- Recommendation Centre consolidates opportunities, resolves conflicts, requires approval and records immutable-style audit history.
- AMC is an optional aggregate-data framework. API Integration Centre shows connection, permission, synchronization and capability status.
- Security & Audit Centre contains local operator, session, credential, audit, retention and emergency-stop controls.

## First-use path

Run `scripts/onboarding.ps1 -Demo`, sign in with the named local owner enrolled by the security runbook, and review the freshness and mode indicators. In Manual mode, open Import Centre, upload an Amazon report, map columns, preview validation, commit it and inspect the lineage before using it in analytics. Enter actual product costs before relying on profit or advertising recommendations.

Recommendations are advisory by default. Review the evidence period, uncertainty, current and proposed values, approval requirement and safety rules before approving. Demo operations are simulations. Manual bulk files are exports and are not confirmations from Amazon.

## Local AI and data boundaries

Ollama is optional and loopback-only. It may draft or select read-only evidence, but deterministic services validate outputs and the safety engine controls every proposed mutation. No buyer PII is required. Do not paste live secrets into reports, chat, exports or logs. Production Amazon features remain unavailable until the Integration Centre reports an authorized capability.

## Help and recovery

Use `scripts/health-check.ps1` for readiness, `scripts/backup.ps1` before migrations, `scripts/restore.ps1` for a verified recovery copy and `scripts/update.ps1` for a controlled update. See `DEPLOYMENT.md`, `SECURITY_RUNBOOK.md`, `TESTING.md` and `AUDIT_ACCEPTANCE.md` for operating procedures and evidence boundaries.
