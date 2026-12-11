# Amazon Marketing Cloud

Open **Amazon Marketing Cloud** in SellerPilot AI at /marketing-cloud. The main workspace has no AMC dependency. Set SELLERPILOT_ENABLE_AMC=false to disable this module and restart the API. No AMC credentials, paid datasets or AWS services are needed for the local workspace.

## Demo workflows

- **Reports** shows conversion funnel, audience overlap, cross-ASIN journey, repeat purchase and time to conversion. All rows are synthetic aggregates. The cross-ASIN report uses labelled Demo product aliases. Overlap uses intersection divided by union. Repeat purchase uses the original cohort as its denominator with a complete synthetic observation window. These examples do not report performance from your seller account.
- **Query console** runs bounded SQLite SELECT and WITH statements on an in-memory database containing only the five listed synthetic aggregate tables. Its local schema and SQL are separate from Amazon AMC SQL. The schema reference lists available tables. Select fewer columns or apply a filter for broader queries. Results are limited to 150 rows and local runtime and payload limits apply.
- **Saved SQL** has starters for each report and local saved templates. Saving an existing name updates that template. Archived templates leave the active list.
- **Execution history** shows completed and blocked Demo query runs with timestamps and results. A run identifier prevents duplicate execution when replayed. Queries and history are scoped to the active dataset.
- **Audience Builder** shows local aggregate segment estimates for a selected lookback. The Demo applies its own illustration floor of 100. A suppressed estimate stays unavailable and cannot be approved. For a qualifying preview, explicitly approve the draft and then simulate activation. The only destination is the local simulation. Both steps honor the global emergency stop and pause.

## Access and future adapters

Connection management records a local label and optional instance reference. The record can be updated or cleared. It does not accept credentials or establish a connection. Manual, Sandbox and Production show the unavailable state until SellerPilot has a supported authorized connector. The Demo is entirely local and has no relationship to Amazon's official AMC Sandbox.

Amazon documents self-service AMC access for Sponsored Ads advertisers in India. Console availability does not verify the Bold & Brew instance, application authorization, dataset grants or individual activation destinations. [Direct access for Sponsored Ads advertisers](https://advertising.amazon.com/en-ca/resources/whats-new/direct-access-to-amc-for-sponsored-ads-advertiser).

Amazon documents both reporting and audience APIs and restricts output to privacy-filtered aggregates. A future adapter must verify the account and instance, intersect officially supported operations with current grants, preserve suppression, and bind activation approval to the verified destination and provider receipt. There is no universal threshold to substitute for the instance's applicable rules. [Amazon Marketing Cloud product and API overview](https://advertising.amazon.com/solutions/products/amazon-marketing-cloud), [Amazon Ads privacy and thresholds example](https://advertising.amazon.com/API/docs/en-us/guides/amazon-marketing-cloud/playbooks/off-amazon-conversions).

The provider protocol defines verification, query submission and status, aggregate retrieval, audience preview, activation, and activation status. Live request paths, SQL schemas and destination capabilities must come from current Amazon documentation and the authorized instance. The protocol currently has no network adapter.
