// Telling the founder when something needs them: money given back, the model key refused, the
// month's spend near a cap. One short line, posted to an address the founder sets
// (ALERT_WEBHOOK_URL): an ntfy topic, or a Discord or Slack webhook. Without it, nothing is sent.
//
// A line never carries a person's email, name or anything they typed: an account is named by
// its Stripe customer id, which means something only inside the founder's own Stripe.

import type { Store } from "./store.js";

const SEND_TIMEOUT_MS = 3000;

/** ALERT_WEBHOOK_URL as an https address, or "" for anything else. */
export function alertUrl(value: string | undefined): string {
  try {
    const url = new URL((value ?? "").trim());
    return url.protocol === "https:" ? url.toString() : "";
  } catch {
    return "";
  }
}

/** Send one line, at most once per `everySeconds` for the same `kind`. Never throws and never
 * holds a request for long: an alert that can't be sent is dropped. Returns true if it went. */
export async function alert(
  store: Store,
  url: string,
  kind: string,
  text: string,
  everySeconds = 6 * 3600,
  fetchImpl: typeof fetch = fetch,
): Promise<boolean> {
  if (!url) return false;
  try {
    if (!(await store.add(`alert:${kind}`, "1", everySeconds))) return false;
    const line = `Pyxi: ${text}`.slice(0, 500);
    const plain = new URL(url).hostname.includes("ntfy");
    const res = await fetchImpl(url, {
      method: "POST",
      headers: plain ? { "Content-Type": "text/plain", Title: "Pyxi" } : { "Content-Type": "application/json" },
      // Discord reads "content", Slack reads "text"; each ignores the other.
      body: plain ? line : JSON.stringify({ content: line, text: line }),
      signal: AbortSignal.timeout(SEND_TIMEOUT_MS),
    });
    return res.ok;
  } catch {
    return false;
  }
}

/** The fractions of a cap at which the founder hears about the month's spend. */
const MARKS = [0.5, 0.8, 1];

/** Which marks of `cap` a rise from `before` to `after` has just crossed (as whole percents). */
export function crossed(before: number, after: number, cap: number): number[] {
  if (!(cap > 0)) return [];
  return MARKS.filter((m) => before < cap * m && after >= cap * m).map((m) => Math.round(m * 100));
}
