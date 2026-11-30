// GET /api/health -> {"ok": true}, or 503 {"ok": false, "problems": [...]}: for an uptime checker.
import { configFromEnv } from "../lib/beta.js";
import { health } from "../lib/health.js";
import { storeFromEnv } from "../lib/store.js";
import { json } from "../lib/util.js";

export async function GET(req: Request): Promise<Response> {
  try {
    return await health(storeFromEnv(), configFromEnv(), req);
  } catch {
    // No store configured at all: say so rather than answer with a bare crash.
    return json({ ok: false, problems: ["store"] }, 503);
  }
}
