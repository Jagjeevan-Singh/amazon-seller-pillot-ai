"use client";

import { useState, type FormEvent } from "react";
import { Button } from "./ui/button";
import { money } from "@/lib/format";
import { metric, postProfit, type ProductProfit, type ScenarioResult } from "@/lib/profit";

const inputs = [
  ["unit_price", "Selling price / unit (INR)", true], ["orders_without_incremental_ads", "Baseline orders without incremental ads", true],
  ["units_per_order", "Units / order", true], ["ad_clicks", "Expected ad clicks", true], ["conversion_pct", "Conversion rate (%)", true],
  ["incrementality_pct", "Estimated incremental share (%)", true], ["ad_spend", "Advertising spend (INR)", true],
  ["manufacturing_per_unit", "Override manufacturing / unit (INR)", false], ["referral_pct", "Override referral fees (% of sales)", false],
  ["fulfillment_per_order", "Override fulfillment / order (INR)", false], ["closing_per_order", "Override closing fee / order (INR)", false],
] as const;

function estimate(value: number | undefined) {
  return value !== undefined && Number.isFinite(value) ? String(Number(value.toFixed(4))) : "";
}

export function ProfitSimulator({ product, query }: { product: ProductProfit; query: string }) {
  const observation = product.observation;
  const [values, setValues] = useState<Record<string, string>>(() => ({
    unit_price: product.profile.revenue_basis === "gross" && observation.revenue != null && Number(observation.units) > 0 ? estimate(Number(observation.revenue) / Number(observation.units)) : "",
    orders_without_incremental_ads: observation.orders != null && observation.ad_attributed_orders != null && product.profile.incrementality_pct != null
      ? estimate(Math.max(0, Number(observation.orders) - Number(observation.ad_attributed_orders) * Number(product.profile.incrementality_pct) / 100)) : "",
    units_per_order: Number(observation.orders) > 0 && observation.units != null ? estimate(Number(observation.units) / Number(observation.orders)) : "",
    ad_clicks: observation.ad_clicks ?? "",
    conversion_pct: metric(product.metrics, "observed_cvr_pct") ?? "",
    incrementality_pct: product.profile.incrementality_pct ?? "",
    ad_spend: observation.ad_spend ?? "",
  }));
  const [scenario, setScenario] = useState<ScenarioResult>();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");

  async function run(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setPending(true);
    setError("");
    setScenario(undefined);
    try {
      const payload = Object.fromEntries(Object.entries(values).filter(([, value]) => value !== ""));
      setScenario(await postProfit<ScenarioResult>("/" + product.sku_id + "/simulate?" + query, payload));
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Could not run the scenario.");
    } finally { setPending(false); }
  }

  return <section className="panel profit-sim" aria-label="Profitability simulator">
    <div className="panel-heading"><div><h2>Profitability simulator</h2><p>Planning estimates · changes stay in this scenario</p></div></div>
    <form className="profit-form" onSubmit={run}>
      <p className="muted profit-help">Enter price before discounts and refunds, using the profile's GST basis. Conversion forecasts add only the estimated incremental share to baseline orders.</p>
      <fieldset className="profit-fields" disabled={pending || product.profile_changed}>
        {inputs.map(([key, label, required]) => <label className="profit-field" key={key}><span>{label}</span>
          <input required={required} type="number" min={key === "units_per_order" ? ".0001" : "0"} max={key.endsWith("_pct") ? "100" : undefined}
            step=".0001" value={values[key] ?? ""} onChange={(e) => { setScenario(undefined); setValues((state) => ({ ...state, [key]: e.target.value })); }} /></label>)}
      </fieldset>
      {product.profile_changed && <p className="muted">Choose a baseline period covered by one cost profile to run a scenario.</p>}
      <Button type="submit" disabled={pending || product.profile_changed}>{pending ? "Calculating…" : "Run scenario"}</Button>
      {error && <p role="alert" className="risk-text">{error}</p>}
      {scenario && <div className="scenario-result" aria-live="polite">
        <h3>Scenario result</h3>
        <dl className="profit-measures">
          {([["Net sales", "net_sales"], ["Contribution after ads", "contribution_after_ads"], ["Operating profit", "operating_profit"]] as const)
            .map(([label, key]) => <div key={key}><dt>{label}</dt><dd>{money(metric(scenario.metrics, key))}</dd></div>)}
          <div><dt>Estimated incremental orders</dt><dd>{Number(scenario.estimated_incremental_orders).toLocaleString("en-IN", { maximumFractionDigits: 2 })}</dd></div>
        </dl>
        <p className="muted">Historical contribution after ads · {money(metric(product.metrics, "contribution_after_ads"))}</p>
        {!!scenario.metrics.warnings.length && <ul className="profit-warnings">{scenario.metrics.warnings.map((warning) => <li key={warning}>{warning}</li>)}</ul>}
      </div>}
    </form>
  </section>;
}
