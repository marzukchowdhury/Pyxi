// GET /api/config -> {"sign_in", "google_client_id", "google_web_client_id", "invite_codes",
// "paused", "blocked_versions"}: what the app should offer, and the founder's two switches.
import { config } from "../lib/accounts.js";
import { configFromEnv, switches } from "../lib/beta.js";
import { storeFromEnv } from "../lib/store.js";
import { cors, preflight } from "../lib/util.js";

export async function GET(): Promise<Response> {
  const cfg = configFromEnv();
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
