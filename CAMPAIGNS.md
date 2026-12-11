# Campaign Manager and Campaign Launcher

The Campaign Manager uses the workspace's inclusive reporting dates and click attribution window. The hierarchy exposes campaign budgets and states, ad groups, targets and advertised products from local data. Where a campaign has one identified SKU, its linked contribution is shown only when Profit Intelligence can calculate it. That figure includes all sales channels. Ad-group totals stay unavailable when no group-grain facts exist. Target and advertised product totals are separate measures. Prior-period values require coverage for the compared periods.

Use **Search hierarchy**, the ad-channel and state filters, sortable columns and **Columns and saved views**. Views store filters, visible columns and sorting in the current browser. Select eligible Sponsored Products rows to preview pausing, activation, budget updates or adding negative exact terms. Single campaign selections also support renaming, bounded bid reductions and archiving existing negative keywords with current entity IDs. Move bids upward through AutoPilot review, where placement exposure and profitable CPC can be assessed.

## Channel support

| Channel | Demo and imported reads | Local proposal support |
| --- | --- | --- |
| Sponsored Products | Campaign, budget, hierarchy, targeting and product performance where present | Launch wizard, management edits, Demo simulation and Manual bulksheets |
| Sponsored Brands | Campaign and compatible imported data | Requires official creative, brand asset and authorization support |
| Sponsored Display | Campaign and compatible imported data | Requires official creative and targeting eligibility support |

Sandbox and Production stay unavailable until authorized adapters are connected. Read-only capabilities vary with your report coverage. See Amazon's descriptions of its campaign worksheets and brand asset prerequisites. [Amazon Ads bulksheet data](https://advertising.amazon.com/API/docs/en-us/bulksheets/2-0/understand-bulksheets-data)

## Launch workflow

1. Choose an ASIN/SKU pair in the local catalog. Provide an objective, category, daily launch budget, verified per-campaign minimum, maximum bid, target margin and start date in India.
2. Select automatic discovery, broad or phrase research, exact performance, competitor product targeting, category targeting, brand defense or a dedicated product launch strategy. Supply your keyword lists, brand and launch terms, exclusions and verified target IDs where required. Retargeting requires confirmed official audience eligibility.
3. Preview campaign, ad group, advertised product, target and exclusion rows. The engine uses objective weights, reconciles every paisa, detects duplicate names and target/match combinations, and flags conflicting exclusions or possible research overlap. Bid ceilings come from the SKU's Profit Intelligence signal. Absent economics or fresh stock block approval.
4. Save the draft and review the proposal. All created campaigns start paused. Approve before simulation or export. Demo simulation affects only the local campaign hierarchy. The manager labels simulated campaigns and keeps their performance blank until data exists.

The AutoPilot pause or emergency stop blocks proposal generation, approval, simulation and export. Budget edits have a 15% maximum move. Activation and increases require explicit account headroom. Local inputs express spending plans, with Amazon delivery and billing outside SellerPilot control. [Sponsored Products targeting guide](https://advertising.amazon.com/library/guides/targeting-with-sponsored-products)

## Bulk operations and status

In Manual mode, import reports with Amazon campaign IDs, and ad-group and keyword or product-target IDs for entity updates. To obtain current status snapshots, import an Amazon-downloaded bulksheet without pending operation values. Operation-bearing files represent intent. Download the latest account-specific Amazon workbook with the **Sponsored Products Campaigns** sheet and choose it in the saved proposal. The validator checks required headers for every row and rejects missing or duplicate fields. It writes only approved rows, keeps identifiers as text, prevents formulas, and records the generated file hash in the local audit.

The ledger records pending, approved, simulated, exported and withdrawn states. Downloading an approved workbook makes its state **Exported**. Upload it through Amazon's official bulk workflow and inspect Amazon's import results there. SellerPilot has no official acknowledgement adapter yet. After export, **Check imported state evidence** can match eligible updates against later reports with explicitly dated observations and show import-job and row references via the API. Matching state cannot establish that the workbook caused the change. Campaign creation and names still require review in Amazon's upload results. [Amazon Ads bulk management](https://advertising.amazon.com/library/guides/measure-improve-campaigns)

Product and category targeting exports require the matching expression style in an existing row of the supplied account workbook. The exporter copies the header and approved operations only. It discards all example rows. Previously exported campaign names remain reserved in the local ledger to prevent accidental duplicate creation.
