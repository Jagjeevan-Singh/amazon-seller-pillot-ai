# Amazon API capability matrix

Status is based on the installed provider contracts, not on the presence of a UI control. A capability becomes verified only after a live, scoped, read-only request succeeds for the current account and marketplace.

| Capability | Provider | Status | Evidence / limitation |
| --- | --- | --- | --- |
| LWA refresh-token exchange | SP-API | Implemented | Local DPAPI vault and `https://api.amazon.com/auth/o2/token`; requires local credentials |
| India marketplace participation | SP-API | Implemented, pending owner verification | Sellers API probe; checks Europe endpoint and marketplace ID |
| Catalog, listings, pricing, inventory, orders, finance | SP-API | Permission-limited / not installed | Operation-specific roles and schemas still require verification |
| SP-API reports and Brand Analytics | SP-API | Not yet tested | Report-type eligibility and role must be verified before adapter registration |
| Ads profile discovery | Ads API | Implemented, pending separate Ads authorization | EU profile verification is independent of SP-API |
| Sponsored Products campaign listing | Ads API | Implemented, pending separate Ads authorization | Read-only `POST /sp/campaigns/list` |
| Ads writes, reports, bids and budgets | Ads API | Locked | No production write dispatcher is registered |
| AMC | AMC | Unavailable | Requires eligible instance, current schema and privacy grants |
| Marketing Stream | Stream | Unavailable | Requires eligible subscription and authorized delivery destination |
| Manual report imports | Local | Implemented | Original bytes, digest, mappings, lineage and rollback retained |
| Demo provider | Local | Implemented | Synthetic data isolated from owner data |

Unavailable or permission-limited data is never replaced with synthetic production values.

