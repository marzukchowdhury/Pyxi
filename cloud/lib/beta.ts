// The Pyxi beta server: invite codes in, a token out, and an OpenRouter proxy that keeps every
// user inside a daily allowance and the whole beta inside a monthly cap. The founder's
// OpenRouter key lives only here (an environment variable), never on anyone's PC.

import { type AccountRecord, accountGate, accountOf, accountUsage, accountView, spendKey, standing } from "./accounts.js";
import { alert, alertUrl, crossed } from "./alert.js";
import { reconcile } from "./billing.js";
import type { Stripe } from "./stripe.js";
import type { Store } from "./store.js";
import { mark, taste } from "./tastes.js";
import { bearer, clientIp, json, noTraining, randomToken, sameSecret, sha256 } from "./util.js";

export { clientIp, json };

export type PaidPlan = "starter" | "pro" | "max";
export const PAID_PLANS: readonly PaidPlan[] = ["starter", "pro", "max"];

export interface Config {
  /** The Google client the desktop app signs in with; empty means sign-in is off. */
  googleClientId: string;
  /** The Google "Web application" client the website's account page signs in with; empty means
   * that page has no sign-in (it then says to choose a plan inside Pyxi). */
  googleWebClientId: string;
  /** Stripe's secret key and the webhook signing secret; either empty means plans aren't open. */
  stripeKey: string;
  /** Stripe works out sales tax at checkout (STRIPE_AUTOMATIC_TAX=1, once Stripe Tax is on). */
  automaticTax: boolean;
  stripeWebhookSecret: string;
  /** Stripe price ids, by "starter", "starter_yearly", "pro", ... (only the ones that are set). */
  prices: Record<string, string>;
  /** Where Stripe sends people back to. Checkout never takes an address from a request. */
  siteUrl: string;
  /** Days a failed payment keeps working before chat stops. */
  graceDays: number;
  /** Model cost allowed, in USD: the whole trial, then each calendar month by plan. */
  limits: Record<"trial" | PaidPlan, number>;
  /** Sign-in and billing tries allowed per IP address per hour. */
  authPerIpPerHour: number;
  billingPerIpPerHour: number;
  openrouterKey: string;
  inviteCodes: Set<string>;
  usesPerCode: number;
  dailyLimitUsd: number;
  /** The most that free use (trials, invite codes) may cost in a month, all users together. */
  monthlyCapUsd: number;
  /** The most that everything may cost in a month, paid plans included: a last stop against a
   * runaway bill, set far above what real use comes to. */
  hardCapUsd: number;
  /** The most model calls one device or account may make in a minute. Real use is a few a
   * minute, a busy teammate a few dozen; this stops a loop, not a person. */
  chatPerMinute: number;
  models: Set<string>;
  maxTokens: number;
  /** Models allowed only to transcribe speech (Bengali listening), never to chat. */
  earsModels: Set<string>;
  maxAudioChars: number;
  /** Join attempts allowed per IP address per hour (invite codes can't be guessed at speed). */
  joinPerIpPerHour: number;
  /** Invite codes switched off: their tokens stop working at once (REVOKED_CODES). */
  revokedCodes: Set<string>;
  /** Unlocks POST /api/admin/revoke; empty means that route doesn't exist. */
  adminToken: string;
  /** Where the founder is told that something needs them (lib/alert.ts); "" sends nothing. */
  alertUrl: string;
  /** How many accounts may start a free trial from one computer. */
  trialsPerDevice: number;
  /** Days a device stays signed in without being used. */
  idleDays: number;
  /** The speech model behind the cloud voice (lib/speak.ts); "" means there is no cloud voice. */
  voiceModel: string;
  /** What a spoken line is counted as: by the second of audio and by the thousand characters
   * read. The speech endpoint reports no cost, so these are set from the model's price. */
  voiceUsdPerSecond: number;
  voiceUsdPer1kChars: number;
  /** The most lines one device or account may have spoken in a minute. */
  speakPerMinute: number;
}

const DEFAULT_MODELS = [
  "anthropic/claude-haiku-5.5",
  "anthropic/claude-sonnet-5.5",
  "anthropic/claude-sonnet-5.6", // builds the 3D models, from 0.1.32
];
// Hears Bengali far better than any Whisper model on the PC, for about $0.002 a minute.
// 3.8 Flash from 0.1.27: 3.1 Flash Lite wrote a name from the screen for words it could not
// make out ("open a blank spreadsheet" heard as "open Google Chrome"). 3.1 stays allowed
// for the installed apps that still ask for it.
const DEFAULT_EARS_MODELS = ["google/gemini-3.8-flash", "google/gemini-3.1-flash-lite"];
// The voice people can choose instead of the one on their PC: Google's fast speech model.
const DEFAULT_VOICE_MODEL = "google/gemini-3.8-flash-lite-tts";
const EARS_MAX_TOKENS = 600; // a transcript of a spoken question, never an essay

export function configFromEnv(env: Record<string, string | undefined> = process.env): Config {
  const list = (v: string | undefined) => (v ?? "").split(",").map((s) => s.trim()).filter(Boolean);
  const amount = (v: string | undefined, fallback: number) => {
    const n = Number(v === undefined || v.trim() === "" ? fallback : v);
    return Number.isFinite(n) && n >= 0 ? n : fallback;
  };
  const prices: Record<string, string> = {};
  for (const plan of PAID_PLANS) {
    const monthly = (env[`STRIPE_PRICE_${plan.toUpperCase()}`] ?? "").trim();
    const yearly = (env[`STRIPE_PRICE_${plan.toUpperCase()}_YEARLY`] ?? "").trim();
    if (monthly) prices[plan] = monthly;
    if (yearly) prices[`${plan}_yearly`] = yearly;
  }
  return {
    googleClientId: (env.GOOGLE_SIGNIN_CLIENT_ID ?? "").trim(),
    googleWebClientId: (env.GOOGLE_WEB_CLIENT_ID ?? "").trim(),
    stripeKey: (env.STRIPE_SECRET_KEY ?? "").trim(),
    automaticTax: (env.STRIPE_AUTOMATIC_TAX ?? "").trim() === "1",
    stripeWebhookSecret: (env.STRIPE_WEBHOOK_SECRET ?? "").trim(),
    prices,
    siteUrl: siteUrl(env.SITE_URL),
    graceDays: amount(env.GRACE_DAYS, 3),
    limits: {
      trial: amount(env.TRIAL_LIMIT_USD, 1.5),
      starter: amount(env.STARTER_LIMIT_USD, 4),
      pro: amount(env.PRO_LIMIT_USD, 9),
      max: amount(env.MAX_LIMIT_USD, 20),
    },
    authPerIpPerHour: amount(env.AUTH_PER_IP_PER_HOUR, 20),
    billingPerIpPerHour: amount(env.BILLING_PER_IP_PER_HOUR, 30),
    openrouterKey: env.OPENROUTER_API_KEY ?? "",
    inviteCodes: new Set(list(env.INVITE_CODES).map((c) => c.toUpperCase())),
    usesPerCode: Number(env.USES_PER_CODE ?? 3),
    dailyLimitUsd: Number(env.DAILY_LIMIT_USD ?? 0.25),
    monthlyCapUsd: Number(env.MONTHLY_CAP_USD ?? 20),
    hardCapUsd: Number(env.HARD_CAP_USD ?? 1000),
    chatPerMinute: Number(env.CHAT_PER_MINUTE ?? 90),
    models: new Set(list(env.ALLOWED_MODELS).length ? list(env.ALLOWED_MODELS) : DEFAULT_MODELS),
    maxTokens: Number(env.MAX_TOKENS ?? 16000), // detailed 3D models ask for 12000
    earsModels: new Set(env.EARS_MODELS !== undefined ? list(env.EARS_MODELS) : DEFAULT_EARS_MODELS),
    // base64 of about 80 seconds of 16 kHz mono WAV; also keeps requests under Vercel's 4.5 MB
    maxAudioChars: Number(env.MAX_AUDIO_CHARS ?? 3_500_000),
    joinPerIpPerHour: Number(env.JOIN_PER_IP_PER_HOUR ?? 10),
    revokedCodes: new Set(list(env.REVOKED_CODES).map((c) => c.toUpperCase())),
    adminToken: env.ADMIN_TOKEN ?? "",
    alertUrl: alertUrl(env.ALERT_WEBHOOK_URL),
    trialsPerDevice: amount(env.TRIALS_PER_DEVICE, 2),
    idleDays: amount(env.IDLE_DAYS, 90),
    voiceModel: (env.VOICE_MODEL ?? DEFAULT_VOICE_MODEL).trim(),
    // Gemini speech is about 32 audio tokens a second at $6 a million: $0.0002 a second,
    // with a little over for safety. The words read cost about $0.0001 a thousand characters.
    voiceUsdPerSecond: amount(env.VOICE_USD_PER_SECOND, 0.00025),
    voiceUsdPer1kChars: amount(env.VOICE_USD_PER_1K_CHARS, 0.00015),
    speakPerMinute: amount(env.SPEAK_PER_MINUTE, 120),
  };
}

const DEFAULT_SITE_URL = "https://www.heypyxi.com";

/** SITE_URL as a bare https origin; anything else falls back to the real site. */
function siteUrl(value: string | undefined): string {
  try {
    const url = new URL((value ?? "").trim() || DEFAULT_SITE_URL);
    return url.protocol === "https:" && !url.username && !url.password ? url.origin : DEFAULT_SITE_URL;
  } catch {
    return DEFAULT_SITE_URL;
  }
}

const day = (d = new Date()) => d.toISOString().slice(0, 10);
const month = (d = new Date()) => d.toISOString().slice(0, 7);
const DAY_TTL = 3 * 86400;
const MONTH_TTL = 40 * 86400;
const DAY_MS = 86_400_000;

/** The founder's two switches, kept in the store so they work at once, with no deploy:
 * `paused` is the sentence everyone is told while no model is reached ("" when running);
 * `blocked` is the app versions that are refused and told to update (a release gone wrong). */
export interface Switches {
  paused: string;
  blocked: string[];
}
// A release, or an early build of one ("0.1.25-beta.1"). The two are different versions:
// blocking one never blocks the other, because a version is only ever compared whole.
const VERSION = /^\d{1,4}\.\d{1,4}\.\d{1,4}(-beta\.\d{1,4})?$/;
export const PAUSED_WORDS = "Pyxi is paused for a short while. We're working on it. Please try again later.";
export const UPDATE_WORDS = "This version of Pyxi has a problem. Update Pyxi to carry on.";

export async function switches(store: Store): Promise<Switches> {
  try {
    const raw = JSON.parse((await store.get("switch")) ?? "{}") as { paused?: unknown; blocked?: unknown };
    return {
      paused: typeof raw.paused === "string" ? raw.paused : "",
      blocked: Array.isArray(raw.blocked) ? raw.blocked.filter((v): v is string => typeof v === "string" && VERSION.test(v)) : [],
    };
  } catch {
    return { paused: "", blocked: [] };
  }
}

/** POST /api/admin/switch (Bearer ADMIN_TOKEN), for the founder (cloud/admin.ts calls it):
 * {} shows the switches;
 * {"pause": true} stops every reply with the standing sentence, {"pause": "..."} with yours,
 * {"pause": false} starts them again;
 * {"block_version": "0.1.23"} refuses that app version and tells it to update,
 * {"unblock_version": "0.1.23"} lets it back. Without ADMIN_TOKEN set, the route doesn't exist. */
export async function adminSwitch(store: Store, cfg: Config, req: Request): Promise<Response> {
  if (!cfg.adminToken) return json({ error: "not found" }, 404);
  if (!(await sameSecret(bearer(req), cfg.adminToken))) return json({ error: "not allowed" }, 403);
  const body = ((await req.json().catch(() => ({}))) ?? {}) as { pause?: unknown; block_version?: unknown; unblock_version?: unknown };
  const now = await switches(store);
  if (body.pause !== undefined) {
    if (body.pause === false) now.paused = "";
    else if (body.pause === true) now.paused = PAUSED_WORDS;
    else if (typeof body.pause === "string" && body.pause.trim() && body.pause.length <= 300) now.paused = body.pause.trim();
    else return json({ error: '"pause" is true, false, or a sentence of up to 300 characters.' }, 400);
  }
  for (const [key, on] of [["block_version", true], ["unblock_version", false]] as const) {
    if (body[key] === undefined) continue;
    const v = String(body[key]).trim().replace(/^v/i, "");
    if (!VERSION.test(v)) return json({ error: `"${key}" is a version like 0.1.23, or an early build like 0.1.23-beta.1.` }, 400);
    now.blocked = now.blocked.filter((b) => b !== v);
    if (on) now.blocked.push(v);
    if (now.blocked.length > 50) return json({ error: "Too many blocked versions." }, 400);
  }
  await store.set("switch", JSON.stringify(now));
  return json({ ok: true, paused: now.paused || false, blocked_versions: now.blocked });
}

async function codeRevoked(store: Store, cfg: Config, code: string): Promise<boolean> {
  return cfg.revokedCodes.has(code) || (await store.get(`revoked-code:${code}`)) !== null;
}

/** POST /api/join: a few attempts per IP address an hour, then the invite code. Only a hash of
 * the address is kept, and only for that hour. */
export async function joinRequest(store: Store, cfg: Config, req: Request): Promise<Response> {
  const ip = (await sha256(clientIp(req))).slice(0, 24);
  const hour = Math.floor(Date.now() / 3_600_000);
  const tries = await store.incr(`rl:join:${ip}:${hour}`, 1, 3600);
  if (tries > cfg.joinPerIpPerHour) {
    const wait = 3600 - Math.floor((Date.now() % 3_600_000) / 1000);
    const res = json({ error: "Too many tries. Wait a while, then try your invite code again." }, 429);
    res.headers.set("Retry-After", String(wait));
    return res;
  }
  const body = (await req.json().catch(() => ({}))) as { code?: unknown } | null;
  return join(store, cfg, body?.code);
}

/** Swap an invite code for a token (each code works on a few devices). */
export async function join(store: Store, cfg: Config, code: unknown): Promise<Response> {
  const c = String(code ?? "").trim().toUpperCase();
  if (!c || !cfg.inviteCodes.has(c) || (await codeRevoked(store, cfg, c)))
    return json({ error: "That invite code isn't valid." }, 403);
  // After "revoke all", each code's device count starts again, so testers can join once more.
  const gen = Number((await store.get("revoked-before")) ?? 0);
  const uses = await store.incr(gen ? `code:${c}:${gen}` : `code:${c}`, 1);
  if (uses > cfg.usesPerCode) return json({ error: "That invite code has been used on too many devices." }, 403);
  const token = randomToken();
  await store.set(`tok:${await sha256(token)}`, JSON.stringify({ code: c, created: Date.now() }));
  return json({ token, daily_limit_usd: cfg.dailyLimitUsd });
}

export interface Who {
  id: string;
  /** The invite code the device joined with; "" for a device signed in to an account. */
  code: string;
  /** The account this device is signed in to (Google sign-in), if any. */
  account?: AccountRecord;
  /** A sign-in from the website's account page: it can see the plan and open Stripe's pages,
   * and nothing else. It never reaches a model. */
  web?: boolean;
}

/** A device's short id: what /api/me shows, OpenRouter sees as X-User, and revoking takes. */
export const userId = (who: Who) => who.id.slice(0, 16);

/** Who is calling, from "Authorization: Bearer pyxi_...". Revoked tokens, codes and accounts are
 * nobody. The token is only ever looked up by its hash, so there is no secret comparison whose
 * timing could leak; the account comes from the token's own record, never from the request. */
export async function identify(store: Store, req: Request, cfg?: Config): Promise<Who | null> {
  const token = bearer(req);
  if (!token.startsWith("pyxi_")) return null;
  const id = await sha256(token);
  const raw = await store.get(`tok:${id}`);
  if (!raw) return null;
  const rec = JSON.parse(raw) as { code?: string; acct?: string; created?: number; web?: boolean; expires?: number; seen?: number };
  if (rec.expires && Date.now() >= rec.expires) {
    await store.del(`tok:${id}`); // a website sign-in lasts an hour
    return null;
  }
  // A device nobody has used for months is signed out: a token left on a sold or lost PC
  // doesn't work for ever. Each day it is used moves the date on (one write a day, no more).
  if (!rec.web && cfg) {
    const now = Date.now();
    const idle = cfg.idleDays * DAY_MS;
    if (rec.seen && now - rec.seen > idle) {
      await store.del(`tok:${id}`);
      return null;
    }
    if (!rec.seen || now - rec.seen > DAY_MS)
      await store.set(`tok:${id}`, JSON.stringify({ ...rec, seen: now }), Math.ceil(idle / 1000) + 86400);
  }
  const who: Who = { id, code: rec.code ?? "" };
  if (rec.web) who.web = true;
  if ((await store.get(`revoked:${userId(who)}`)) !== null) return null;
  const before = Number((await store.get("revoked-before")) ?? 0);
  if (before && Number(rec.created ?? 0) <= before) return null; // "revoke all" happened since
  if (rec.acct) {
    const account = await accountOf(store, rec.acct);
    if (!account || account.revoked || account.erased) return null;
    who.account = account;
    return who;
  }
  if (!who.code) return null;
  // Invite-code devices work as they always have, until INVITE_CODES is emptied: then the
  // invite-code beta is over and they are asked to sign in.
  if (cfg && cfg.inviteCodes.size === 0) return null;
  if (cfg && (await codeRevoked(store, cfg, who.code))) return null;
  return who;
}

/** Today's spend, for the caller only: the key is their own token's hash, so no request can
 * name someone else. For an account device, what is left is what is left of the account's
 * allowance (there is no daily limit), and the "limit" is the most today could still reach. */
export async function usage(store: Store, cfg: Config, who: Who) {
  const today = Number((await store.get(`spend:${who.id}:${day()}`)) ?? 0);
  if (who.account) {
    const left = await accountUsage(store, cfg, who.account);
    return { user: userId(who), spent_today_usd: today, daily_limit_usd: today + left, left_today_usd: left };
  }
  return {
    user: userId(who),
    spent_today_usd: today,
    daily_limit_usd: cfg.dailyLimitUsd,
    left_today_usd: Math.max(0, cfg.dailyLimitUsd - today),
  };
}

/** GET /api/me: today's figures as before, plus the account (null for an invite-code device). */
export async function me(store: Store, cfg: Config, req: Request, stripe: Stripe | null = null): Promise<Response> {
  const who = await identify(store, req, cfg);
  if (!who) return json({ error: "not signed in" }, 401);
  // The app asks this when they come back from paying: if Stripe's event is late, ask Stripe.
  if (who.account) who.account = await reconcile(store, cfg, who.account, stripe);
  const account = who.account ? await accountView(store, cfg, who.account) : null;
  return json({ ...(await usage(store, cfg, who)), account });
}

/** Is this request for /api/taste? By its own path, or by the mark the rewrite adds (the route
 * shares a function with /api/me: the plan allows twelve). */
export function wantsTaste(req: Request): boolean {
  try {
    const url = new URL(req.url);
    return url.pathname.replace(/\/$/, "").endsWith("/taste") || url.searchParams.has("taste");
  } catch {
    return false;
  }
}

/** POST /api/taste: spend one use of a tasted feature, for the caller's own account
 * (lib/tastes.ts has the contract). Someone who has just paid is asked about at Stripe first,
 * as /api/me does, so a late event never costs them a taste they no longer need. */
export async function tasteRequest(store: Store, cfg: Config, req: Request, stripe: Stripe | null = null): Promise<Response> {
  const who = await identify(store, req, cfg);
  if (who?.account) who.account = await reconcile(store, cfg, who.account, stripe);
  return taste(store, cfg, req, who);
}

/** POST /api/admin/revoke (Bearer ADMIN_TOKEN), for the founder (cloud/admin.ts calls it):
 * {"user": "<16 hex from /api/me or OpenRouter's X-User>"} stops one device;
 * {"code": "FIREFLY-ANNA"} stops the code and every device that joined with it;
 * {"all": true} stops every device that has joined so far (they can join again with their code).
 * Add "restore": true to undo. Without ADMIN_TOKEN set, the route doesn't exist. */
export async function revoke(store: Store, cfg: Config, req: Request): Promise<Response> {
  if (!cfg.adminToken) return json({ error: "not found" }, 404);
  if (!(await sameSecret(bearer(req), cfg.adminToken))) return json({ error: "not allowed" }, 403);
  const body = ((await req.json().catch(() => ({}))) ?? {}) as { user?: unknown; code?: unknown; all?: unknown; restore?: unknown };
  if (body.all === true) {
    if (body.restore === true) await store.del("revoked-before");
    else await store.set("revoked-before", String(Date.now()));
    return json({ ok: true, all: true, revoked: body.restore !== true });
  }
  const user = String(body.user ?? "").trim().toLowerCase();
  const code = String(body.code ?? "").trim().toUpperCase();
  const key = /^[0-9a-f]{16}$/.test(user) ? `revoked:${user}` : code ? `revoked-code:${code}` : "";
  if (!key) return json({ error: 'Send {"user": "<16 hex>"}, {"code": "..."} or {"all": true}.' }, 400);
  const restore = body.restore === true;
  if (restore) await store.del(key);
  else await store.set(key, String(Date.now()));
  return json({ ok: true, ...(key.startsWith("revoked:") ? { user } : { code }), revoked: !restore });
}

// Roughly what a model costs, in USD per million tokens read (written is about five times
// that). Used ONLY to count a reply that was cut off before its real cost arrived: the true
// figure comes from OpenRouter with every reply that finishes.
const ROUGH_PER_M: [RegExp, number][] = [
  [/haiku/i, 0.1],
  [/sonnet/i, 2],
  [/opus/i, 4],
  [/gemini|flash/i, 0.3],
];
const ROUGH_MAX_INPUT_TOKENS = 40_000; // a screenshot is many bytes and few tokens

/** A fair guess at what a cut-off reply cost: what was sent, and what had been written. */
export function roughCost(model: string, askedChars: number, writtenBytes: number): number {
  const rate = (ROUGH_PER_M.find(([re]) => re.test(model))?.[1] ?? 1) / 1_000_000;
  const read = Math.min(askedChars / 4, ROUGH_MAX_INPUT_TOKENS);
  return read * rate + (writtenBytes / 4) * rate * 5;
}

/** Is this caller on a paid plan that is in force (or in its grace period)? */
function paysNow(who: Who, cfg: Config): boolean {
  return Boolean(who.account) && ["active", "past_due"].includes(standing(who.account as AccountRecord, cfg).status);
}

export async function record(store: Store, cfg: Config, who: Who, cost: number, fetchImpl: typeof fetch = fetch): Promise<void> {
  if (!(cost > 0)) return;
  await store.incr(`spend:${who.id}:${day()}`, cost, DAY_TTL);
  if (who.account) {
    const { key, ttl } = spendKey(who.account);
    await store.incr(key, cost, ttl);
  }
  const all = await store.incr(`spend:all:${month()}`, cost, MONTH_TTL);
  // Free use (trials, invite codes) is counted apart, for the cap on free use: counted with
  // everyone's, it would be reached by paying customers' use and refuse every new trial.
  const pays = paysNow(who, cfg);
  const free = pays ? Number((await store.get(`spend:free:${month()}`)) ?? 0) : await store.incr(`spend:free:${month()}`, cost, MONTH_TTL);
  const before = pays ? free : free - cost;
  if (!cfg.alertUrl) return;
  for (const [name, cap, was, now] of [["the cap on free use", cfg.monthlyCapUsd, before, free], ["the cap on everything", cfg.hardCapUsd, all - cost, all]] as const)
    for (const pct of crossed(was, now, cap))
      await alert(
        store,
        cfg.alertUrl,
        `spend:${month()}:${name}:${pct}`,
        pct >= 100
          ? `this month's model cost has reached ${name} ($${cap}). ${name === "the cap on free use" ? "Trials are refused until next month, or until MONTHLY_CAP_USD is raised." : "EVERYONE is refused, paying customers too, until HARD_CAP_USD is raised."}`
          : `this month's model cost is at ${pct}% of ${name} ($${now.toFixed(2)} of $${cap}).`,
        MONTH_TTL,
        fetchImpl,
      );
}

/** Why a request to a listening-only model isn't a plain transcription request ("" if it is):
 * one user message of text and audio, at most ~80 seconds of audio, no tools or images. */
export function earsProblem(body: Record<string, unknown>, cfg: Config): string {
  const messages = body.messages;
  if (!Array.isArray(messages) || messages.length !== 1) return "Send one message with the audio.";
  const msg = messages[0] as { role?: unknown; content?: unknown };
  if (msg.role !== "user" || !Array.isArray(msg.content)) return "Send one message with the audio.";
  if (body.tools || body.tool_choice || body.stream) return "This model only transcribes speech.";
  let audio = 0;
  let chars = 0;
  for (const part of msg.content as { type?: unknown; text?: unknown; input_audio?: { data?: unknown } }[]) {
    if (part?.type === "input_audio") {
      audio += 1;
      chars += String(part.input_audio?.data ?? "").length;
    } else if (part?.type === "text") {
      if (String(part.text ?? "").length > 2000) return "This model only transcribes speech.";
    } else return "This model only transcribes speech.";
  }
  if (audio !== 1) return "Send exactly one audio clip.";
  if (chars > cfg.maxAudioChars) return "That recording is too long. Keep it under a minute or so.";
  return "";
}

/** What chat says to a device whose token it doesn't know (never joined, signed out, revoked).
 * With Google sign-in on, that is how anyone gets in, so it says to sign in. The invite
 * wording is only for a server that still runs on invite codes alone. */
export function notSignedIn(cfg: Config): string {
  return cfg.googleClientId ? "Sign in to Pyxi to carry on." : "Sign in to the Pyxi beta first (Settings, invite code).";
}

/** Who is asking, once they may reach a model: signed in, not paused, on a version that
 * isn't withdrawn, inside their allowance and the month's caps, and not asking faster than a
 * person does. Otherwise the answer to send them. Chat and the voice share these rules; each
 * has its own count of asks a minute (a reply is one chat call and a handful of spoken lines). */
export async function admit(
  store: Store,
  cfg: Config,
  req: Request,
  stripe: Stripe | null = null,
  kind: "chat" | "speak" = "chat",
): Promise<Who | Response> {
  const who = await identify(store, req, cfg);
  // A website sign-in is for the plan pages only: to a model it is nobody.
  if (!who || who.web) return json({ error: { code: "not_signed_in", message: notSignedIn(cfg) } }, 401);
  if (!cfg.openrouterKey) return json({ error: { message: "The beta server has no model key set." } }, 503);
  const sw = await switches(store);
  if (sw.paused) return json({ error: { code: "paused", message: sw.paused } }, 503);
  const version = (req.headers.get("x-pyxi-version") ?? "").trim().replace(/^v/i, "");
  if (version && sw.blocked.includes(version)) return json({ error: { code: "update_needed", message: UPDATE_WORDS } }, 426);
  if (who.account) {
    // An account: the trial clock, the plan's standing and its allowance decide. Before it is
    // refused for a plan that has run out, Stripe is asked once: a renewal whose event never
    // arrived must not lock a paying customer out.
    if (standing(who.account, cfg).stop) who.account = await reconcile(store, cfg, who.account, stripe);
    const stop = await accountGate(store, cfg, who.account);
    if (stop) return stop;
  } else {
    const mine = await usage(store, cfg, who);
    if (mine.left_today_usd <= 0)
      return json({ error: { message: "You've used today's Pyxi beta allowance. It resets at midnight UTC." } }, 429);
  }
  // One device asking faster than any person or teammate does is a loop or a script.
  const minute = Math.floor(Date.now() / 60_000);
  const asks = await store.incr(`rl:${kind}:${who.id}:${minute}`, 1, 120);
  if (asks > (kind === "speak" ? cfg.speakPerMinute : cfg.chatPerMinute))
    return json({ error: { code: "too_fast", message: "Pyxi is being asked too fast. Give it a minute, then try again." } }, 429);
  const all = Number((await store.get(`spend:all:${month()}`)) ?? 0);
  const free = Number((await store.get(`spend:free:${month()}`)) ?? 0);
  // The monthly cap is for free use. Someone who pays is held to their own plan's allowance
  // (accountGate, above) and never to what everybody else spent: live, one setting left at
  // its default would have told every paying customer "at its limit for this month".
  const paying = paysNow(who, cfg);
  if (all >= cfg.hardCapUsd || (!paying && free >= cfg.monthlyCapUsd))
    return json(
      {
        error: {
          code: "busy_this_month",
          message: paying
            ? "Pyxi can't answer right now. That's a problem on our side, not with your plan. Please try again later."
            : "Pyxi's free use is at its limit for this month. Choose a plan to carry on, or come back next month.",
        },
      },
      429,
    );
  // For the founder's funnel: the day an account first asked something, and the first later
  // day it came back (two dates, nothing about what was asked). Looked at once a minute at
  // most, on a device's first ask of that minute.
  if (who.account && asks === 1) await mark(store, who.account.sub, { active: true });
  return who;
}

/** OpenAI-style chat completions, passed through to OpenRouter with the beta's limits. */
export async function chat(
  store: Store,
  cfg: Config,
  req: Request,
  fetchImpl: typeof fetch = fetch,
  stripe: Stripe | null = null,
): Promise<Response> {
  const who = await admit(store, cfg, req, stripe);
  if (who instanceof Response) return who;

  let body: Record<string, unknown>;
  try {
    body = (await req.json()) as Record<string, unknown>;
  } catch {
    return json({ error: { message: "Bad request body." } }, 400);
  }
  const model = String(body.model);
  const ears = !cfg.models.has(model) && cfg.earsModels.has(model);
  if (!cfg.models.has(model) && !ears) return json({ error: { message: `Model ${model} isn't part of the beta.` } }, 400);
  if (ears) {
    const problem = earsProblem(body, cfg);
    if (problem) return json({ error: { message: problem } }, 400);
  }
  const ceiling = ears ? EARS_MAX_TOKENS : cfg.maxTokens;
  body.max_tokens = Math.min(Number(body.max_tokens ?? ceiling), ceiling);
  body.usage = { include: true }; // OpenRouter reports the exact cost, which is what gets counted
  body.provider = noTraining(body.provider);

  const upstream = await fetchImpl("https://openrouter.ai/api/v1/chat/completions", {
    method: "POST",
    headers: {
      Authorization: `Bearer ${cfg.openrouterKey}`,
      "Content-Type": "application/json",
      "HTTP-Referer": "https://pyxi.app",
      "X-Title": "Pyxi",
      "X-User": userId(who), // per-user abuse tracking on OpenRouter's side, no identity
    },
    body: JSON.stringify(body),
  });
  // The model key refused (wrong, switched off, out of credit or over its limit) means nobody
  // gets a reply until the founder acts: say so at once, and at most once an hour.
  if ([401, 402, 403].includes(upstream.status))
    await alert(store, cfg.alertUrl, "model_key", `OpenRouter refused the server's key (${upstream.status}). Nobody can get a reply. Check the key's credit and its limit.`, 3600, fetchImpl);
  if (!upstream.body || !body.stream) {
    const text = await upstream.text();
    try {
      await record(store, cfg, who, Number((JSON.parse(text) as { usage?: { cost?: number } }).usage?.cost ?? 0), fetchImpl);
    } catch {
      /* not JSON: an upstream error, nothing to count */
    }
    return new Response(text, { status: upstream.status, headers: { "Content-Type": "application/json" } });
  }

  // Streaming: pass every byte straight through, and read the cost from the final usage chunk.
  // A reply that is cut off before that chunk (they spoke again, the app closed, a script hung
  // up on purpose) used to be counted as nothing at all. It is now counted by a fair guess
  // (roughCost), so walking away early is never a way round the allowance.
  let tail = "";
  let cost = 0;
  let written = 0;
  let settled = false;
  const asked = JSON.stringify(body).length;
  const decoder = new TextDecoder();
  const reader = upstream.body.getReader();
  const settle = async (finished: boolean) => {
    if (settled) return;
    settled = true;
    await record(store, cfg, who, cost > 0 || finished || upstream.status >= 400 ? cost : roughCost(model, asked, written), fetchImpl);
  };
  const counted = new ReadableStream<Uint8Array>({
    async pull(ctrl) {
      let chunk: ReadableStreamReadResult<Uint8Array>;
      try {
        chunk = await reader.read();
      } catch (err) {
        await settle(false);
        ctrl.error(err);
        return;
      }
      if (chunk.done) {
        await settle(true);
        ctrl.close();
        return;
      }
      ctrl.enqueue(chunk.value);
      written += chunk.value.byteLength;
      tail += decoder.decode(chunk.value, { stream: true });
      const lines = tail.split("\n");
      tail = lines.pop() ?? "";
      for (const line of lines) {
        if (!line.startsWith("data:") || !line.includes('"usage"')) continue;
        try {
          const c = (JSON.parse(line.slice(5)) as { usage?: { cost?: number } }).usage?.cost;
          if (typeof c === "number") cost = c;
        } catch {
          /* a partial or keep-alive line */
        }
      }
    },
    async cancel(reason) {
      await settle(false);
      await reader.cancel(reason).catch(() => undefined);
    },
  });
  return new Response(counted, {
    status: upstream.status,
    headers: { "Content-Type": "text/event-stream", "Cache-Control": "no-cache" },
  });
}
