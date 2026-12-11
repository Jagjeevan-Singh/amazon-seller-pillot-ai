export async function localGet<T>(path: string, signal: AbortSignal): Promise<T> {
  const response = await fetch("/local-api/" + path, { cache: "no-store", signal });
  if (!response.ok) {
    if (response.status === 401) window.dispatchEvent(new Event("sellerpilot-session-expired"));
    if (response.status === 429) throw new Error("The local API limit was reached. Try again in a minute.");
    if (response.status === 422) throw new Error("This reporting range is unavailable. Select 1–90 days ending today or earlier.");
    throw new Error("The local API could not load this view. Check that the API and local database are running.");
  }
  return response.json() as Promise<T>;
}

export async function autopilotWrite<T>(path: string, method = "POST", payload?: unknown): Promise<T> {
  const response = await fetch("/local-api/api/v1/autopilot/" + path, {
    method, headers: { "X-SellerPilot-Autopilot": "1", "Content-Type": "application/json" },
    body: payload === undefined ? undefined : JSON.stringify(payload),
  });
  if (!response.ok) {
    const message = (await response.json().catch(() => null))?.detail;
    throw new Error(typeof message === "string" ? message : message?.[0]?.msg ?? "AutoPilot request failed.");
  }
  return response.json() as Promise<T>;
}
