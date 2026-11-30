// GET /api/config -> {"sign_in", "google_client_id", "google_web_client_id", "invite_codes",
// "paused", "blocked_versions"}: what the app should offer, and the founder's two switches.
//
// GET /api/health is answered here too (vercel.json sends it this way): Vercel's free plan
// allows twelve functions, and this server has exactly twelve. -> {"ok": true}, or 503
// {"ok": false, "problems": [...]}, for an uptime checker (lib/health.ts).
import { config } from "../lib/accounts.js";
import { configFromEnv, switches } from "../lib/beta.js";
import { health } from "../lib/health.js";
import { storeFromEnv } from "../lib/store.js";
import { cors, json, preflight } from "../lib/util.js";

/** Is this request for /api/health? By its own path, or by the mark the rewrite adds. */
export function wantsHealth(req: Request | undefined): boolean {
  if (!req) return false;
  try {
    const url = new URL(req.url);
    return url.pathname.replace(/\/$/, "").endsWith("/health") || url.searchParams.has("health");
  } catch {
    return false;
  }
}

export async function GET(req?: Request): Promise<Response> {
  const cfg = configFromEnv();
  if (req && wantsHealth(req)) {
    try {
      return await health(storeFromEnv(), cfg, req);
    } catch {
      // No store configured at all: say so rather than answer with a bare crash.
      return json({ ok: false, problems: ["store"] }, 503);
    }
  }
  let sw = { paused: "", blocked: [] as string[] };
  try {
    sw = await switches(storeFromEnv());
  } catch {
    // The store out of reach must not stop the app learning how to sign in.
  }
  return cors(config(cfg, sw), cfg.siteUrl);
}

export function OPTIONS(): Response {
  return preflight(configFromEnv().siteUrl);
}
