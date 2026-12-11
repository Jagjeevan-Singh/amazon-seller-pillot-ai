# Manual report imports

Keyword Intelligence accepts Search Query Performance, Search Catalog Performance, Amazon Ads keyword recommendations and authorized catalog observations through the same preview, mapping, lineage and rollback flow. Map the report period and keep query/ASIN, ASIN-only and recommendation rows separate. See the [keyword research guide](KEYWORDS.md).

Set `SELLERPILOT_MODE=manual` in `.env`, migrate with `powershell -ExecutionPolicy Bypass -File scripts/init-db.ps1 -SkipSeed`, and restart the API. Open **Reports → Import Centre**. Upload owner-supplied exports for Bold & Brew on Amazon India. Imports use INR and Asia/Kolkata. The file may carry currency or marketplace columns, which are checked when mapped.

Choose the report type, drop a file or select it, then preview. Adjust the header row, worksheet and column mapping as needed. Column numbers are positional, so duplicate headings can be mapped explicitly. For a file with no row dates, enter the source period as fallback start and end dates. An inventory snapshot or cost sheet can use just the applicable date. Choose the date convention for ambiguous numeric dates.

Ad rows with reported sales or orders require the source attribution window and basis. Use consistent campaign, profile and ad-group identifiers across files. Map the external ID when the export supplies it. A name-only source can be stored under its mapped identifier, but names cannot reliably resolve IDs used in other reports. Profile keys and channel may be declared for the file when the export omits them. Sponsored Products search terms and the dedicated Sponsored Brands and Display campaign types enforce their selected channel.

| Report type | Normalized grain and inputs |
| --- | --- |
| Sponsored Products search terms | Date or period, campaign, ad group, customer term, and any reported metrics. Optional targeting and match type distinguish underlying rows |
| Campaign / Sponsored Brands / Display performance | Date or period and campaign, with the specified ad channel and reported measures |
| Hourly performance | Campaign, date, hour in IST and reported measures |
| Advertised products | Date or period, campaign, ad group, and SKU, ASIN or ad ID |
| Targeting | Date or period, campaign, ad group, and keyword or target expression |
| Placement | Date or period, campaign and placement |
| Budget | Date or period, campaign and reported budget |
| Ads bulk operations | One worksheet, entity, channel, and available IDs or expressions. Captured as a local record of the bulk file |
| Business / sales and traffic | Date or period with optional SKU/ASIN and available sales, order, unit or traffic measures |
| Inventory | A dated SKU snapshot with at least one quantity and optional location or condition |
| Settlement / transactions | Posted date, amount and settlement ID for a settlement report, or a transaction/order ID for a transaction report. Map order line, amount type and amount description when present |
| Order lines | Order ID and line ID or SKU, plus reported units or amount |
| Eligible Brand Analytics query report | Date or period and query, with optional ASIN and reported volume, rank or performance measures |
| Product costs | Effective date, SKU, unit cost and optional cost component |

Use CSV (UTF-8 or UTF-16 with a BOM), TSV, or an XLSX worksheet. The current limits are 8 MiB, 20,000 records and 160 columns. Formula results must be pasted as values in mapped XLSX cells. Long Excel IDs should be saved as text. Original uploads retain all their columns, including fields outside the supported normalized projection. The importer requires a flat report layout. Hierarchical exports and unrelated Brand Analytics or bulk-sheet tabs may require conversion into a flat worksheet first.

Mark daily budgets only when the source confirms the period. A generic budget can represent a lifetime amount and stays unmapped by default. Business report order-item counts and Brand Analytics query scores remain available in the original file as separate concepts from orders and query rank.

Preview distinguishes absent measures, partially reported measures and actual zero values. The coverage dates are the earliest and latest reported dates. The number of distinct reported periods helps distinguish a single summary from daily observations. Commit is atomic. A changed or renamed file can still overlap committed normalized records. Roll back the earlier job before applying a correction. A rolled-back job retains its source file, row lineage and audit history. Its active projections and duplicate claims are removed.

Manual dashboard charts read daily campaign-level facts. Targeting, search term, placement and product reports are alternate grains and do not feed those campaign totals. Click-attributed conversions appear only for the configured attribution window. Spend and traffic can remain available when conversion attribution does not match. Account-wide business values require full daily coverage or an exact-period account total. SKU/ASIN data is retained for product analytics. Inventory shows observed units where its scope can be identified. Days of cover and reconciled Manual contribution profit require additional calculations and inputs. Bulk import records the file locally and never sends operations to Amazon.

Official report references include the [Sponsored Products search term report](https://advertising.amazon.com/help/G3HEFZYWZF84NPS9), [Amazon Ads attribution guidance](https://advertising.amazon.com/help/GX7KDKHMWQYMJ385) and [Amazon bulksheet structure](https://advertising.amazon.com/API/docs/en-us/bulksheets/2-0/understand-bulksheets-data).
