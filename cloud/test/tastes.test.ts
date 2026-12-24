// What a plan may use: everyone gets the heart of Pyxi, Google's voices included; 3D models,
// routines and integrations beyond Google come with Pro and Max; the trial and Starter get one
// taste of each, counted on the server, once per account, for good.
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { run, signupsBodyFor } from "../admin.js";
import { adminAccount, signIn, signInWeb, standing } from "../lib/accounts.js";
import { chat, configFromEnv, join, me, tasteRequest, wantsTaste } from "../lib/beta.js";
import { checkout, webhook } from "../lib/billing.js";
import { speak } from "../lib/speak.js";
import { MemoryStore } from "../lib/store.js";
import { type Access, entitlements, FEATURES, type Features, funnelRange, LOCKED, NOTHING_USED, ONE_ONLY, TASTE, TASTED, type Where } from "../lib/tastes.js";
import { as, errorOf, FakeStripe, post, type Signer, signer, STRIPE_ENV, stripeEvent, stored } from "./helpers.js";

const DAY = 86_400_000;
const HOUR = 3_600_000;
const MODEL = "anthropic/claude-haiku-5.5";
const ADMIN = "admin-secret-for-tests";
const WEB_CLIENT = "5678-web.apps.googleusercontent.com";
const cfg = configFromEnv({ ...STRIPE_ENV, ADMIN_TOKEN: ADMIN, GOOGLE_WEB_CLIENT_ID: WEB_CLIENT });
const SUB = "108000000000000000001";
let google: Signer;
beforeAll(async () => {
  google = await signer();
});
afterEach(() => vi.useRealTimers());

/** Freeze "now" (only the clock: promises and crypto run as usual). */
function at(ms: number) {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(ms);
}
const T0 = Date.UTC(2027, 0, 10, 12, 0, 0);

interface View {
  plan: string;
  status: string;
  features: Features;
}
async function signedIn(store: MemoryStore, claims: Record<string, unknown> = {}, device?: string) {
  const res = await signIn(store, cfg, post("/api/auth/google", { id_token: await google.token(claims), ...(device ? { device } : {}) }), google.keys);
  expect(res.status).toBe(200);
  return (await res.json()) as { token: string; account: View };
}
const view = async (store: MemoryStore, token: string) =>
  ((await (await me(store, cfg, new Request("https://x/api/me", { headers: as(token) }))).json()) as { account: View }).account;
const feats = async (store: MemoryStore, token: string) => (await view(store, token)).features;
const accessOf = (f: Features) => Object.fromEntries(FEATURES.map((k) => [k, f[k].access]));
const ALL = (a: string) => Object.fromEntries(FEATURES.map((k) => [k, a]));
/** The trial and Starter: Google's voices, and a taste of each of the other three. */
const TASTES = { cloud_voice: "yes", models_3d: "taste", routines: "taste", integrations: "taste" };
/** The same, with every taste used up: the voice is still theirs. */
const USED_UP = { cloud_voice: "yes", models_3d: "no", routines: "no", integrations: "no" };

let nextId = 0;
const useId = () => `use-${String(++nextId).padStart(6, "0")}`;
/** What the app sends before it uses a tasted feature. */
const spend = (store: MemoryStore, token: string, body: Record<string, unknown>) =>
  tasteRequest(store, cfg, post("/api/taste", { id: useId(), ...body }, as(token)));
interface Spent {
  ok: boolean;
  feature: string;
  access: string;
  spent: boolean;
  features: Features;
}
const ok = async (res: Response) => {
  expect(res.status).toBe(200);
  return (await res.json()) as Spent;
};
const refused = async (res: Response) => {
  expect(res.status).toBe(402);
  return (await res.json()) as { error: { code: string; message: string; feature: string }; features: Features };
};

/** Put the account on a plan, as Stripe's event would. */
async function pay(store: MemoryStore, stripe: FakeStripe, token: string, plan: "starter" | "pro" | "max", status = "active") {
  if (!stripe.customers.length) expect((await checkout(store, cfg, post("/api/billing/checkout", { plan }, as(token)), stripe)).status).toBe(200);
  stripe.put("sub_1", "cus_test1", status, `price_${plan}_m`, Date.now() + 20 * DAY);
  expect((await webhook(store, cfg, await stripeEvent("customer.subscription.updated", { id: "sub_1", customer: "cus_test1" }), stripe)).status).toBe(200);
}
async function endPlan(store: MemoryStore, stripe: FakeStripe) {
  stripe.put("sub_1", "cus_test1", "canceled", "price_pro_m");
  expect((await webhook(store, cfg, await stripeEvent("customer.subscription.deleted", { id: "sub_1", customer: "cus_test1" }), stripe)).status).toBe(200);
}

/** Two seconds of silence as a WAV, the shape the speech model sends. */
function wav(): Uint8Array {
  const rate = 24000;
  const data = new Uint8Array(44 + rate * 4);
  const v = new DataView(data.buffer);
  data.set([82, 73, 70, 70], 0);
  data.set([87, 65, 86, 69, 102, 109, 116, 32], 8);
  v.setUint32(28, rate * 2, true);
  return data;
}
function voiceNet() {
  const net = { status: 200, asked: 0, fetchImpl: undefined as unknown as typeof fetch };
  net.fetchImpl = (async () => {
    net.asked += 1;
    return net.status === 200 ? new Response(wav().buffer as ArrayBuffer) : new Response("{}", { status: net.status });
  }) as unknown as typeof fetch;
  return net;
}
const LINE = { input: "July had the lowest revenue.", voice: "Achird" };
const say = (store: MemoryStore, token: string, fetchImpl: typeof fetch) => speak(store, cfg, post("/api/v1/audio/speech", LINE, as(token)), fetchImpl);
const model = (async () => new Response(JSON.stringify({ choices: [], usage: { cost: 0.01 } }), { status: 200 })) as unknown as typeof fetch;
const ask = (store: MemoryStore, token: string) => chat(store, cfg, post("/api/v1/chat/completions", { model: MODEL, messages: [{ role: "user", content: "hi" }] }, as(token)), model);

describe("the rule itself: every standing by every feature", () => {
  const where = (plan: string, status: string, stop = ""): Where => ({ plan, status, stop }) as Where;

  it("is the table the founder decided", () => {
    const table: [string, Where, Record<string, string>][] = [
      ["trial", where("trial", "trial"), TASTES],
      ["starter", where("starter", "active"), TASTES],
      ["pro", where("pro", "active"), ALL("yes")],
      ["max", where("max", "active"), ALL("yes")],
      ["starter, payment failed, in grace", where("starter", "past_due"), TASTES],
      ["pro, payment failed, in grace", where("pro", "past_due"), ALL("yes")],
      ["max, payment failed, in grace", where("max", "past_due"), ALL("yes")],
      ["pro, payment failed, grace over", where("pro", "past_due", "payment_failed"), ALL("no")],
      ["trial ended", where("none", "ended", "trial_ended"), ALL("no")],
      ["plan ended", where("none", "ended", "subscription_ended"), ALL("no")],
      ["invite-code tester (no account)", null, ALL("yes")],
    ];
    for (const [name, w, want] of table) expect(accessOf(entitlements(w, NOTHING_USED, T0)), name).toEqual(want);
  });

  it("a fresh taste says exactly how much there is", () => {
    expect(entitlements(where("trial", "trial"), NOTHING_USED, T0)).toEqual({
      cloud_voice: { access: "yes" },
      models_3d: { access: "taste", left: 2, of: 2, unit: "builds" },
      routines: { access: "taste", left: 3, of: 3, unit: "runs", bound: false },
      integrations: { access: "taste", left: 48, of: 48, unit: "hours", bound: false, ends_at: null },
    });
    expect([TASTE.modelBuilds, TASTE.routineRuns, TASTE.integrationHours]).toEqual([2, 3, 48]);
    expect(TASTED).toEqual(["models_3d", "routines", "integrations"]);
  });

  it("counts a taste down, then locks it with the sentence to show", () => {
    const part = entitlements(where("starter", "active"), { models: 0, runs: 2, routine: true, integration: T0 - 47.5 * HOUR }, T0);
    expect(part.routines).toEqual({ access: "taste", left: 1, of: 3, unit: "runs", bound: true });
    expect(part.integrations).toEqual({ access: "taste", left: 1, of: 48, unit: "hours", bound: true, ends_at: new Date(T0 + HOUR / 2).toISOString() });
    const gone = entitlements(where("trial", "trial"), { models: 2, runs: 3, routine: true, integration: T0 - 48 * HOUR }, T0);
    for (const f of TASTED) expect(gone[f]).toEqual({ access: "no", why: "taste_used", message: LOCKED[f] });
  });

  it("Google's voices are everyone's: yes on every plan, whatever was used, and never a taste", () => {
    const used = { models: 2, runs: 3, routine: true, integration: T0 - 48 * HOUR };
    for (const [plan, status] of [["trial", "trial"], ["starter", "active"], ["starter", "past_due"], ["pro", "active"], ["max", "active"]]) {
      expect(entitlements(where(plan, status), NOTHING_USED, T0).cloud_voice, plan).toEqual({ access: "yes" });
      expect(entitlements(where(plan, status), used, T0).cloud_voice, plan).toEqual({ access: "yes" });
    }
    expect(entitlements(null).cloud_voice).toEqual({ access: "yes" });
    // Only when Pyxi itself is stopped is the voice stopped with it.
    expect(entitlements(where("none", "ended", "trial_ended"), NOTHING_USED, T0).cloud_voice).toMatchObject({ access: "no", why: "no_plan" });
    // The key is still there for an app from before, which reads it.
    expect(FEATURES).toContain("cloud_voice");
    expect(Object.keys(LOCKED).sort()).toEqual(["integrations", "models_3d", "routines"]);
  });

  it("Pro and Max are yes whatever was used before, and a plan that is over is no whatever is left", () => {
    const used = { models: 2, runs: 3, routine: true, integration: 1 };
    expect(accessOf(entitlements(where("pro", "active"), used, T0))).toEqual(ALL("yes"));
    expect(accessOf(entitlements(where("max", "active"), used, T0))).toEqual(ALL("yes"));
    const over = entitlements(where("none", "ended", "subscription_ended"), NOTHING_USED, T0);
    for (const f of FEATURES) expect(over[f]).toMatchObject({ access: "no", why: "no_plan" });
  });

  it("the sentences are plain: no dash, no pressure", () => {
    for (const s of [...Object.values(LOCKED), ...Object.values(ONE_ONLY)]) {
      expect(s).not.toMatch(/[—–!]/);
      expect(s).toMatch(/Pro and Max\.?/);
      expect(s).not.toMatch(/hurry|today|last chance|don't miss|upgrade now|limited/i);
    }
  });
});

describe("what the app is told", () => {
  it("the sign-in reply and /api/me both carry the features, inside the account", async () => {
    const store = new MemoryStore();
    const { token, account } = await signedIn(store);
    expect(accessOf(account.features)).toEqual(TASTES);
    expect(account.features.cloud_voice).toEqual({ access: "yes" });
    expect(await feats(store, token)).toEqual(account.features);
  });

  it("an app from before this sends nothing new and everything it used still works", async () => {
    const store = new MemoryStore();
    // Sign-in with the old body, the old reply's fields all still there.
    const { token, account } = await signedIn(store);
    for (const k of ["email", "plan", "status", "trial_ends_at", "days_left", "renews_at", "cancels", "allowance", "mail_access"]) expect(account).toHaveProperty(k);
    const mine = (await (await me(store, cfg, new Request("https://x/api/me", { headers: as(token) }))).json()) as Record<string, unknown>;
    expect(Object.keys(mine).sort()).toEqual(["account", "daily_limit_usd", "left_today_usd", "spent_today_usd", "user"]);
    // It chats, and it never calls /api/taste: nothing is counted, nothing is refused.
    expect((await ask(store, token)).status).toBe(200);
    expect([...store.data.keys()].filter((k) => k.startsWith("taste:"))).toEqual([]);
    // Its voice works, and is never refused for the plan: it reads "yes" where it read a taste.
    const net = voiceNet();
    for (let i = 0; i < 20; i++) expect((await say(store, token, net.fetchImpl)).status).toBe(200);
    expect([...store.data.keys()].filter((k) => k.startsWith("taste:"))).toEqual([]);
  });

  it("an invite-code tester has no account, and may use everything", async () => {
    const store = new MemoryStore();
    const { token } = (await (await join(store, cfg, "FIREFLY")).json()) as { token: string };
    const mine = (await (await me(store, cfg, new Request("https://x/api/me", { headers: as(token) }))).json()) as { account: unknown };
    expect(mine.account).toBeNull();
    const built = await ok(await spend(store, token, { feature: "models_3d" }));
    expect([built.access, built.spent]).toEqual(["yes", false]);
    expect(accessOf(built.features)).toEqual(ALL("yes"));
    expect((await ok(await spend(store, token, { feature: "models_3d" }))).access).toBe("yes"); // and again
    const net = voiceNet();
    for (let i = 0; i < 18; i++) expect((await say(store, token, net.fetchImpl)).status).toBe(200);
    expect([...store.data.keys()].filter((k) => k.startsWith("taste:") || k.startsWith("fun:"))).toEqual([]);
  });
});

describe("POST /api/taste: spending a taste", () => {
  it("a 3D model: two builds are the taste, the same id again is the same build, the third is refused", async () => {
    const store = new MemoryStore();
    const { token } = await signedIn(store);
    const first = await ok(await spend(store, token, { feature: "models_3d", id: "build-0001" }));
    expect(first).toMatchObject({ ok: true, feature: "models_3d", access: "taste", spent: true });
    expect(first.features.models_3d).toEqual({ access: "taste", left: 1, of: 2, unit: "builds" });
    // The app retries (the reply was lost on the way): the build it was told to go ahead with still goes ahead.
    for (let i = 0; i < 3; i++) expect(await ok(await spend(store, token, { feature: "models_3d", id: "build-0001" }))).toMatchObject({ access: "taste", spent: false });
    expect(store.data.get(`taste:${SUB}:models`)).toBe("1");
    const next = await ok(await spend(store, token, { feature: "models_3d", id: "build-0002" }));
    expect(next.features.models_3d).toEqual({ access: "no", why: "taste_used", message: LOCKED.models_3d });
    const second = await refused(await spend(store, token, { feature: "models_3d", id: "build-0003" }));
    expect(second.error).toEqual({ code: "taste_used", message: "You've built your two free 3D models. More come with Pro and Max.", feature: "models_3d" });
    expect(second.features.models_3d.access).toBe("no");
    expect(second.features.routines.access).toBe("taste"); // the other tastes are untouched
    expect(second.features.cloud_voice.access).toBe("yes");
    expect(store.data.get(`taste:${SUB}:models`)).toBe("2");
  });

  it("a routine: one routine, its first three runs", async () => {
    const store = new MemoryStore();
    const { token } = await signedIn(store);
    // Making the routine chooses it and spends no run.
    const made = await ok(await spend(store, token, { feature: "routines", item: "routine-morning", claim_only: true }));
    expect([made.spent, made.features.routines]).toEqual([false, { access: "taste", left: 3, of: 3, unit: "runs", bound: true }]);
    // A second routine is not part of the taste.
    const other = await refused(await spend(store, token, { feature: "routines", item: "routine-evening", claim_only: true }));
    expect(other.error).toEqual({ code: "taste_other", message: "Your plan includes one routine to try. More come with Pro and Max.", feature: "routines" });
    expect((await refused(await spend(store, token, { feature: "routines", item: "routine-evening" }))).error.code).toBe("taste_other");
    // Three runs, one of them retried.
    const run1 = await ok(await spend(store, token, { feature: "routines", item: "routine-morning", id: "run-00001" }));
    expect([run1.spent, (run1.features.routines as { left: number }).left]).toEqual([true, 2]);
    expect((await ok(await spend(store, token, { feature: "routines", item: "routine-morning", id: "run-00001" }))).spent).toBe(false);
    expect((await ok(await spend(store, token, { feature: "routines", item: "routine-morning", id: "run-00002" }))).spent).toBe(true);
    const last = await ok(await spend(store, token, { feature: "routines", item: "routine-morning", id: "run-00003" }));
    expect([last.access, last.spent, last.features.routines.access]).toEqual(["taste", true, "no"]);
    const fourth = await refused(await spend(store, token, { feature: "routines", item: "routine-morning", id: "run-00004" }));
    expect(fourth.error).toEqual({ code: "taste_used", message: "Your routine has had its three free runs. Routines come with Pro and Max.", feature: "routines" });
    expect((await refused(await spend(store, token, { feature: "routines", item: "routine-morning", claim_only: true }))).error.code).toBe("taste_used");
    expect(store.data.get(`taste:${SUB}:runs`)).toBe("3");
    // A run without a routine made first chooses the routine as it runs.
    const store2 = new MemoryStore();
    const b = await signedIn(store2);
    expect((await ok(await spend(store2, b.token, { feature: "routines", item: "routine-only" }))).features.routines).toEqual({ access: "taste", left: 2, of: 3, unit: "runs", bound: true });
  });

  it("an integration beyond Google: one connection, for 48 hours from its first use", async () => {
    at(T0);
    const store = new MemoryStore();
    const { token, account } = await signedIn(store);
    expect(account.features.integrations).toMatchObject({ left: 48, ends_at: null }); // looking does not start it
    const first = await ok(await spend(store, token, { feature: "integrations", item: "integration-notes" }));
    expect([first.access, first.spent]).toEqual(["taste", true]);
    expect(first.features.integrations).toEqual({ access: "taste", left: 48, of: 48, unit: "hours", bound: true, ends_at: new Date(T0 + 48 * HOUR).toISOString() });
    // It is a window of time, not a count: used as often as they like until it closes.
    at(T0 + 30 * HOUR);
    for (let i = 0; i < 5; i++) expect(await ok(await spend(store, token, { feature: "integrations", item: "integration-notes" }))).toMatchObject({ access: "taste", spent: false });
    expect((await feats(store, token)).integrations).toMatchObject({ access: "taste", left: 18, ends_at: new Date(T0 + 48 * HOUR).toISOString() });
    // A second integration is not part of it, and asking does not move the clock.
    const other = await refused(await spend(store, token, { feature: "integrations", item: "integration-tasks" }));
    expect(other.error).toEqual({ code: "taste_other", message: "Your plan includes one connection beyond Google to try. More come with Pro and Max.", feature: "integrations" });
    at(T0 + 48 * HOUR - 1000);
    expect((await ok(await spend(store, token, { feature: "integrations", item: "integration-notes" }))).access).toBe("taste");
    at(T0 + 48 * HOUR);
    const late = await refused(await spend(store, token, { feature: "integrations", item: "integration-notes" }));
    expect(late.error).toEqual({ code: "taste_used", message: "Your 48 hours with this connection are up. Connections beyond Google come with Pro and Max.", feature: "integrations" });
    expect((await refused(await spend(store, token, { feature: "integrations", item: "integration-tasks" }))).error.code).toBe("taste_used");
    expect((await feats(store, token)).integrations).toEqual({ access: "no", why: "taste_used", message: LOCKED.integrations });
  });

  it("two requests at once can't both have the last one, and one use sent twice at once is counted once", async () => {
    const store = new MemoryStore();
    const { token } = await signedIn(store);
    const builds = await Promise.all(Array.from({ length: 6 }, () => spend(store, token, { feature: "models_3d" })));
    expect(builds.filter((r) => r.status === 200).length).toBe(TASTE.modelBuilds);
    expect(builds.filter((r) => r.status === 402).length).toBe(6 - TASTE.modelBuilds);
    expect(store.data.get(`taste:${SUB}:models`)).toBe(String(TASTE.modelBuilds));
    const twins = await Promise.all([1, 2, 3].map(() => spend(store, token, { feature: "routines", item: "routine-morning", id: "run-twin-1" })));
    expect(twins.every((r) => r.status === 200)).toBe(true);
    expect(store.data.get(`taste:${SUB}:runs`)).toBe("1");
    const starts = await Promise.all(["integration-a1", "integration-b2", "integration-c3"].map((item) => spend(store, token, { feature: "integrations", item })));
    expect(starts.filter((r) => r.status === 200).length).toBe(1); // one connection, whichever got there first
  });

  it("refuses what isn't a use it knows, and spends nothing", async () => {
    const store = new MemoryStore();
    const { token } = await signedIn(store);
    const sent = (body: unknown) => tasteRequest(store, cfg, post("/api/taste", body, as(token)));
    for (const body of [
      { feature: "cloud_voice", id: "line-00001" }, // the voice is part of every plan: there is nothing to spend
      { feature: "everything", id: "line-00001" },
      { feature: "models_3d" }, // no id
      { feature: "models_3d", id: "short" },
      { feature: "models_3d", id: "has spaces in it" },
      { feature: "routines", id: "run-00001" }, // which routine?
      { feature: "integrations", id: "use-00001", item: "x".repeat(81) },
      "not json",
    ]) {
      const res = await sent(body);
      expect(res.status).toBe(400);
      expect((await errorOf(res)).code).toBe("bad_taste_request");
    }
    expect([...store.data.keys()].filter((k) => k.startsWith("taste:"))).toEqual([]);
    // Nobody, and a sign-in from the website (which can only see the plan).
    expect((await tasteRequest(store, cfg, post("/api/taste", { feature: "models_3d", id: "build-0001" }, as("pyxi_nobody")))).status).toBe(401);
    const web = await signInWeb(store, cfg, post("/api/auth/web", { id_token: await google.token({ aud: WEB_CLIENT }) }), google.keys);
    const webToken = ((await web.json()) as { token: string }).token;
    const res = await tasteRequest(store, cfg, post("/api/taste", { feature: "models_3d", id: "build-0001" }, as(webToken)));
    expect([res.status, (await errorOf(res)).code]).toEqual([401, "not_signed_in"]);
    expect([...store.data.keys()].filter((k) => k.startsWith("taste:"))).toEqual([]);
  });

  it("when Pyxi itself is stopped it says that, in its own words, and spends nothing", async () => {
    at(T0);
    const store = new MemoryStore();
    const { token } = await signedIn(store);
    at(T0 + 8 * DAY);
    const res = await spend(store, token, { feature: "models_3d" });
    expect(res.status).toBe(402);
    expect(await errorOf(res)).toEqual({ code: "trial_ended", message: "Your 7-day trial has ended. Choose a plan to keep going." });
    expect(accessOf(await feats(store, token))).toEqual(ALL("no"));
    expect([...store.data.keys()].filter((k) => k.startsWith("taste:"))).toEqual([]);
    // The trial's allowance all used: a build could not run, so the taste is kept for later.
    at(T0);
    const store2 = new MemoryStore();
    const b = await signedIn(store2);
    store2.data.set(`spend:trial:${SUB}`, "1.5");
    const used = await spend(store2, b.token, { feature: "models_3d" });
    expect([used.status, (await errorOf(used)).code]).toEqual([429, "allowance_used"]);
    expect(store2.data.get(`taste:${SUB}:models`)).toBeUndefined();
  });

  it("is a route of its own that shares /api/me's function, so there are still twelve", async () => {
    const { readdirSync, readFileSync, statSync } = await import("node:fs");
    const { join: path } = await import("node:path");
    const walk = (dir: string): string[] => readdirSync(dir).flatMap((f) => (statSync(path(dir, f)).isDirectory() ? walk(path(dir, f)) : [path(dir, f)]));
    expect(walk(path(import.meta.dirname, "..", "api")).filter((f) => f.endsWith(".ts")).length).toBe(12);
    const rewrites = JSON.parse(readFileSync(path(import.meta.dirname, "..", "vercel.json"), "utf-8")).rewrites as { source: string; destination: string }[];
    expect(rewrites).toContainEqual({ source: "/api/taste", destination: "/api/me?taste=1" });
    expect(wantsTaste(post("/api/taste", {}))).toBe(true);
    expect(wantsTaste(post("/api/me?taste=1", {}))).toBe(true);
    expect(wantsTaste(post("/api/me", {}))).toBe(false);
    const route = (await import("../api/me")) as Record<string, unknown>;
    expect([typeof route.GET, typeof route.POST]).toEqual(["function", "function"]);
  });
});

describe("Google's voices are part of every plan", () => {
  it("the trial hears every line in Google's voices: no count, no limit, no refusal", async () => {
    const store = new MemoryStore();
    const { token } = await signedIn(store);
    const net = voiceNet();
    for (let i = 0; i < 40; i++) expect((await say(store, token, net.fetchImpl)).status, `line ${i + 1}`).toBe(200);
    expect(net.asked).toBe(40);
    expect((await feats(store, token)).cloud_voice).toEqual({ access: "yes" });
    // Nothing is kept for it: no count, and no step in the founder's funnel.
    expect([...store.data.keys()].filter((k) => k.startsWith("taste:"))).toEqual([]);
    expect(JSON.stringify([...store.data.entries()].filter(([k]) => k.startsWith("fun:")))).not.toMatch(/cloud_voice|taste|lock/);
    expect((await ask(store, token)).status).toBe(200);
  });

  it("many lines at once are all spoken", async () => {
    const store = new MemoryStore();
    const { token } = await signedIn(store);
    const net = voiceNet();
    const all = await Promise.all(Array.from({ length: 40 }, () => say(store, token, net.fetchImpl)));
    expect(all.filter((r) => r.status === 200).length).toBe(40);
  });

  it("a count left over from when the voice was a taste refuses nobody", async () => {
    const store = new MemoryStore();
    const { token } = await signedIn(store);
    store.data.set(`taste:${SUB}:voice`, "15"); // an account that heard its 15 lines, before
    const net = voiceNet();
    expect((await feats(store, token)).cloud_voice).toEqual({ access: "yes" });
    for (let i = 0; i < 5; i++) expect((await say(store, token, net.fetchImpl)).status).toBe(200);
    expect(store.data.get(`taste:${SUB}:voice`)).toBe("15"); // not touched either
  });

  it("every plan is the same: Starter, Pro and Max, and a card still inside its grace", async () => {
    for (const plan of ["starter", "pro", "max"] as const) {
      const store = new MemoryStore();
      const stripe = new FakeStripe();
      const { token } = await signedIn(store);
      const net = voiceNet();
      await pay(store, stripe, token, plan);
      for (let i = 0; i < 40; i++) expect((await say(store, token, net.fetchImpl)).status, `${plan} line ${i + 1}`).toBe(200);
      expect((await feats(store, token)).cloud_voice).toEqual({ access: "yes" });
      await pay(store, stripe, token, plan, "past_due");
      expect((await view(store, token)).status).toBe("past_due");
      expect((await say(store, token, net.fetchImpl)).status).toBe(200);
      expect([...store.data.keys()].filter((k) => k.startsWith("taste:"))).toEqual([]);
    }
  });

  it("what it costs is still counted against the allowance, and a line never spoken costs nothing", async () => {
    const store = new MemoryStore();
    const { token } = await signedIn(store);
    const net = voiceNet();
    net.status = 500;
    for (let i = 0; i < 5; i++) expect((await say(store, token, net.fetchImpl)).status).toBe(502);
    expect(store.data.get(`spend:trial:${SUB}`)).toBeUndefined();
    expect((await speak(store, cfg, post("/api/v1/audio/speech", { input: "Hello.", voice: "alloy" }, as(token)), net.fetchImpl)).status).toBe(400);
    net.status = 200;
    expect((await say(store, token, net.fetchImpl)).status).toBe(200);
    const one = Number(store.data.get(`spend:trial:${SUB}`));
    expect(one).toBeCloseTo(2 * cfg.voiceUsdPerSecond + (LINE.input.length / 1000) * cfg.voiceUsdPer1kChars, 9);
    expect((await say(store, token, net.fetchImpl)).status).toBe(200);
    expect(Number(store.data.get(`spend:trial:${SUB}`))).toBeCloseTo(2 * one, 9);
  });

  it("the per-minute limit still holds it", async () => {
    at(T0);
    const store = new MemoryStore();
    const { token } = await signedIn(store);
    const net = voiceNet();
    for (let i = 0; i < cfg.speakPerMinute; i++) expect((await say(store, token, net.fetchImpl)).status).toBe(200);
    const res = await say(store, token, net.fetchImpl);
    expect(res.status).toBe(429);
    expect(net.asked).toBe(cfg.speakPerMinute);
  });

  it("when Pyxi itself is stopped the voice stops with it, in the account's own words", async () => {
    at(T0);
    const store = new MemoryStore();
    const { token } = await signedIn(store);
    at(T0 + 8 * DAY);
    const net = voiceNet();
    const res = await say(store, token, net.fetchImpl);
    expect([res.status, (await errorOf(res)).code]).toEqual([402, "trial_ended"]);
    expect(net.asked).toBe(0);
  });
});

describe("a taste is once per account, for good", () => {
  /** Use every taste up. */
  async function useAll(store: MemoryStore, token: string) {
    for (let i = 0; i < TASTE.modelBuilds; i++) await ok(await spend(store, token, { feature: "models_3d" }));
    for (let i = 0; i < TASTE.routineRuns; i++) await ok(await spend(store, token, { feature: "routines", item: "routine-morning" }));
    await ok(await spend(store, token, { feature: "integrations", item: "integration-notes" }));
  }
  const GONE = { cloud_voice: "yes", models_3d: "no", routines: "no", integrations: "taste" }; // the 48 hours are still running

  it("signing in on another device, or signing out and in, brings nothing back", async () => {
    at(T0);
    const store = new MemoryStore();
    const first = await signedIn(store, {}, "a".repeat(64));
    await useAll(store, first.token);
    expect(accessOf(await feats(store, first.token))).toEqual(GONE);
    // A second computer, a fresh install: a new token, the same account.
    const second = await signedIn(store, {}, "b".repeat(64));
    expect(second.token).not.toBe(first.token);
    expect(accessOf(second.account.features)).toEqual(GONE);
    expect((await refused(await spend(store, second.token, { feature: "models_3d" }))).error.code).toBe("taste_used");
    expect((await refused(await spend(store, second.token, { feature: "routines", item: "routine-morning" }))).error.code).toBe("taste_used");
    expect((await refused(await spend(store, second.token, { feature: "routines", item: "routine-brand-new" }))).error.code).toBe("taste_other");
    expect((await say(store, second.token, voiceNet().fetchImpl)).status).toBe(200); // the voice is not a taste
    at(T0 + 49 * HOUR);
    expect(accessOf(await feats(store, second.token))).toEqual(USED_UP);
    // The same ids the first device used are not a way back in either.
    expect((await refused(await spend(store, second.token, { feature: "models_3d", id: "a-new-id-0001" }))).error.code).toBe("taste_used");
  });

  it("a longer trial from the founder, or being erased and starting over, brings nothing back", async () => {
    at(T0);
    const store = new MemoryStore();
    const { token } = await signedIn(store);
    await useAll(store, token);
    at(T0 + 8 * DAY);
    expect(accessOf(await feats(store, token))).toEqual(ALL("no"));
    const admin = (body: Record<string, unknown>) => adminAccount(store, cfg, post("/api/admin/account", { email: "anna@example.com", ...body }, as(ADMIN)));
    expect((await admin({ extend_trial_days: 7 })).status).toBe(200);
    const back = await view(store, token);
    expect(back.plan).toBe("trial");
    for (const f of TASTED) expect(back.features[f]).toMatchObject({ access: "no", why: "taste_used" });
    expect(back.features.cloud_voice).toEqual({ access: "yes" });
    // Erased, then the same Google account signs in again.
    expect((await admin({ erase: true })).status).toBe(200);
    const again = await signedIn(store);
    for (const f of TASTED) expect(again.account.features[f]).toMatchObject({ access: "no", why: "taste_used" });
    expect((await refused(await spend(store, again.token, { feature: "models_3d" }))).error.code).toBe("taste_used");
  });

  it("paying for Pro or Max unlocks at once, and counts nothing", async () => {
    for (const plan of ["pro", "max"] as const) {
      at(T0);
      const store = new MemoryStore();
      const stripe = new FakeStripe();
      const { token } = await signedIn(store);
      await useAll(store, token);
      expect((await refused(await spend(store, token, { feature: "models_3d" }))).error.code).toBe("taste_used");
      await pay(store, stripe, token, plan);
      expect(accessOf(await feats(store, token))).toEqual(ALL("yes")); // the very next look
      const before = JSON.stringify([...store.data.entries()].filter(([k]) => k.startsWith("taste:")));
      for (let i = 0; i < 4; i++) expect(await ok(await spend(store, token, { feature: "models_3d" }))).toMatchObject({ access: "yes", spent: false });
      for (const item of ["routine-morning", "routine-evening", "routine-weekly"])
        for (let i = 0; i < 5; i++) expect((await ok(await spend(store, token, { feature: "routines", item }))).access).toBe("yes");
      for (const item of ["integration-notes", "integration-tasks"]) expect((await ok(await spend(store, token, { feature: "integrations", item }))).access).toBe("yes");
      expect(JSON.stringify([...store.data.entries()].filter(([k]) => k.startsWith("taste:")))).toBe(before);
    }
  });

  it("someone who paid a moment ago, whose news from Stripe is late, is not charged a taste", async () => {
    const store = new MemoryStore();
    const stripe = new FakeStripe();
    const { token } = await signedIn(store);
    expect((await checkout(store, cfg, post("/api/billing/checkout", { plan: "pro" }, as(token)), stripe)).status).toBe(200);
    stripe.put("sub_1", "cus_test1", "active", "price_pro_m"); // paid at Stripe; no event has arrived
    const res = await ok(await tasteRequest(store, cfg, post("/api/taste", { feature: "models_3d", id: useId() }, as(token)), stripe));
    expect([res.access, res.spent]).toEqual(["yes", false]);
    expect(store.data.get(`taste:${SUB}:models`)).toBeUndefined();
  });

  it("a plan that ends locks again, and does not give the tastes back", async () => {
    at(T0);
    const store = new MemoryStore();
    const stripe = new FakeStripe();
    const { token } = await signedIn(store);
    await useAll(store, token);
    await pay(store, stripe, token, "pro");
    expect(accessOf(await feats(store, token))).toEqual(ALL("yes"));
    await endPlan(store, stripe);
    // Nothing runs without a plan...
    const over = await view(store, token);
    expect([over.plan, over.status]).toEqual(["none", "ended"]);
    for (const f of FEATURES) expect(over.features[f]).toMatchObject({ access: "no", why: "no_plan" });
    const res = await spend(store, token, { feature: "models_3d" });
    expect([res.status, (await errorOf(res)).code]).toEqual([402, "subscription_ended"]);
    // ...and on Starter afterwards the tastes are as used as they were.
    at(T0 + 5 * DAY);
    await pay(store, stripe, token, "starter");
    const starter = await view(store, token);
    expect(starter.plan).toBe("starter");
    for (const f of TASTED) expect(starter.features[f]).toMatchObject({ access: "no", why: "taste_used" });
    expect(starter.features.cloud_voice).toEqual({ access: "yes" });
    expect((await refused(await spend(store, token, { feature: "models_3d" }))).error.code).toBe("taste_used");
    expect((await say(store, token, voiceNet().fetchImpl)).status).toBe(200);
    // Moving up from Starter to Pro opens them at once.
    await pay(store, stripe, token, "pro");
    expect(accessOf(await feats(store, token))).toEqual(ALL("yes"));
  });

  it("a failing card: what the plan gave stays for the grace period, then everything stops", async () => {
    at(T0);
    const store = new MemoryStore();
    const stripe = new FakeStripe();
    const { token } = await signedIn(store);
    await pay(store, stripe, token, "pro");
    await pay(store, stripe, token, "pro", "past_due");
    expect((await view(store, token)).status).toBe("past_due");
    expect(accessOf(await feats(store, token))).toEqual(ALL("yes"));
    expect((await ok(await spend(store, token, { feature: "models_3d" }))).access).toBe("yes");
    at(T0 + (cfg.graceDays + 1) * DAY);
    expect(standing(stored(store) as never, cfg).stop).toBe("payment_failed");
    for (const f of FEATURES) expect((await feats(store, token))[f]).toMatchObject({ access: "no", why: "no_plan" });
    const res = await spend(store, token, { feature: "models_3d" });
    expect([res.status, (await errorOf(res)).code]).toEqual([402, "payment_failed"]);
    // Starter with a failing card keeps its tastes for the grace period: no more than that.
    at(T0);
    const store2 = new MemoryStore();
    const stripe2 = new FakeStripe();
    const b = await signedIn(store2);
    await pay(store2, stripe2, b.token, "starter");
    await pay(store2, stripe2, b.token, "starter", "past_due");
    expect(accessOf(await feats(store2, b.token))).toEqual(TASTES);
  });
});

describe("what is kept for a taste", () => {
  it("is counts, a short hash and a time: never the routine's or the integration's own name", async () => {
    at(T0);
    const store = new MemoryStore();
    const { token } = await signedIn(store);
    await ok(await spend(store, token, { feature: "models_3d", id: "BUILD-ID-SECRET" }));
    await ok(await spend(store, token, { feature: "routines", item: "ROUTINE-NAME-SECRET", id: "RUN-ID-SECRET" }));
    await ok(await spend(store, token, { feature: "integrations", item: "INTEGRATION-NAME-SECRET" }));
    await say(store, token, voiceNet().fetchImpl);
    const kept = [...store.data.entries()].filter(([k]) => k.startsWith("taste:"));
    expect(JSON.stringify(kept)).not.toMatch(/SECRET|July|revenue/);
    const shapes = kept.map(([k]) => k.replace(/:id:[0-9a-f]{16}$/, ":id:<hash>")).sort();
    expect(shapes).toEqual([
      `taste:${SUB}:id:<hash>`,
      `taste:${SUB}:id:<hash>`,
      `taste:${SUB}:integration`,
      `taste:${SUB}:models`,
      `taste:${SUB}:routine`,
      `taste:${SUB}:runs`,
    ]);
    const get = (what: string) => store.data.get(`taste:${SUB}:${what}`)!;
    expect([get("models"), get("runs")]).toEqual(["1", "1"]);
    expect(JSON.parse(get("routine"))).toEqual({ item: expect.stringMatching(/^[0-9a-f]{16}$/), at: T0 });
    expect(JSON.parse(get("integration"))).toEqual({ item: expect.stringMatching(/^[0-9a-f]{16}$/), at: T0 });
    for (const [k, v] of kept) if (k.includes(":id:")) expect(v).toBe("1");
    // The account record itself has no new field.
    expect(Object.keys(stored(store)).sort()).toEqual(["cancels", "created", "customer", "email", "erased", "past_due_since", "period_end", "plan", "revoked", "status", "sub", "subscription", "trial_ends"]);
  });
});

describe("the founder's funnel", () => {
  interface Funnel {
    from: string;
    to: string;
    accounts_created: number;
    made_a_request: number;
    active_on_a_second_day: number;
    used_taste: Record<string, number>;
    hit_lock: Record<string, number>;
    checkout_started: number;
    paid: number;
    paid_by_plan: Record<string, number>;
  }
  const funnelOf = async (store: MemoryStore, range: Record<string, unknown> = {}) => {
    const res = await adminAccount(store, cfg, post("/api/admin/account", { signups: true, ...range }, as(ADMIN)));
    expect(res.status).toBe(200);
    return ((await res.json()) as { funnel: Funnel }).funnel;
  };
  const person = (n: number) => ({ sub: `10800000000000000010${n}`, email: `person${n}@example.com` });

  it("counts how far the accounts made in a range of days got", async () => {
    const store = new MemoryStore();
    const stripe = new FakeStripe();
    const net = voiceNet();
    // Day one: five people sign up. One never asks anything.
    at(T0);
    const p = [];
    for (let n = 1; n <= 5; n++) p.push(await signedIn(store, person(n)));
    for (const n of [0, 1, 2, 3]) expect((await ask(store, p[n].token)).status).toBe(200);
    // One hears the voice (which is no step in the funnel), builds a model, and meets the model's lock.
    await say(store, p[0].token, net.fetchImpl);
    for (let i = 0; i < TASTE.modelBuilds; i++) await ok(await spend(store, p[0].token, { feature: "models_3d" }));
    await refused(await spend(store, p[0].token, { feature: "models_3d" }));
    // One makes a routine run and connects an integration.
    await ok(await spend(store, p[1].token, { feature: "routines", item: "routine-morning" }));
    await ok(await spend(store, p[1].token, { feature: "integrations", item: "integration-notes" }));
    // Day three: three of them come back; one hears the voice a good deal, and meets no lock.
    at(T0 + 2 * DAY);
    for (const n of [0, 1, 2]) expect((await ask(store, p[n].token)).status).toBe(200);
    for (let i = 0; i < 20; i++) expect((await say(store, p[2].token, net.fetchImpl)).status).toBe(200);
    // Two open the payment page; one of them pays, for Pro.
    expect((await checkout(store, cfg, post("/api/billing/checkout", { plan: "pro" }, as(p[0].token)), stripe)).status).toBe(200);
    expect((await checkout(store, cfg, post("/api/billing/checkout", { plan: "starter" }, as(p[1].token)), stripe)).status).toBe(200);
    stripe.put("sub_1", "cus_test1", "active", "price_pro_m", Date.now() + 20 * DAY);
    await webhook(store, cfg, await stripeEvent("customer.subscription.created", { id: "sub_1", customer: "cus_test1" }), stripe);
    // Much later, someone else signs up: not part of January's count.
    at(T0 + 40 * DAY);
    await signedIn(store, person(9));

    const january = await funnelOf(store, { from: "2027-01-01", to: "2027-01-31" });
    expect(january).toEqual({
      from: "2027-01-01",
      to: "2027-01-31",
      accounts_created: 5,
      made_a_request: 4,
      active_on_a_second_day: 3,
      used_taste: { models_3d: 1, routines: 1, integrations: 1 },
      hit_lock: { models_3d: 1, routines: 0, integrations: 0 },
      checkout_started: 2,
      paid: 1,
      paid_by_plan: { starter: 0, pro: 1, max: 0 },
    });
    expect(await funnelOf(store, { from: "2027-02-01", to: "2027-02-28" })).toMatchObject({ accounts_created: 1, made_a_request: 0, paid: 0 });
    // No range: the last 30 days, to today.
    expect(await funnelOf(store)).toMatchObject({ from: "2027-01-21", to: "2027-02-19", accounts_created: 1 });
    // Counts and nothing else: no address, no id.
    expect(JSON.stringify(january)).not.toMatch(/@|108000|person/);
  });

  it("keeps a few day stamps per account and nothing that was asked", async () => {
    at(T0);
    const store = new MemoryStore();
    const stripe = new FakeStripe();
    const { token } = await signedIn(store);
    await ask(store, token);
    await ask(store, token);
    expect(JSON.parse(store.data.get(`fun:${SUB}`)!)).toEqual({ first: "2027-01-10" });
    at(T0 + DAY);
    await ask(store, token);
    for (let i = 0; i < TASTE.modelBuilds; i++) await ok(await spend(store, token, { feature: "models_3d" }));
    await refused(await spend(store, token, { feature: "models_3d" }));
    at(T0 + 3 * DAY);
    await ask(store, token); // a third day changes nothing: only the first two are kept
    await refused(await spend(store, token, { feature: "models_3d" })); // nor does meeting the same lock again
    await pay(store, stripe, token, "max");
    await pay(store, stripe, token, "pro"); // changing plan later doesn't rewrite the first
    expect(JSON.parse(store.data.get(`fun:${SUB}`)!)).toEqual({
      first: "2027-01-10",
      second: "2027-01-11",
      taste: { models_3d: "2027-01-11" },
      lock: { models_3d: "2027-01-11" },
      checkout: "2027-01-13",
      paid: "2027-01-13",
      paid_plan: "max",
    });
    // An erased account's day stamps go; its tastes stay used.
    await endPlan(store, stripe);
    expect((await adminAccount(store, cfg, post("/api/admin/account", { email: "anna@example.com", erase: true }, as(ADMIN)))).status).toBe(200);
    expect(store.data.get(`fun:${SUB}`)).toBeUndefined();
    expect(store.data.get(`taste:${SUB}:models`)).toBe(String(TASTE.modelBuilds));
  });

  it("a count that can't be written never fails the request it was counting", async () => {
    const store = new MemoryStore();
    const { token } = await signedIn(store);
    const set = store.set.bind(store);
    store.set = async (k: string, v: string) => {
      if (k.startsWith("fun:")) throw new Error("store hiccup");
      return set(k, v);
    };
    expect((await ask(store, token)).status).toBe(200);
    expect((await ok(await spend(store, token, { feature: "models_3d" }))).spent).toBe(true);
  });

  it("is for the founder only, and the command takes the two days", async () => {
    const store = new MemoryStore();
    expect((await adminAccount(store, cfg, post("/api/admin/account", { signups: true, from: "2027-01-01" }, as("wrong")))).status).toBe(403);
    expect(signupsBodyFor()).toEqual({ signups: true });
    expect(signupsBodyFor("2027-01-01", "2027-01-31")).toEqual({ signups: true, from: "2027-01-01", to: "2027-01-31" });
    expect(signupsBodyFor("2027-01-01")).toEqual({ signups: true, from: "2027-01-01" });
    expect(signupsBodyFor("January")).toBeNull();
    expect(signupsBodyFor("2027-01-01", "soon")).toBeNull();
    at(T0);
    expect(funnelRange(undefined, undefined)).toEqual({ from: "2026-12-12", to: "2027-01-10" });
    expect(funnelRange("2027-01-31", "2027-01-01")).toEqual({ from: "2027-01-01", to: "2027-01-31" }); // the wrong way round
    expect(funnelRange("nonsense", 7)).toEqual({ from: "2026-12-12", to: "2027-01-10" });
    const sent: { url: string; body: string }[] = [];
    const fetchImpl = (async (url: string, init?: RequestInit) => {
      sent.push({ url, body: String(init?.body) });
      return new Response("{}");
    }) as unknown as typeof fetch;
    expect(await run(["signups", "2027-01-01", "2027-01-31"], { ADMIN_TOKEN: ADMIN }, fetchImpl, () => undefined)).toBe(0);
    expect(sent).toEqual([{ url: "https://api.heypyxi.com/api/admin/account", body: '{"signups":true,"from":"2027-01-01","to":"2027-01-31"}' }]);
    expect(await run(["signups", "last-month"], { ADMIN_TOKEN: ADMIN }, fetchImpl, () => undefined)).toBe(2);
  });
});
