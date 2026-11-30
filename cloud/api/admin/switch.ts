// POST /api/admin/switch (Bearer ADMIN_TOKEN): pause every reply, or refuse an app version.
import { adminSwitch, configFromEnv } from "../../lib/beta.js";
import { storeFromEnv } from "../../lib/store.js";

export async function POST(req: Request): Promise<Response> {
  return adminSwitch(storeFromEnv(), configFromEnv(), req);
}
