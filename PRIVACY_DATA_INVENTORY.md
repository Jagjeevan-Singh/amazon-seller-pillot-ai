# Privacy data inventory

| Dataset | Source | Purpose | Default location | Current state |
|---|---|---|---|---|
| Operator username, email and role | Local registration | Authentication and access control | Local database | Implemented |
| Session and audit events | Local application | Session security and accountability | Local database | Implemented |
| Amazon credentials | Owner entry / OAuth | Authorized provider requests | Encrypted local vault | Implemented |
| Ads campaign and performance data | Amazon Ads or owner reports | Advertising analytics | Local database | Ads reporting adapter pending |
| Sales, inventory, orders and finance | SP-API or owner reports | Business and profit analytics | Local database | SP-API serving adapters pending |
| Product costs | Owner entry/import | Contribution profit | Local database | Implemented |
| Ollama prompts/results | Local operator interaction | Explanations and drafts | Local machine | Optional, local-only by default |

Buyer PII is not required for the normal workflow. Public pages contain no Amazon business data. No external telemetry is enabled by default.
