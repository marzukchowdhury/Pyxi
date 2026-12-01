// GET /api/me (Bearer token) -> today's figures and the account, for the caller only.
// POST /api/taste (Bearer token): spend one use of a tasted feature (lib/tastes.ts). It is
// served from this file, by a rewrite in vercel.json, because the plan allows twelve functions
// and all twelve are used.
import { configFromEnv, me, tasteRequest, wantsTaste } from "../lib/beta.js";
import { stripeFromConfig } from "../lib/billing.js";
import { storeFromEnv } from "../lib/store.js";
import { cors, json, preflight } from "../lib/util.js";

export async function GET(req: Request): Promise<Response> {
  const cfg = configFromEnv();
  return cors(await me(storeFromEnv(), cfg, req, stripeFromConfig(cfg)), cfg.siteUrl);
}

export async function POST(req: Request): Promise<Response> {
  const cfg = configFromEnv();
  if (!wantsTaste(req)) return json({ error: "not found" }, 404);
  return tasteRequest(storeFromEnv(), cfg, req, stripeFromConfig(cfg));
}

export function OPTIONS(): Response {
  return preflight(configFromEnv().siteUrl);
}
