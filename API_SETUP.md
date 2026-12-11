# Amazon API setup

This guide configures the private Bold & Brew Amazon India SP-API connection without placing bearer credentials in the browser, `.env`, logs or chat.

## Non-secret configuration

Edit `D:\BoldAndBrew_SellerPilotAI\.env`:

```env
SELLERPILOT_MODE=production
SELLERPILOT_SP_CLIENT_ID=<LWA client identifier>
SELLERPILOT_ENABLE_PRODUCTION_ADAPTERS=true
```

The SP-API application ID is metadata and is not the LWA client identifier. The India marketplace is `A21TJRUUN4KGV`, the SP-API region is Europe, the endpoint is `https://sellingpartnerapi-eu.amazon.com`, and the LWA token endpoint is `https://api.amazon.com/auth/o2/token`.

## Local secret entry

Open an interactive PowerShell console at the project root and load the D-drive environment:

```powershell
cd D:\BoldAndBrew_SellerPilotAI
. .\scripts\local-environment.ps1
Push-Location .\backend
& ..\.venv\Scripts\python.exe -m sellerpilot.security_admin credential-set sp_client_secret
& ..\.venv\Scripts\python.exe -m sellerpilot.security_admin credential-set sp_refresh_token
Pop-Location
```

At each `New credential:` prompt, paste the value and press Enter. Input is intentionally invisible. The Windows DPAPI-backed vault encrypts both values under the current Production account. Never pass either value as a command-line argument.

## Start and verify

```powershell
.\scripts\stop.ps1
.\scripts\start.ps1
.\scripts\health-check.ps1
```

Open `http://127.0.0.1:3000`, sign in as Owner, open **Settings → API Integration Centre**, configure SP-API for Amazon India, set the seller/account reference, enable read-only verification, save, then choose **Check readiness**. The initial live probe is Sellers API `getMarketplaceParticipations`; it verifies the India participation and does not prove access to every operation.

## Current safety boundary

## Amazon Ads connection

In Production, open **Settings → API Integration Centre → Amazon Ads API**. Enter the approved Ads Client ID, Client Secret, Refresh Token, HTTPS OAuth Redirect URI and optional India advertising Profile ID. The Client Secret and Refresh Token are written immediately to the encrypted local vault and are not retained in connection metadata.

Use region `EU`, endpoint `https://advertising-api-eu.amazon.com`, authorization endpoint `https://eu.account.amazon.com/ap/oa`, token endpoint `https://api.amazon.com/auth/o2/token`, and scope `advertising::campaign_management`. The Redirect URI must exactly match the HTTPS URL registered in the Amazon security profile.

Choose **Save configuration**, then **Check readiness**. A successful check means the authorized Ads profile and currently verified read contract responded; it does not grant write access. Browser OAuth callbacks remain gated until an HTTPS callback route is configured.

Production provider dispatch is read-only. Campaign, listing, price, inventory, finance and report writes are not registered. AutoPilot remains Recommendation only and the emergency stop remains enforced.

