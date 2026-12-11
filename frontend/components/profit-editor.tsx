"use client";

import { useState, type FormEvent } from "react";
import { Button } from "./ui/button";
import { components, postProfit, type ComponentKey, type Cost, type Profile, type ProductProfit, type Tax } from "@/lib/profit";

export function GSTFields({ prefix, value, change }: { prefix: string; value: Tax | undefined; change: (value: Tax) => void }) {
  return <>
    <label className="profit-field"><span>{prefix} included GST rate (%)</span><input type="number" min="0" max="100" step=".0001"
      value={value?.gst_rate_pct ?? ""} onChange={(e) => change({ ...value, gst_rate_pct: e.target.value || null })} /></label>
    <label className="profit-field"><span>{prefix} recoverable share of GST (%)</span><input type="number" min="0" max="100" step=".0001"
      value={value?.recoverable_pct ?? "0"} onChange={(e) => change({ ...value, recoverable_pct: e.target.value || "0" })} /></label>
  </>;
}

export function CostEditor({ product, effectiveDate, saved }: { product: ProductProfit; effectiveDate: string; saved: () => void }) {
  const [profile, setProfile] = useState<Profile>(product.profile);
  const [effective, setEffective] = useState(effectiveDate);
  const [pending, setPending] = useState(false);
  const [result, setResult] = useState("");
  const [error, setError] = useState("");

  function cost(key: ComponentKey, next: Cost | undefined) {
    const costs = { ...profile.costs };
    if (next) costs[key] = next;
    else delete costs[key];
    setProfile({ ...profile, costs });
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setPending(true);
    setError("");
    setResult("");
    try {
      await postProfit("/" + product.sku_id + "/profile", { effective_from: effective, profile });
      setResult("Saved a new cost profile version.");
      saved();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Could not save the cost profile.");
    } finally {
      setPending(false);
    }
  }

  return <details className="panel profit-editor">
    <summary>Configure product costs</summary>
    <form onSubmit={submit} className="profit-form">
      <fieldset disabled={pending}>
        <legend>Reporting and tax basis</legend>
        <p className="muted profit-help">Enter the rates, amounts and recoverable share from your records. Enter a zero for costs that do not apply.</p>
        <div className="profit-fields">
          <label className="profit-field"><span>Effective from</span><input type="date" required value={effective} onChange={(e) => setEffective(e.target.value)} /></label>
          <div className="profit-field"><label htmlFor="profit-revenue-basis">Reported sales basis</label>
            <select id="profit-revenue-basis" value={profile.revenue_basis ?? ""} onChange={(e) => setProfile({ ...profile, revenue_basis: e.target.value as Profile["revenue_basis"] || null })}>
              <option value="">Unconfirmed</option><option value="gross">Before discounts and refunds</option><option value="after_discounts">After discounts</option><option value="net">After discounts and refunds</option>
            </select></div>
          {([
            ["sales_tax_basis", "Reported sales GST basis"],
            ["settlement_adjustment_tax_basis", "Settlement refunds and discounts GST basis"],
            ["attributed_sales_tax_basis", "Ad-attributed sales GST basis"],
          ] as const).map(([key, label]) => <div className="profit-field" key={key}>
            <label htmlFor={key}>{label}</label><select id={key} value={profile[key] ?? ""} onChange={(e) => setProfile({ ...profile, [key]: e.target.value || null })}>
              <option value="">Unconfirmed</option><option value="exclusive">GST excluded</option><option value="inclusive">GST included</option>
            </select></div>)}
          {([
            ["sales_gst_rate_pct", "Product GST rate for inclusive amounts (%)"],
            ["incrementality_pct", "Estimated incremental share of ad orders (%)"],
            ["target_margin_pct", "Desired contribution margin (%)"],
          ] as const).map(([key, label]) => <label key={key} className="profit-field"><span>{label}</span>
            <input type="number" min="0" max="100" step=".0001" value={profile[key] ?? ""} onChange={(e) => setProfile({ ...profile, [key]: e.target.value || null })} /></label>)}
          <GSTFields prefix="Ad cost" value={profile.ad_cost_tax} change={(tax) => setProfile({ ...profile, ad_cost_tax: tax })} />
        </div>
        <label className="profit-check"><input type="checkbox" checked={profile.confirm_no_ads ?? false}
          onChange={(e) => setProfile({ ...profile, confirm_no_ads: e.target.checked })} /> Confirm zero ad spend when this SKU has no advertising rows</label>
        <label className="profit-check"><input type="checkbox" checked={profile.sku_attribution_confirmed ?? false}
          onChange={(e) => setProfile({ ...profile, sku_attribution_confirmed: e.target.checked })} /> Confirm the attributed sales and purchases cover this SKU only</label>
      </fieldset>
      <fieldset disabled={pending} className="profit-cost-list">
        <legend>Cost components</legend>
        <p className="muted profit-help">Entered discounts and refunds use tax-exclusive amounts. Other costs can specify recoverable GST.</p>
        {components.map(([key, label]) => {
          const line = profile.costs[key];
          const mapped = line?.method === "settlement" || line?.method === "imported_unit";
          return <div key={key} className="profit-cost-row">
            <div className="profit-field"><label htmlFor={"cost-" + key}>{label}</label>
              <select id={"cost-" + key} value={line?.method ?? ""} onChange={(e) => {
                const method = e.target.value as Cost["method"] | "";
                cost(key, method ? { method, amount: method === "settlement" || method === "imported_unit" ? undefined : "",
                  component_name: method === "settlement" || method === "imported_unit" ? "" : undefined } : undefined);
              }}>
                <option value="">Unavailable</option><option value="per_unit">Entered amount / unit</option>
                <option value="per_order">Entered amount / order</option><option value="per_day">Entered amount / day</option><option value="percent_sales">Entered % of sales</option>
                <option value="imported_unit">Imported unit cost</option><option value="settlement">Imported settlement total</option>
              </select></div>
            {line && (mapped ? <label className="profit-field"><span>{label} source component name</span><input required maxLength={150} value={line.component_name ?? ""}
              onChange={(e) => cost(key, { ...line, component_name: e.target.value })} /></label> :
              <label className="profit-field"><span>{label} {line.method === "percent_sales" ? "rate (%)" : "amount (INR)"}</span>
                <input required type="number" min="0" max={line.method === "percent_sales" ? "100" : "99999999999999"} step=".0001" value={line.amount ?? ""}
                  onChange={(e) => cost(key, { ...line, amount: e.target.value })} /></label>)}
            {line && key !== "refunds" && key !== "discounts" && line.method !== "percent_sales" && <GSTFields prefix={label} value={line.tax}
              change={(tax) => cost(key, { ...line, tax })} />}
          </div>;
        })}
      </fieldset>
      {error && <p className="risk-text" role="alert">{error}</p>}
      {result && <p role="status">{result}</p>}
      <Button disabled={pending} type="submit">{pending ? "Saving…" : "Save cost profile"}</Button>
    </form>
  </details>;
}
