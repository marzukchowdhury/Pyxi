// The cloud voice: a line of Pyxi's reply in, spoken audio out. The app asks here, and this
// asks OpenRouter's speech endpoint with the founder's key, which never leaves the server.
// Whoever asks is held to the same rules as a model call (signed in, inside their allowance,
// not paused), and what the audio cost is counted against that allowance.

import { type Config, admit, record } from "./beta.js";
import type { Stripe } from "./stripe.js";
import type { Store } from "./store.js";
import { giveBackVoiceLine, takeVoiceLine } from "./tastes.js";
import { json } from "./util.js";
import { alert } from "./alert.js";

/** The voices the speech model has (Google's names). Anything else is refused here, so a
 * request can't be used to probe other models' voices. */
export const VOICES = [
  "Zephyr", "Puck", "Charon", "Kore", "Fenrir", "Leda", "Orus", "Aoede", "Callirrhoe", "Autonoe",
  "Enceladus", "Iapetus", "Umbriel", "Algieba", "Despina", "Erinome", "Algenib", "Rasalgethi",
  "Laomedeia", "Achernar", "Alnilam", "Schedar", "Gacrux", "Pulcherrima", "Achird",
  "Zubenelgenubi", "Vindemiatrix", "Sadachbia", "Sadaltager", "Sulafat",
] as const;

/** One spoken line: Pyxi sends a sentence or two at a time. Far longer is not a line of a reply. */
export const MAX_INPUT = 600;
const MAX_INSTRUCTIONS = 160;

/** Is this request for the voice? By its own path, or by the mark the rewrite adds (the
 * route shares a function with chat: the plan allows twelve). */
export function wantsSpeak(req: Request): boolean {
  try {
    const url = new URL(req.url);
    return url.pathname.replace(/\/$/, "").endsWith("/audio/speech") || url.searchParams.has("speak");
  } catch {
    return false;
  }
}

/** How long a WAV plays, from its own header (0 when it isn't one). */
export function wavSeconds(bytes: Uint8Array): number {
  if (bytes.length < 44 || String.fromCharCode(...bytes.subarray(0, 4)) !== "RIFF") return 0;
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const byteRate = view.getUint32(28, true);
  return byteRate > 0 ? (bytes.length - 44) / byteRate : 0;
}

/** POST /api/v1/audio/speech {"input", "voice", "instructions"?}: that line as a WAV. */
export async function speak(
  store: Store,
  cfg: Config,
  req: Request,
  fetchImpl: typeof fetch = fetch,
  stripe: Stripe | null = null,
): Promise<Response> {
  if (!cfg.voiceModel) return json({ error: { code: "voice_off", message: "The cloud voice isn't switched on." } }, 503);
  const who = await admit(store, cfg, req, stripe, "speak");
  if (who instanceof Response) return who;
  const body = (await req.json().catch(() => null)) as { input?: unknown; voice?: unknown; instructions?: unknown } | null;
  const input = typeof body?.input === "string" ? body.input.trim() : "";
  if (!input) return json({ error: { code: "bad_voice_request", message: "Send the words to say." } }, 400);
  if (input.length > MAX_INPUT) return json({ error: { code: "bad_voice_request", message: "That is too long for one spoken line." } }, 400);
  const voice = String(body?.voice ?? "");
  if (!(VOICES as readonly string[]).includes(voice)) return json({ error: { code: "bad_voice_request", message: "That voice isn't one Pyxi has." } }, 400);
  const instructions = typeof body?.instructions === "string" ? body.instructions.trim().slice(0, MAX_INSTRUCTIONS) : "";
  // Google's voices come with Pro and Max. The trial and Starter hear their first 15 lines,
  // counted here, once per account; after that the answer is 402 "voice_taste_used" and the
  // app says the line with the voice on the PC. Someone on Pro or Max is never counted.
  const line = await takeVoiceLine(store, cfg, who);
  if (line instanceof Response) return line;
  // A counted line that is never spoken is given back.
  const unspoken = async () => {
    if (line === "counted") await giveBackVoiceLine(store, who);
  };

  let upstream: Response;
  try {
    upstream = await fetchImpl("https://openrouter.ai/api/v1/audio/speech", {
      method: "POST",
      headers: {
        Authorization: `Bearer ${cfg.openrouterKey}`,
        "Content-Type": "application/json",
        "HTTP-Referer": "https://pyxi.app",
        "X-Title": "Pyxi",
      },
      body: JSON.stringify({ model: cfg.voiceModel, input, voice, response_format: "wav", ...(instructions ? { instructions } : {}) }),
    });
  } catch (err) {
    await unspoken();
    throw err;
  }
  if ([401, 402, 403].includes(upstream.status))
    await alert(store, cfg.alertUrl, "model_key", `OpenRouter refused the server's key (${upstream.status}). Nobody can get a reply. Check the key's credit and its limit.`, 3600, fetchImpl);
  if (!upstream.ok) {
    await upstream.arrayBuffer().catch(() => undefined);
    await unspoken();
    // The app speaks the line with the voice on the PC instead; nothing was made, nothing is counted.
    return json({ error: { code: "voice_failed", message: "The cloud voice didn't answer." } }, 502);
  }
  const audio = new Uint8Array(await upstream.arrayBuffer());
  const seconds = wavSeconds(audio);
  if (!seconds) {
    await unspoken();
    return json({ error: { code: "voice_failed", message: "The cloud voice didn't answer." } }, 502);
  }
  // The endpoint reports no cost, so it is worked out: by the second of audio made, and a
  // little for the words read (VOICE_USD_PER_SECOND, VOICE_USD_PER_1K_CHARS).
  const cost = seconds * cfg.voiceUsdPerSecond + (input.length / 1000) * cfg.voiceUsdPer1kChars;
  await record(store, cfg, who, cost, fetchImpl);
  return new Response(audio, { status: 200, headers: { "Content-Type": "audio/wav", "Cache-Control": "no-store" } });
}
