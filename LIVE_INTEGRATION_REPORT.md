# SellerPilot AI live integration report

## Verified on 11 December 2026

- Production mode is active and the local SP-API client identifier, encrypted client secret and encrypted refresh token are present.
- Amazon India (`A21TJRUUN4KGV`) is configured against the Europe endpoint.
- LWA refresh and the Sellers `getMarketplaceParticipations` probe succeed for the configured account.
- The verified result is **marketplace participation only**. It is not evidence that Reports, Orders, Inventory, Catalog, Finance or Ads operations are granted.

## Root cause of the empty Production dashboard

`backend/sellerpilot/amazon_readonly.py` intentionally implements only the marketplace participation probe for SP-API. `AmazonSpReadOnlyProvider.read`, report creation, report status, report-document download and persistence all fail closed with `unverified_contract`. The Production dashboard reads the local serving tables; because no production synchronization job writes those tables, it correctly shows no owner data. Manual imports are separate and are not mixed into Production.

The Amazon Ads adapter currently verifies Profiles and Sponsored Products campaign listing only. Advertising reports and performance persistence are not connected. Ads authorization is independent of SP-API and is not configured in the current vault.

## Implemented safeguards

- No production write operation is dispatched.
- No synthetic data is copied into Production.
- Manual imports remain isolated to Manual mode.
- Unsupported operations are reported as not checked/unavailable instead of fabricated success.
- Credentials remain in the local encrypted vault and are not written to logs, frontend bundles or this report.

## Remaining implementation required before automatic data appears

1. Add AWS SigV4-capable SP-API transport and contract-tested allowlisted operations.
2. Implement the Reports API lifecycle (`createReport`, status polling, `getReportDocument`, decompression, schema validation and idempotent import) for approved report types such as Sales and Traffic, FBA Inventory and settlement/transaction reports.
3. Implement read-only Catalog, Listings, Orders, Inventory, Pricing and Finance adapters with operation-specific role checks.
4. Add persistent production synchronization jobs, retry/backoff, freshness, reconciliation and dashboard-serving writes.
5. Configure and independently verify Amazon Ads authorization, profile selection and Sponsored Products reporting before advertising metrics can populate.
6. Run a controlled read-only production sync and compare totals against Amazon source reports.

The official SP-API documentation confirms that workflows and roles are operation-specific; inventory, orders, reports and catalog access cannot be inferred from marketplace participation alone. Until these adapters are implemented and verified, the safe way to populate the dashboard with real account data is Manual mode and owner-supplied reports.

