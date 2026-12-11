# Listing Builder and Listing Audit

Open [Listing Builder](http://127.0.0.1:3000/listings) in Demo or Manual mode. Search by SKU or ASIN and select a seller SKU. When multiple SKUs share an ASIN, choose the intended SKU. Manual mode can register an existing SKU directly or use the catalog created by the Import Centre.

## Draft and audit

1. Record the brand, product name, exact coffee composition, ingredients and net weight from the label or approved specification. Save an evidence reference and any verified keyword phrases. These facts are operator-confirmed. Demo has synthetic catalog records and starts without verified composition.
2. Import existing copy from an authorized Amazon Listings Items JSON response with its SKU and Amazon India summary, or paste a JSON object with keys such as **title**, **bullets**, **description** and **search_terms**. Bullets are an array of strings. Optional **sku** and **asin** in simple copy imports are checked against your selection. The workspace keeps the source JSON and SHA-256 digest as a downloadable history record.
3. Generate a draft or type into the proposed column. Review the audit for both existing and proposed copy. The audit is SellerPilot's proprietary editorial assessment. It checks limits, verified keyword coverage, readability, duplication, risky claim patterns and product consistency. Manual copy still requires comparison with the product records.
4. Save a draft and explicitly confirm the facts to approve a local proposal. Restoration copies a past version into a new editable draft. The imported baseline and earlier approvals remain in history.

Backend suggestions use only supplied verified terms compatible with the product vocabulary. Copy can leave backend search terms empty when the visible listing already covers the selected terms. In an SP-API proposal, a blank field leaves the existing attribute intact. A+ content, FAQs, creative briefs and keyword placement notes remain editorial drafts.

## Optional Ollama

Use a fully local Ollama installation and model with its data on D:. Model downloads are optional. The template workflow works offline without Ollama.

- Set **SELLERPILOT_ENABLE_LISTING_AI=true** in **.env** and configure **SELLERPILOT_OLLAMA_MODEL** with the installed local model name.
- **SELLERPILOT_OLLAMA_URL** defaults to the loopback Ollama address. The adapter checks for an installed model and disallows redirects, ambient proxies and known remote model tags.
- **SELLERPILOT_LISTING_AI_TIMEOUT** defaults to 35 seconds. Unavailable models, invalid replies and timeouts fall back to templates.
- Ollama chooses an allowed style, fact ordering and keyword emphasis. SellerPilot renders the product facts from saved values. The model receives no tools, original listing document or evidence reference. [Ollama structured chat API](https://docs.ollama.com/api/chat).

## Product Type Definitions and proposals

Local content limits are configured per SKU and cover the intended marketplace and product type. They are editorial defaults. For offline checks against a downloaded Amazon India Product Type Definition, save its product type and locale, then import a JSON bundle containing **productType**, **marketplaceIds** with only **A21TJRUUN4KGV**, **locale**, **requirementsEnforced** set to **ENFORCED**, and the downloaded JSON Schema object under **schema**. Use the definition matching the SKU's variation context and seller, if available. The file loader does not fetch link URLs. [Amazon listing lifecycle and Product Type Definitions](https://developer-docs.amazon.com/sp-api/lang-en_EN/docs/manage-product-listings-guide).

SellerPilot applies Draft 2019-09 structure, the Amazon UTF-8 byte and selector constraints, and blocks changed top-level attributes flagged as non-editable. The audit shows whether offline checks were available and distinguishes them from Amazon acceptance. [Amazon Product Type Definitions meta-schema](https://developer-docs.amazon/sp-api/docs/product-type-definition-meta-schema).

A local proposal can include a Listings Items request preview when an authorized attribute snapshot and matching definition are available and pass the checks. Otherwise an approved local copy proposal is retained without a request payload. The adapter has no network publication capability. Credentials, live submission, Amazon issue reconciliation and A+ API publishing remain outside this release.
