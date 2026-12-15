// GET /api/health: is the server able to do its job right now? For an uptime checker to ask
// every few minutes (it tells the founder when the answer stops being 200), and each ask also
// looks at how much credit the model key has left, so running low is heard about before it
// runs out. The answer names what is wrong in one word each and never shows a setting's value.

import { alert } from "./alert.js";
import type { Config } from "./beta.js";
import type { Store } from "./store.js";
import { json, overLimit, tooMany } from "./util.js";

const CREDIT_CHECK_S = 900; // ask OpenRouter about the key at most every 15 minutes
const LOW_CREDIT_USD = 5;

/** USD the model key may still spend, or null when OpenRouter doesn't say (no limit set, or it
 * couldn't be asked). */
export async function keyCreditLeft(key: string, fetchImpl: typeof fetch = fetch): Promise<number | null> {
  try {
    const res = await fetchImpl("https://openrouter.ai/api/v1/key", {
      headers: { Authorization: `Bearer ${key}` },
      signal: AbortSignal.timeout(4000),
    });
    if (!res.ok) return res.status === 401 || res.status === 403 ? 0 : null;
    const left = ((await res.json()) as { data?: { limit_remaining?: unknown } }).data?.limit_remaining;
    return typeof left === "number" && Number.isFinite(left) ? left : null;
  } catch {
    return null;
  }
}

export async function health(store: Store, cfg: Config, req: Request, fetchImpl: typeof fetch = fetch): Promise<Response> {
  const problems: string[] = [];
  try {
    const wait = await overLimit(store, "health", req, 120);
    if (wait) return tooMany(wait);
    const stamp = String(Date.now());
    await store.set("health:ping", stamp, 120);
    if ((await store.get("health:ping")) === null) problems.push("store");
  } catch {
    problems.push("store");
  }
  if (!cfg.openrouterKey) problems.push("model_key");
  if (!cfg.googleClientId) problems.push("sign_in");
  if (!problems.includes("store") && cfg.openrouterKey) {
    try {
      if (await store.add("health:credit", "1", CREDIT_CHECK_S)) {
        const left = await keyCreditLeft(cfg.openrouterKey, fetchImpl);
        await store.set("health:credit-left", left === null ? "" : String(left), CREDIT_CHECK_S * 4);
        if (left !== null && left < LOW_CREDIT_USD)
          await alert(
            store,
            cfg.alertUrl,
            left <= 0 ? "credit_out" : "credit_low",
            left <= 0
              ? "the model key has no credit left, or was refused. Nobody can get a reply until it is topped up."
              : `the model key has $${left.toFixed(2)} left before its limit. Top it up or raise the limit.`,
            12 * 3600,
            fetchImpl,
          );
      }
      const known = await store.get("health:credit-left");
      if (known !== null && known !== "" && Number(known) <= 0) problems.push("model_credit");
    } catch {
      // The credit look is extra: failing to make it is not the server being down.
    }
  }
  return json(problems.length ? { ok: false, problems } : { ok: true }, problems.length ? 503 : 200);
}
