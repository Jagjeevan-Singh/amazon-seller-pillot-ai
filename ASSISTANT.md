# AI Business Assistant

Open [AI Business Assistant](http://127.0.0.1:3000/assistant) in Demo or Manual mode. Ask a question or select a suggested question. Demo answers use synthetic records. Manual reads authorized imports and saved workspace decisions. Conversation history is kept by this browser for the current mode. **Clear history** removes it from the browser.

## Questions and evidence

Try sales comparisons, campaigns with inefficient spend, the most profitable SKU, stock at risk, or a contribution improvement strategy. Use a SKU or ASIN for product-level queries. For campaign analysis, enter the exact campaign name or ID under **Optional evidence scope**, or quote the name in the question.

The assistant accepts completed IST days and up to 90 days. Ask for yesterday, last week, month to date, a rolling date count, or specific dates in YYYY-MM-DD format. Forecast inventory, listing versions and import coverage are current snapshots and carry their own dates. Month-to-date comparisons use elapsed days in the prior month where possible. The **Supporting data** section shows the values behind each answer. Charts can switch among available metrics. Workspace links lead to the underlying application data and review workflows.

- Advertising totals use the workspace attribution configuration. Efficiency and growth screens use mature click attribution. Spend with zero recorded attributed orders is a review signal. It does not measure incremental waste.
- Campaign CPA risk requires a unique product link and a matched profitability target. Keyword growth candidates require mature evidence and an eligible product profit ceiling.
- Product contribution uses Profit Intelligence cost and tax inputs. Inventory coverage is a forecast. Listing scores are proprietary assessments.
- Sales explanations compare reported sales, order counts and sales per order when available. Observed changes cannot establish causality.

## Optional Ollama

Set **SELLERPILOT_ENABLE_ASSISTANT_AI=true** and use **SELLERPILOT_OLLAMA_MODEL** to name an already-installed, fully local model that supports tool calls. For a D-drive installation, keep Ollama's model storage on D:. The existing **SELLERPILOT_OLLAMA_URL** setting accepts a loopback address. **SELLERPILOT_ASSISTANT_AI_TIMEOUT** bounds how long the assistant waits for a plan.

The model receives the current question and prior tool categories. It can request only one fixed evidence-selection function with typed tool names. SellerPilot owns date and account scope, reads the records, validates the evidence, and streams structured events and deterministic explanations. Ollama never receives the resulting records. Unsupported replies, busy inference, timeouts and unavailable models use deterministic routing. [Ollama tool calling](https://docs.ollama.com/capabilities/tool-calling).

This assistant provides read-only analysis. It uses fixed SQLAlchemy queries and existing repositories. The browser and model have no SQL-generation, credential, shell, ad execution, listing publication or price-change tools. Recommendations are review priorities linking to existing deterministic approval workflows.
