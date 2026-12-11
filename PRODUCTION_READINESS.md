# Production-readiness report · Amazon API stage 1–3

## Result

SellerPilot is ready for a controlled, read-only Amazon Ads discovery pilot after the owner completes local vault configuration and profile verification. It is not ready for autonomous advertising or general SP-API synchronization.

## Verified in this development pass

| Area | Result |
| --- | --- |
| Ads OAuth URL and callback exchange | Implemented as local-console tooling. Mocked contract coverage verifies form fields, bearer validation, no secret logging and vault storage. A live exchange was not run because credentials are not available to the agent. |
| Token refresh | Existing lifecycle retained and tested. Tokens are account, marketplace, revision and client scoped, cached in process memory, refreshed before expiry and discarded on authorization failure or credential rotation. |
| Ads India routing | EU Ads endpoint and India profile selection are implemented. A mocked `GET /v2/profiles` and `POST /sp/campaigns/list` discovery passed. |
| SP-API authorization | Existing LWA refresh and `GET /sellers/v1/marketplaceParticipations` probe retained. A mocked retry, participation and token-rotation contract passed. |
| Read-only boundary | Ads adapter exposes profiles and Sponsored Products campaign reads only after verified grants. All change methods, reports and unsupported resources fail closed. SP-API unsupported reads fail closed. |
| Safety | Production adapters are opt-in through `SELLERPILOT_ENABLE_PRODUCTION_ADAPTERS`, production writes remain locked, and the existing emergency-stop and approval gates remain in force. |
| Tests | 9 integration-provider tests passed in this pass, including the new Ads India discovery test. Existing audit baseline remains 193 Pytest checks and 22 Chromium scenarios. |

## Required owner verification

1. Store approved client secrets locally using `security_admin`.
2. Complete Ads consent or SP-API private self-authorization locally.
3. Enter the exact profile or seller reference in the Integration Centre.
4. Enable read-only discovery and validate both connections.
5. Confirm returned marketplace, profile, seller identity and operation roles against the approved Amazon console record.
6. Run a bounded read-only synchronization and reconcile totals against recent Amazon reports.
7. Run Shadow Optimization for a complete attribution window with verified costs and inventory.

## Still blocked or unverified

- No live request was made during this development session.
- SP-API catalog, listings, inventory, orders, finances and reports remain unavailable until each operation's current model, role, seller scope and reconciliation path are verified. They are not inferred from marketplace participation.
- Ads targets, ad groups, product ads, negative targeting, reports, budgets, bids and writes remain unavailable until operation-specific contracts and grants are verified.
- AMC, Brand Analytics and Marketing Stream remain capability-gated.
- No account spending limit is ever increased automatically.
