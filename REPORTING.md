# Report Builder, scheduled reports and notifications

Open [AI Report Builder](http://127.0.0.1:3000/report-builder) in Demo or Manual mode. Describe the datasets, date range, dimension and chart you want, then review the validated specification before previewing. Optional local Ollama routing uses the same bounded read-tool planner as Business Assistant. The deterministic parser also supports report-specific datasets, groupings, chart styles and comparisons.

## Build and export

Choose up to eight widgets. Change dataset, dimension, metrics, chart, supported filters and widget order. Metrics use the displayed aggregation. Ratios are recomputed from their components. Unavailable values stay unavailable. Week and month buckets include only the selected dates, and comparisons retain their own date labels.

- Business reports provide daily, weekly and monthly account sales. Advertising widgets cover campaign, targeting ad group, targeted keyword, customer search term and placement grains. The branded view matches configurable phrases against customer search terms.
- Profit reports read SKU and ASIN metrics from Profit Intelligence. Inventory is a snapshot through the end of each period. Waste is a mature conversion review screen, and budget utilization uses matching observed spend and budget days.
- Automation activity separates local approval, execution, Dayparting and report states. These records describe local activity.

Preview the report and export PDF, CSV or XLSX. PDFs include readable data tables and charts for configured non-table widgets. Scheduled snapshots retain the exact results used in their later exports. Preview exports evaluate the current specification against the currently available evidence.

## Schedule and review

Open [Reports & Notifications](http://127.0.0.1:3000/reports) to view completed runs and their downloads. Save a template and choose a daily, weekly or monthly time in Asia/Kolkata. Monthly schedules use dates 1–28. The APScheduler poller is enabled by default and may be disabled with **SELLERPILOT_ENABLE_REPORT_JOBS=false**. **Run due reports and check alerts** works as a local manual reconciliation.

The computer and SellerPilot API must be running for generation. After restart the newest due slot can recover for up to two days. Older due slots are recorded as missed when evaluated, and multiple elapsed slots coalesce to the newest. Interrupted running jobs have a lease and one recovery attempt. The durable slot key prevents duplicate reports. [APScheduler scheduling concepts](https://apscheduler.readthedocs.io/en/3.x/userguide.html).

## Alerts and delivery

In-app alerts are enabled by default. Review history, mark alerts as read, choose alert types, and adjust spend, ACoS, sales decline, staleness, campaign CPC and cooldown thresholds. Alerts also cover negative contribution, low stock, failed or missed jobs, recorded failed or expired authorization and complete scheduled reports. Advertising and sales anomalies require comparable observations. Desktop notices are optional and require browser permission. They are generic and appear while the reporting page is open.

Email and Telegram are optional and unconfigured by default. Set the channel's server environment variables, confirm that your applicable disclosures and policies permit the channel, and enable it in Notification Preferences. The external payload is always a generic notice and includes no accounts, metrics, product names, report files or links. An attempted delivery with an uncertain outcome stays in the history and is not resent automatically. Secrets live in server configuration. Never paste them into a report prompt.

## D-drive Ollama

Use the portable Ollama distribution and [official Qwen 2.5 model](https://ollama.com/library/qwen2.5). After verifying and unpacking the portable distribution on D:, run the following from the workspace in PowerShell 7.4 or later. Replace the path with the installed portable executable.

    .\scripts\start-ollama.ps1 -Executable 'D:\path\to\ollama.exe' -PullModel

The launcher confines the child runtime, keys and models to D: and binds Ollama to loopback. Set **SELLERPILOT_ENABLE_ASSISTANT_AI=true** to opt into the shared Ollama planner. **SELLERPILOT_OLLAMA_MODEL** defaults to **qwen2.5:7b**. Report generation and schedules work with deterministic routing when Ollama is unavailable. [Official portable Windows distribution](https://github.com/ollama/ollama/blob/main/docs/windows.mdx).
