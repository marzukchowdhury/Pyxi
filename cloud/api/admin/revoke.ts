// POST /api/admin/revoke (Bearer ADMIN_TOKEN): stop one device or one invite code at once.
// {"user": "<16 hex>"} or {"code": "..."}, plus "restore": true to undo. See cloud/README.md.
//
// POST /api/admin/switch is answered here too (vercel.json sends it this way): Vercel's free
// plan allows twelve functions. It pauses every reply, or refuses an app version
// (lib/beta.ts adminSwitch). Both need the same admin token.
import { adminSwitch, configFromEnv, revoke } from "../../lib/beta.js";
import { storeFromEnv } from "../../lib/store.js";

/** Is this request for /api/admin/switch? By its own path, or by the mark the rewrite adds. */
export function wantsSwitch(req: Request): boolean {
  try {
    const url = new URL(req.url);
    return url.pathname.replace(/\/$/, "").endsWith("/switch") || url.searchParams.has("switch");
  } catch {
    return false;
  }
}

export async function POST(req: Request): Promise<Response> {
  if (wantsSwitch(req)) return adminSwitch(storeFromEnv(), configFromEnv(), req);
  return revoke(storeFromEnv(), configFromEnv(), req);
}
