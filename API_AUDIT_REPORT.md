# Amazon API audit report

## Scope

The audit covered the existing FastAPI composition root, provider contracts, transport allowlist, token lifecycle, vault, integration API, Demo/Manual adapters, frontend Integration Centre, configuration and tests. No live Amazon request was issued by the audit process.

## Findings and fixes

| Finding | Resolution |
| --- | --- |
| Production mode was documented as completely unconnected although opt-in read-only adapters exist | Updated setup, capability, integration and progress documentation |
| SP-API and Ads credentials must not be handled by browser forms | Kept local interactive security-admin and DPAPI vault as the only secret-entry path |
| Ads and SP-API authorization are independent | Separate client identifiers, vault keys, providers and capability grants are retained |
| Production adapter composition needed an explicit opt-in | `SELLERPILOT_ENABLE_PRODUCTION_ADAPTERS` defaults false and must be enabled locally |
| Broad SP-API data access could be mistaken for approval | Only marketplace participation is registered; operation-specific resources remain gated |
| Health checks could falsely fail on hosts restricting `Get-NetTCPConnection` | Added exact loopback `netstat` fallback |

## Verification

- Provider, foundation and security tests: 24 passed.
- Ads read-only contract tests include India profile matching, campaign listing, pagination and fail-closed writes.
- Python compilation: passed.
- Secret scan: 0 findings across 215 source/template files.
- Local runtime health: API liveness, readiness, frontend and listener checks passed.
- Live Amazon verification: pending owner-entered Production vault credentials and explicit Integration Centre readiness check.

## Remaining production work

The next safe increment is operation-by-operation read-only SP-API enablement after role verification and current model/schema review. Each operation needs a contract test, source lineage mapping, freshness policy and reconciliation job before it is exposed to business modules. No production write or automatic advertising change is enabled.

