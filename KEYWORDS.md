# Keyword Intelligence and Reverse ASIN

Open **Intelligence → Keyword Intelligence** or **Reverse ASIN Research** in Demo or Manual mode. Both use a selected inclusive India reporting range up to 90 days. Demo data is labeled synthetic. Manual reads scoped import facts and locally entered context.

## Evidence you can import

| Import Centre report | Scope and use |
| --- | --- |
| Sponsored Products search terms | CPC and clicks from reported rows. Orders and CVR use mature rows with the configured click attribution window |
| Brand Analytics search queries | Explicit query/ASIN associations. Search frequency rank and volume appear as reported. Associated ASIN counts are a lower bound on observed associations |
| Search Query Performance | Explicit query and owned ASIN. Supports reported query volume and ASIN impressions, clicks and purchases |
| Search Catalog Performance | ASIN-level funnel totals. Provides context for the owned product without deriving keyword metrics |
| Amazon Ads keyword recommendations | Explicit suggested terms and optional reported suggested bids |
| Authorized catalog observations | Dated ASIN title, brand and category from a user-supplied authorized source |
| Advertising targeting and advertised product reports | Owned targeting references and SKU-to-ad-group product linkage |

Map Amazon exports to the source grain in the Import Centre. Wide Brand Analytics exports may require one query/ASIN association per input row. Query volumes are separate period observations. The table shows the latest eligible reported value, with dates and import references, and avoids summing it across ASINs or periods. Direct official connectors remain unconnected. [Amazon SP-API analytics report types](https://developer-docs.amazon.com/sp-api/docs/report-type-values-analytics)

## Research and local language analysis

Select an owned SKU and open **Product and listing context**. Provide description, brand aliases and confirmed product attributes. Use the existing local listing version or enter the listing text to compare. The workspace identifies observed queries, groupings, heuristic intent, branded versus non-branded matches, cross-campaign overlap and listing coverage. Generated long-tail ideas use supplied attributes and contain no observed metrics.

Local TF-IDF works without installing any model. To enable optional semantic relevance, configure `SELLERPILOT_EMBEDDING_MODEL` for an already installed local Ollama embedding model and enable it in the research form. SellerPilot checks the configured loopback service for the installed model and falls back to lexical scoring if the service or model is unavailable. The confidence label distinguishes reported measures, heuristic relevance and modeled profitability. [Ollama embeddings API](https://docs.ollama.com/api/embed)

Profitability estimates use the SKU's Profit Intelligence target contribution per attributed order and mature advertising observations from ad groups linked to exactly that SKU. The engine compares the actual CPC with a Bayesian conversion interval. Estimated surplus and its 90% CVR interval are conditional on observed delivery and the cost profile. Negative candidates are advisory review items.

## Collections and harvesting

Select terms in the research table or saved collection. Add favorites, tags, lists or an internal Sponsored Products campaign assignment. An approved harvest requires mature SKU-linked conversions and positive lower-bound modeled surplus. Use **Approve harvest handoff**, optionally assigning an existing eligible campaign. Campaign Launcher can load unassigned approved terms for the selected SKU into its editable draft. AutoPilot displays handoffs and continues to require imported targeting and its independent bid safety checks. Neither handoff creates nor changes a campaign. Revoking a handoff, rolling back supporting imports or allowing it to expire removes it from the active handoff list.

## Reverse ASIN

Enter a competitor ASIN and optionally save operator notes. The authorized catalog section uses only a dated catalog import. Brand Analytics associations require the exact ASIN in the source row. Owned targeting references come from supplied campaign data. Listing keyword gaps require an explicit competitor association, a supplied owned listing and product relevance or owned query evidence. They describe separate evidence sources. Competitor sales, organic rankings, private advertising and unreported search volumes stay unavailable.
