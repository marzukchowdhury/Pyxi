// POST /api/v1/chat/completions: OpenAI-style chat, proxied to OpenRouter within the beta's limits.
// POST /api/v1/audio/speech: the cloud voice (lib/speak.ts). It is served from this file, by a
// rewrite in vercel.json, because the plan allows twelve functions and this is the twelfth.
import { chat, configFromEnv } from "../../../lib/beta.js";
import { stripeFromConfig } from "../../../lib/billing.js";
import { speak, wantsSpeak } from "../../../lib/speak.js";
import { storeFromEnv } from "../../../lib/store.js";

export async function POST(req: Request): Promise<Response> {
  const cfg = configFromEnv();
  if (wantsSpeak(req)) return speak(storeFromEnv(), cfg, req, fetch, stripeFromConfig(cfg));
  return chat(storeFromEnv(), cfg, req, fetch, stripeFromConfig(cfg));
}
