# Amazon production connection runbook

SellerPilot keeps Amazon Ads and SP-API authorization separate. Use the local PowerShell console and the Windows DPAPI-backed vault. Do not paste client secrets, refresh tokens or callback codes into chat, source files, `.env`, browser storage or exported reports.

## 1. Local configuration

Set only the non-secret client identifiers in the Production `.env`.

```text
SELLERPILOT_MODE=production
SELLERPILOT_ADS_CLIENT_ID=<approved Ads LWA client id>
SELLERPILOT_SP_CLIENT_ID=<approved SP-API LWA client id>
SELLERPILOT_ENABLE_PRODUCTION_ADAPTERS=true
```

Store each client secret from a local Administrator PowerShell session. The command prompts on the workstation and encrypts the value with Windows DPAPI scoped to the Production account.

```powershell
Push-Location backend
..\.venv\Scripts\python.exe -m sellerpilot.security_admin credential-set ads_client_secret
..\.venv\Scripts\python.exe -m sellerpilot.security_admin credential-set sp_client_secret
Pop-Location
```

## 2. Authorization

For Amazon Ads, register the exact HTTPS return URL in the Login with Amazon security profile, then generate the EU consent URL locally.

```powershell
.\scripts\amazon-authorization.ps1 -Family ads -Action url -ClientId $env:SELLERPILOT_ADS_CLIENT_ID -RedirectUri 'https://approved-return.example/callback'
```

Open the printed URL in a browser, grant only the approved Ads scope, and run the exchange locally. The callback code is read by the local console and is never written to a command argument or chat.

```powershell
.\scripts\amazon-authorization.ps1 -Family ads -Action exchange -ClientId $env:SELLERPILOT_ADS_CLIENT_ID -RedirectUri 'https://approved-return.example/callback'
```

Amazon Ads authorization codes expire after five minutes and are single-use. India uses the EU Ads API endpoint `https://advertising-api-eu.amazon.com` and the EU Login with Amazon authorization host. The adapter verifies the configured profile ID and India country code through `GET /v2/profiles`, then verifies the Sponsored Products campaign list through `POST /sp/campaigns/list`.

For a private SP-API application, self-authorize the application in Solution Provider Portal and keep the resulting refresh token in the local vault. Public SP-API applications use Amazon's seller authorization flow. If a public callback code is supplied through the approved local process, the same local exchange command can be used with `-Family sp`.

## 3. Read-only verification

Configure the Integration Centre connection reference with the exact Ads profile ID or SP-API seller reference, enable the read-only discovery flag, and validate the connection. The first live adapter exposes only the verified Ads profile and Sponsored Products campaign list. SP-API currently exposes the verified India marketplace participation probe. A successful token refresh alone does not prove the seller, profile, role or operation grant.

The connection state must be `authorized` or `permission-limited` with a recent verification timestamp before any synchronization work can be enabled. `synchronized` is reserved for a completed, scoped synchronization job with fresh provider evidence.

## 4. Shadow optimization and writes

Run AutoPilot against the reconciled read-only data in Recommendation only mode. Confirm imported costs, refunds, attribution windows, account spending limits and inventory freshness before reviewing recommendations. Live writes remain locked in this stage. Bids, budgets, negatives, campaign creation, listing mutations, reports, Brand Analytics, AMC and Marketing Stream require their own verified operation contract and grant.

The emergency stop, stale-data fence, approval requirement, cooldown, maximum daily changes and stock protection remain active. Local limits do not guarantee Amazon billing or delivery behavior.

## Official references

- [Amazon Ads authorization grants](https://advertising.amazon.com/API/docs/en-us/guides/account-management/authorization/authorization-grants)
- [Amazon Ads getting started](https://advertising.amazon.com/API/docs/en-us/guides/get-started/create-authorization-grant)
- [Amazon Ads API EU endpoint examples](https://advertising.amazon.com/API/docs/en-us/api-spec-v1-publishers)
- [SP-API onboarding](https://developer-docs.amazon.com/sp-api/docs/onboarding-overview)
- [SP-API endpoints](https://developer-docs.amazon.com/sp-api/docs/sp-api-endpoints)
- [SP-API application credentials](https://developer-docs.amazon.com/sp-api/lang-US/docs/viewing-your-application-information-and-credentials)
- [SP-API product listings](https://developer-docs.amazon.com/sp-api/lang-en_EN/docs/manage-product-listings-guide)
