// What protects the service once strangers pay: money that comes back ends the plan, one
// computer can't start trial after trial, a device left unused is signed out, the founder can
// pause everything or refuse a bad release, and the founder is told when something needs them.
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { switchBodyFor, run } from "../admin.js";
import { adminAccount, config, signIn } from "../lib/accounts.js";
import { alert, alertUrl, crossed } from "../lib/alert.js";
import { adminSwitch, chat, configFromEnv, me, PAUSED_WORDS, switches, UPDATE_WORDS } from "../lib/beta.js";
import { checkout, webhook } from "../lib/billing.js";
import { health } from "../lib/health.js";
import { MAX_INPUT, speak, wantsSpeak, wavSeconds } from "../lib/speak.js";
import { MemoryStore } from "../lib/store.js";
import { stripeFromKey } from "../lib/stripe.js";
import { as, errorOf, FakeStripe, post, type Signer, signer, STRIPE_ENV, stripeEvent } from "./helpers.js";

const DAY = 86_400_000;
const MODEL = "anthropic/claude-haiku-5.5";
const HOOK = "https://ntfy.sh/pyxi-test-topic";
const ADMIN = "admin-secret-for-tests";
const paidCfg = configFromEnv({ ...STRIPE_ENV, ADMIN_TOKEN: ADMIN });
const alertCfg = configFromEnv({ ...STRIPE_ENV, ADMIN_TOKEN: ADMIN, ALERT_WEBHOOK_URL: HOOK, MONTHLY_CAP_USD: "10", HARD_CAP_USD: "100" });
let google: Signer;
beforeAll(async () => {
  google = await signer();
});
afterEach(() => vi.useRealTimers());

/** A fetch that answers OpenRouter with `cost`, and keeps every alert that was posted. */
function net(cost = 0.01, status = 200) {
  const alerts: { url: string; body: string; headers: Record<string, string> }[] = [];
  const fetchImpl = (async (url: string | URL, init?: RequestInit) => {
    const u = String(url);
    if (u.startsWith("https://openrouter.ai/api/v1/chat")) return new Response(JSON.stringify(status === 200 ? { usage: { cost } } : { error: { message: "no" } }), { status });
    alerts.push({ url: u, body: String(init?.body ?? ""), headers: (init?.headers ?? {}) as Record<string, string> });
    return new Response("ok");
  }) as unknown as typeof fetch;
  return { fetchImpl, alerts };
}

async function signedIn(store: MemoryStore, cfg = paidCfg, claims: Record<string, unknown> = {}, device?: string) {
  const res = await signIn(store, cfg, post("/api/auth/google", { id_token: await google.token(claims), ...(device ? { device } : {}) }), google.keys);
  expect(res.status).toBe(200);
  return ((await res.json()) as { token: string }).token;
}
const ask = (store: MemoryStore, token: string, cfg = paidCfg, fetchImpl = net().fetchImpl, headers: Record<string, string> = {}) =>
  chat(store, cfg, post("/api/v1/chat/completions", { model: MODEL }, as(token, headers)), fetchImpl);
const account = async (store: MemoryStore, token: string, cfg = paidCfg) =>
  ((await (await me(store, cfg, new Request("https://x/api/me", { headers: as(token) }))).json()) as { account: Record<string, unknown> }).account;

/** Someone on Pro, whose current period began ten days ago. */
async function payingCustomer(cfg = paidCfg) {
  const store = new MemoryStore();
  const stripe = new FakeStripe();
  const { fetchImpl, alerts } = net();
  const token = await signedIn(store, cfg);
  expect((await checkout(store, cfg, post("/api/billing/checkout", { plan: "pro" }, as(token)), stripe)).status).toBe(200);
  const cus = "cus_test1";
  const send = async (type: string, object: Record<string, unknown>) => webhook(store, cfg, await stripeEvent(type, object), stripe, fetchImpl);
  stripe.put("sub_1", cus, "active", "price_pro_m", Date.now() + 20 * DAY);
  await send("customer.subscription.created", { id: "sub_1", customer: cus });
  expect(await account(store, token, cfg)).toMatchObject({ plan: "pro", status: "active" });
  const paidAt = Math.floor((Date.now() - 10 * DAY) / 1000);
  return { store, stripe, token, send, cus, alerts, paidAt };
}

describe("money that comes back ends the plan", () => {
  it("a full refund ends the plan at once and cancels the subscription, so it is never charged again", async () => {
    const { store, stripe, token, send, cus, paidAt } = await payingCustomer();
    const res = await send("charge.refunded", { id: "ch_1", customer: cus, refunded: true, amount: 1900, amount_refunded: 1900, created: paidAt });
    expect(res.status).toBe(200);
    expect(stripe.cancelled).toEqual(["sub_1"]);
    expect(await account(store, token)).toMatchObject({ plan: "none", status: "ended", renews_at: null });
    const refused = await ask(store, token);
    expect(refused.status).toBe(402);
    expect((await errorOf(refused)).code).toBe("subscription_ended");
    // Stripe's own "subscription deleted" that follows changes nothing more, and they can buy again.
    await send("customer.subscription.deleted", { id: "sub_1", customer: cus });
    expect(await account(store, token)).toMatchObject({ plan: "none", status: "ended" });
    expect((await checkout(store, paidCfg, post("/api/billing/checkout", { plan: "starter" }, as(token)), stripe)).status).toBe(200);
  });

  it("a part refund keeps the plan: that is the founder giving something back", async () => {
    const { store, stripe, token, send, cus, paidAt } = await payingCustomer();
    await send("charge.refunded", { id: "ch_1", customer: cus, refunded: false, amount: 1900, amount_refunded: 500, created: paidAt });
    expect(stripe.cancelled).toEqual([]);
    expect(await account(store, token)).toMatchObject({ plan: "pro", status: "active" });
    expect((await ask(store, token)).status).toBe(200);
  });

  it("a late refund of a payment from an earlier period doesn't end the plan bought since", async () => {
    const { store, stripe, token, send, cus } = await payingCustomer();
    const longAgo = Math.floor((Date.now() - 200 * DAY) / 1000);
    await send("charge.refunded", { id: "ch_old", customer: cus, refunded: true, created: longAgo });
    expect(stripe.cancelled).toEqual([]);
    expect(await account(store, token)).toMatchObject({ plan: "pro", status: "active" });
  });

  it("a chargeback ends the plan too: the payment it disputes is looked up at Stripe", async () => {
    const { store, stripe, token, send, cus, paidAt } = await payingCustomer();
    stripe.charges.set("ch_2", { customer: cus, created: paidAt * 1000 });
    // The event itself names only the charge; a customer written into it is not believed.
    const res = await send("charge.dispute.created", { id: "dp_1", charge: "ch_2", customer: "cus_someone_else" });
    expect(res.status).toBe(200);
    expect(stripe.cancelled).toEqual(["sub_1"]);
    expect(await account(store, token)).toMatchObject({ plan: "none", status: "ended" });
    // A dispute over a charge Stripe doesn't know changes nothing.
    const b = await payingCustomer();
    await b.send("charge.dispute.created", { id: "dp_2", charge: "ch_unknown" });
    expect(await account(b.store, b.token)).toMatchObject({ plan: "pro", status: "active" });
  });

  it("when Stripe can't be asked, it answers 500 so Stripe sends the event again, and then it works", async () => {
    const { store, stripe, token, cus, paidAt } = await payingCustomer();
    const event = { id: "ch_1", customer: cus, refunded: true, created: paidAt };
    stripe.down = true;
    const first = await webhook(store, paidCfg, await stripeEvent("charge.refunded", event, "evt_refund_retry"), stripe);
    expect(first.status).toBe(500);
    expect(await account(store, token)).toMatchObject({ plan: "pro", status: "active" });
    stripe.down = false;
    expect((await webhook(store, paidCfg, await stripeEvent("charge.refunded", event, "evt_refund_retry"), stripe)).status).toBe(200);
    expect(await account(store, token)).toMatchObject({ plan: "none", status: "ended" });
  });

  it("a refund for someone else's customer, or for an account with no plan, changes nothing", async () => {
    const { store, stripe, token, send, paidAt } = await payingCustomer();
    await send("charge.refunded", { id: "ch_9", customer: "cus_nobody", refunded: true, created: paidAt });
    expect(stripe.cancelled).toEqual([]);
    expect(await account(store, token)).toMatchObject({ plan: "pro", status: "active" });
    // On trial, with a Stripe customer from an abandoned checkout.
    const store2 = new MemoryStore();
    const stripe2 = new FakeStripe();
    const t2 = await signedIn(store2);
    await checkout(store2, paidCfg, post("/api/billing/checkout", { plan: "pro" }, as(t2)), stripe2);
    await webhook(store2, paidCfg, await stripeEvent("charge.refunded", { id: "ch_3", customer: "cus_test1", refunded: true, created: paidAt }), stripe2);
    expect(await account(store2, t2)).toMatchObject({ plan: "trial", status: "trial" });
  });

  it("tells the founder, naming the Stripe customer and never the person", async () => {
    const { send, cus, alerts, paidAt, stripe } = await payingCustomer(alertCfg);
    await send("charge.refunded", { id: "ch_1", customer: cus, refunded: true, created: paidAt });
    expect(alerts).toHaveLength(1);
    expect(alerts[0].url).toBe(HOOK);
    expect(alerts[0].body).toContain("refunded in full");
    expect(alerts[0].body).toContain(cus);
    expect(alerts[0].body).not.toContain("anna@example.com");
    const b = await payingCustomer(alertCfg);
    b.stripe.charges.set("ch_2", { customer: b.cus, created: b.paidAt * 1000 });
    await b.send("charge.dispute.created", { id: "dp_1", charge: "ch_2" });
    expect(b.alerts[0].body).toContain("chargeback");
    expect(stripe.cancelled).toEqual(["sub_1"]);
  });

  it("asks Stripe to cancel, and to show a charge, with the key only in the Authorization header", async () => {
    const calls: { url: string; method: string; auth: string }[] = [];
    const stripe = stripeFromKey("sk_test_only", (async (url: string | URL, init?: RequestInit) => {
      calls.push({ url: String(url), method: String(init?.method), auth: (init?.headers as Record<string, string>).Authorization });
      if (String(url).includes("charges/")) return new Response(JSON.stringify({ id: "ch_1", customer: "cus_live1", created: 1800000000 }));
      return new Response(JSON.stringify({ id: "sub_1", status: "canceled" }));
    }) as unknown as typeof fetch);
    await stripe.cancelSubscription("sub_1");
    expect(await stripe.getCharge("ch_1")).toEqual({ customer: "cus_live1", created: 1800000000000 });
    expect(calls.map((c) => `${c.method} ${c.url}`)).toEqual(["DELETE https://api.stripe.com/v1/subscriptions/sub_1", "GET https://api.stripe.com/v1/charges/ch_1"]);
    expect(calls.every((c) => c.auth === "Bearer sk_test_only" && !c.url.includes("sk_"))).toBe(true);
    // An id that isn't Stripe's shape never reaches Stripe.
    await stripe.cancelSubscription("../customers/cus_1");
    expect(await stripe.getCharge("ch_1/../../x")).toBeNull();
    expect(calls).toHaveLength(2);
  });
});

describe("one computer, a few trials", () => {
  const PC = "ab".repeat(32);
  const person = (n: number) => ({ sub: `10800000000000000000${n}`, email: `person${n}@example.com` });

  it("the third new account on the same computer gets no trial, and is told why", async () => {
    const store = new MemoryStore();
    const one = await signedIn(store, paidCfg, person(1), PC);
    const two = await signedIn(store, paidCfg, person(2), PC);
    const three = await signedIn(store, paidCfg, person(3), PC);
    expect(await account(store, one)).toMatchObject({ plan: "trial", status: "trial" });
    expect(await account(store, two)).toMatchObject({ plan: "trial", status: "trial" });
    expect(await account(store, three)).toMatchObject({ plan: "none", status: "ended" });
    const res = await ask(store, three);
    expect(res.status).toBe(402);
    expect(await errorOf(res)).toEqual({ code: "trial_ended", message: "This computer has already had its free trials. Choose a plan to keep going." });
    // They can still pay, and the first two are untouched.
    expect((await checkout(store, paidCfg, post("/api/billing/checkout", { plan: "starter" }, as(three)), new FakeStripe())).status).toBe(200);
    expect((await ask(store, one)).status).toBe(200);
  });

  it("signing in again, on this computer or another, never counts as a new trial", async () => {
    const store = new MemoryStore();
    for (let i = 0; i < 5; i++) await signedIn(store, paidCfg, person(1), PC);
    await signedIn(store, paidCfg, person(2), PC);
    const again = await signedIn(store, paidCfg, person(2), "cd".repeat(32));
    expect(await account(store, again)).toMatchObject({ plan: "trial", status: "trial" });
    expect(store.data.get(`dev:${PC}`)).toBe("2");
  });

  it("an app that sends no computer id, or a malformed one, signs in as before", async () => {
    const store = new MemoryStore();
    for (let n = 1; n <= 4; n++) expect(await account(store, await signedIn(store, paidCfg, person(n)))).toMatchObject({ status: "trial" });
    expect(await account(store, await signedIn(store, paidCfg, person(5), "not hex; DROP"))).toMatchObject({ status: "trial" });
    expect([...store.data.keys()].filter((k) => k.startsWith("dev:"))).toEqual([]);
  });

  it("keeps only a count for the computer, and the founder can still let someone in", async () => {
    const store = new MemoryStore();
    for (let n = 1; n <= 3; n++) await signedIn(store, paidCfg, person(n), PC);
    expect(store.data.get(`dev:${PC}`)).toBe("3");
    const res = await adminAccount(store, paidCfg, post("/api/admin/account", { email: "person3@example.com", extend_trial_days: 7 }, as(ADMIN)));
    expect(res.status).toBe(200);
    const token = await signedIn(store, paidCfg, person(3), PC);
    expect(await account(store, token)).toMatchObject({ plan: "trial", status: "trial" });
    expect((await ask(store, token)).status).toBe(200);
  });
});

describe("a device left unused is signed out", () => {
  it("works while it is used, and stops after 90 days of nothing", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(Date.UTC(2027, 0, 1));
    const store = new MemoryStore();
    const stripe = new FakeStripe();
    const token = await signedIn(store);
    await checkout(store, paidCfg, post("/api/billing/checkout", { plan: "pro" }, as(token)), stripe);
    stripe.put("sub_1", "cus_test1", "active", "price_pro_m", Date.UTC(2029, 0, 1));
    await webhook(store, paidCfg, await stripeEvent("customer.subscription.created", { id: "sub_1", customer: "cus_test1" }), stripe);
    // Used every 60 days for a year: still signed in.
    for (let i = 1; i <= 6; i++) {
      vi.setSystemTime(Date.UTC(2027, 0, 1) + i * 60 * DAY);
      expect((await ask(store, token)).status).toBe(200);
    }
    // Then nothing for 91 days.
    vi.setSystemTime(Date.UTC(2027, 0, 1) + 360 * DAY + 91 * DAY);
    const res = await ask(store, token);
    expect(res.status).toBe(401);
    expect((await errorOf(res)).code).toBe("not_signed_in");
    expect([...store.data.keys()].filter((k) => k.startsWith("tok:"))).toEqual([]);
    // Signing in again is all it takes.
    expect((await ask(store, await signedIn(store))).status).toBe(200);
  });

  it("a device signed in before this rule existed is given a fresh 90 days, not signed out", async () => {
    const store = new MemoryStore();
    const token = await signedIn(store);
    const key = [...store.data.keys()].find((k) => k.startsWith("tok:"))!;
    store.data.set(key, JSON.stringify({ acct: "108000000000000000001", created: Date.now() - 400 * DAY }));
    expect((await ask(store, token)).status).toBe(200);
    expect(JSON.parse(store.data.get(key)!).seen).toBeGreaterThan(Date.now() - 5000);
  });
});

describe("the founder's switches", () => {
  const flip = (store: MemoryStore, body: unknown, token = ADMIN) => adminSwitch(store, paidCfg, post("/api/admin/switch", body, as(token)));

  it("needs the admin token, and doesn't exist without one set", async () => {
    const store = new MemoryStore();
    expect((await flip(store, { pause: true }, "wrong")).status).toBe(403);
    expect((await adminSwitch(store, configFromEnv(STRIPE_ENV), post("/api/admin/switch", { pause: true }, as(ADMIN)))).status).toBe(404);
    expect(await switches(store)).toEqual({ paused: "", blocked: [] });
  });

  it("pause stops every reply with a plain sentence, and resume starts them again", async () => {
    const store = new MemoryStore();
    const token = await signedIn(store);
    expect((await ask(store, token)).status).toBe(200);
    expect(await (await flip(store, { pause: true })).json()).toEqual({ ok: true, paused: PAUSED_WORDS, blocked_versions: [] });
    const { fetchImpl, alerts } = net();
    const res = await ask(store, token, paidCfg, fetchImpl);
    expect(res.status).toBe(503);
    expect(await errorOf(res)).toEqual({ code: "paused", message: PAUSED_WORDS });
    expect(alerts).toEqual([]);
    expect(((await config(paidCfg, await switches(store)).json()) as { paused: string }).paused).toBe(PAUSED_WORDS);
    await flip(store, { pause: "Back at three o'clock." });
    expect((await errorOf(await ask(store, token))).message).toBe("Back at three o'clock.");
    await flip(store, { pause: false });
    expect((await ask(store, token)).status).toBe(200);
    expect((await flip(store, { pause: 5 })).status).toBe(400);
  });

  it("a blocked version is refused and told to update; every other version carries on", async () => {
    const store = new MemoryStore();
    const token = await signedIn(store);
    expect(await (await flip(store, { block_version: "v0.1.23" })).json()).toEqual({ ok: true, paused: false, blocked_versions: ["0.1.23"] });
    const res = await ask(store, token, paidCfg, net().fetchImpl, { "X-Pyxi-Version": "0.1.23" });
    expect(res.status).toBe(426);
    expect(await errorOf(res)).toEqual({ code: "update_needed", message: UPDATE_WORDS });
    expect((await ask(store, token, paidCfg, net().fetchImpl, { "X-Pyxi-Version": "0.1.24" })).status).toBe(200);
    expect((await ask(store, token)).status).toBe(200); // an older app that sends no version
    expect(((await config(paidCfg, await switches(store)).json()) as { blocked_versions: string[] }).blocked_versions).toEqual(["0.1.23"]);
    await flip(store, { unblock_version: "0.1.23" });
    expect((await ask(store, token, paidCfg, net().fetchImpl, { "X-Pyxi-Version": "0.1.23" })).status).toBe(200);
    expect((await flip(store, { block_version: "latest" })).status).toBe(400);
  });

  it("an early build (0.1.25-beta.1) can be blocked on its own: it and its release are different versions", async () => {
    const store = new MemoryStore();
    const token = await signedIn(store);
    const from = (version: string) => ask(store, token, paidCfg, net().fetchImpl, { "X-Pyxi-Version": version });
    // Blocking the early build stops it, and nothing else: not its release, not the next early build.
    expect(await (await flip(store, { block_version: "v0.1.25-beta.1" })).json()).toEqual({ ok: true, paused: false, blocked_versions: ["0.1.25-beta.1"] });
    expect((await from("0.1.25-beta.1")).status).toBe(426);
    expect((await from("v0.1.25-beta.1")).status).toBe(426);
    for (const other of ["0.1.25", "0.1.25-beta.2", "0.1.25-beta.10", "0.1.24"]) expect((await from(other)).status, other).toBe(200);
    expect((await switches(store)).blocked).toEqual(["0.1.25-beta.1"]);
    // The other way round: blocking the release leaves its early builds alone.
    await flip(store, { unblock_version: "0.1.25-beta.1" });
    expect(await (await flip(store, { block_version: "0.1.25" })).json()).toMatchObject({ blocked_versions: ["0.1.25"] });
    expect((await from("0.1.25")).status).toBe(426);
    expect((await from("0.1.25-beta.1")).status).toBe(200);
    // Both at once, and each comes off on its own.
    await flip(store, { block_version: "0.1.25-beta.1" });
    expect((await switches(store)).blocked).toEqual(["0.1.25", "0.1.25-beta.1"]);
    await flip(store, { unblock_version: "0.1.25" });
    expect((await switches(store)).blocked).toEqual(["0.1.25-beta.1"]);
    // Only that one shape of suffix is a version.
    for (const bad of ["0.1.25-beta", "0.1.25-beta.", "0.1.25-rc.1", "0.1.25-beta.1.2", "0.1.25-beta.12345", "0.1.25 -beta.1", "0.1-beta.1"])
      expect((await flip(store, { block_version: bad })).status, bad).toBe(400);
    // The founder's command takes the same form.
    expect(switchBodyFor("block-version", "0.1.25-beta.1")).toEqual({ block_version: "0.1.25-beta.1" });
    expect(switchBodyFor("unblock-version", "v0.1.25-beta.1")).toEqual({ unblock_version: "v0.1.25-beta.1" });
    for (const bad of ["0.1.25-beta", "0.1.25-rc.1", "0.1.25-beta.1.2"]) expect(switchBodyFor("block-version", bad)).toBeNull();
  });

  it("the admin command sends the right body to the right route", async () => {
    expect(switchBodyFor("switches")).toEqual({});
    expect(switchBodyFor("pause")).toEqual({ pause: true });
    expect(switchBodyFor("pause", "Back soon.")).toEqual({ pause: "Back soon." });
    expect(switchBodyFor("resume")).toEqual({ pause: false });
    expect(switchBodyFor("block-version", "0.1.23")).toEqual({ block_version: "0.1.23" });
    expect(switchBodyFor("unblock-version", "0.1.23")).toEqual({ unblock_version: "0.1.23" });
    expect(switchBodyFor("block-version", "everything")).toBeNull();
    const seen: { url: string; body: string }[] = [];
    const fake = (async (url: string | URL, init?: RequestInit) => {
      seen.push({ url: String(url), body: String(init?.body) });
      return new Response("{}");
    }) as unknown as typeof fetch;
    expect(await run(["pause", "Back", "soon."], { ADMIN_TOKEN: ADMIN }, fake, () => undefined)).toBe(0);
    expect(await run(["account", "anna@example.com"], { ADMIN_TOKEN: ADMIN }, fake, () => undefined)).toBe(0);
    expect(seen[0]).toEqual({ url: "https://api.heypyxi.com/api/admin/switch", body: JSON.stringify({ pause: "Back soon." }) });
    expect(seen[1].url).toBe("https://api.heypyxi.com/api/admin/account");
  });
});

describe("telling the founder", () => {
  it("sends nothing without an address, only to https, and once per kind in its window", async () => {
    expect(alertUrl("http://example.com/hook")).toBe("");
    expect(alertUrl("javascript:alert(1)")).toBe("");
    expect(alertUrl(undefined)).toBe("");
    expect(alertUrl(` ${HOOK} `)).toBe(HOOK);
    const store = new MemoryStore();
    const { fetchImpl, alerts } = net();
    expect(await alert(store, "", "x", "hello", 60, fetchImpl)).toBe(false);
    expect(await alert(store, HOOK, "x", "hello", 60, fetchImpl)).toBe(true);
    expect(await alert(store, HOOK, "x", "hello again", 60, fetchImpl)).toBe(false);
    expect(alerts).toHaveLength(1);
    expect(alerts[0].body).toBe("Pyxi: hello"); // ntfy takes plain text
    await alert(store, "https://discord.com/api/webhooks/1/abc", "y", "hello", 60, fetchImpl);
    expect(JSON.parse(alerts[1].body)).toEqual({ content: "Pyxi: hello", text: "Pyxi: hello" });
    // A webhook that is down never breaks the request that tried to use it.
    const broken = (async () => {
      throw new Error("down");
    }) as unknown as typeof fetch;
    expect(await alert(store, HOOK, "z", "hello", 60, broken)).toBe(false);
  });

  it("knows which marks a rise in spend has crossed", () => {
    expect(crossed(4.9, 5.1, 10)).toEqual([50]);
    expect(crossed(5.1, 5.2, 10)).toEqual([]);
    expect(crossed(4, 10, 10)).toEqual([50, 80, 100]);
    expect(crossed(1, 2, 0)).toEqual([]);
  });

  it("says so as the month's cost passes half, most and all of a cap", async () => {
    const store = new MemoryStore();
    const token = await signedIn(store, alertCfg);
    await adminAccount(store, alertCfg, post("/api/admin/account", { email: "anna@example.com", allowance_usd: 50 }, as(ADMIN)));
    const { fetchImpl, alerts } = net(3);
    await ask(store, token, alertCfg, fetchImpl); // $3 of the $10 free cap
    expect(alerts).toEqual([]);
    await ask(store, token, alertCfg, fetchImpl); // $6: past half
    expect(alerts).toHaveLength(1);
    expect(alerts[0].body).toContain("50% of the cap on free use");
    await ask(store, token, alertCfg, fetchImpl); // $9: past 80%
    await ask(store, token, alertCfg, fetchImpl); // $12: the cap
    expect(alerts.map((a) => a.body).join("|")).toContain("has reached the cap on free use ($10)");
    expect(alerts).toHaveLength(3);
    expect((await errorOf(await ask(store, token, alertCfg, fetchImpl))).code).toBe("busy_this_month");
  });

  it("says so at once when OpenRouter refuses the server's key, and not again for an hour", async () => {
    const store = new MemoryStore();
    const token = await signedIn(store, alertCfg);
    const { fetchImpl, alerts } = net(0, 402);
    expect((await ask(store, token, alertCfg, fetchImpl)).status).toBe(402);
    await ask(store, token, alertCfg, fetchImpl);
    expect(alerts).toHaveLength(1);
    expect(alerts[0].body).toContain("OpenRouter refused the server's key (402)");
    expect(alerts[0].body).not.toContain("sk-or");
  });
});

describe("GET /api/health", () => {
  const get = () => new Request("https://api.example.com/api/health");
  const credit = (left: unknown, status = 200) => {
    const alerts: string[] = [];
    const fetchImpl = (async (url: string | URL, init?: RequestInit) => {
      if (String(url) === "https://openrouter.ai/api/v1/key") return new Response(JSON.stringify({ data: { limit_remaining: left } }), { status });
      alerts.push(String(init?.body));
      return new Response("ok");
    }) as unknown as typeof fetch;
    return { fetchImpl, alerts };
  };

  it("answers 200 when the server can do its job, and shows no setting", async () => {
    const res = await health(new MemoryStore(), alertCfg, get(), credit(40).fetchImpl);
    expect(res.status).toBe(200);
    expect(await res.text()).toBe('{"ok":true}');
  });

  it("answers 503 and names what is missing", async () => {
    const res = await health(new MemoryStore(), configFromEnv({}), get(), credit(40).fetchImpl);
    expect(res.status).toBe(503);
    expect(await res.json()).toEqual({ ok: false, problems: ["model_key", "sign_in"] });
    const broken = new MemoryStore();
    broken.set = async () => {
      throw new Error("down");
    };
    expect(await (await health(broken, alertCfg, get(), credit(40).fetchImpl)).json()).toEqual({ ok: false, problems: ["store"] });
  });

  it("warns the founder when the model key is running low, once, and is down when it is empty", async () => {
    const store = new MemoryStore();
    const low = credit(3.5);
    expect((await health(store, alertCfg, get(), low.fetchImpl)).status).toBe(200);
    await health(store, alertCfg, get(), low.fetchImpl); // inside the 15 minutes: OpenRouter isn't asked again
    expect(low.alerts).toHaveLength(1);
    expect(low.alerts[0]).toContain("$3.50 left");
    const out = credit(0);
    const res = await health(new MemoryStore(), alertCfg, get(), out.fetchImpl);
    expect(res.status).toBe(503);
    expect(await res.json()).toEqual({ ok: false, problems: ["model_credit"] });
    expect(out.alerts[0]).toContain("no credit left");
    // A key with no limit set (OpenRouter says null), or OpenRouter out of reach, is not a problem.
    expect((await health(new MemoryStore(), alertCfg, get(), credit(null).fetchImpl)).status).toBe(200);
    expect((await health(new MemoryStore(), alertCfg, get(), credit(1, 500).fetchImpl)).status).toBe(200);
  });
});

describe("two routes share a function with another (Vercel's free plan allows twelve)", () => {
  it("there are no more than twelve function files", async () => {
    const { readdirSync, statSync } = await import("node:fs");
    const { join } = await import("node:path");
    const walk = (dir: string): string[] => readdirSync(dir).flatMap((f) => (statSync(join(dir, f)).isDirectory() ? walk(join(dir, f)) : [join(dir, f)]));
    const files = walk(join(import.meta.dirname, "..", "api")).filter((f) => f.endsWith(".ts"));
    expect(files.length).toBeLessThanOrEqual(12);
  });

  it("knows a request for health or for the switches by its path, or by the mark the rewrite adds", async () => {
    const { wantsHealth } = await import("../api/config.js");
    const { wantsSwitch } = await import("../api/admin/revoke.js");
    const get = (path: string) => new Request(`https://api.example.com${path}`);
    expect(wantsHealth(get("/api/health"))).toBe(true);
    expect(wantsHealth(get("/api/config?health=1"))).toBe(true);
    expect(wantsHealth(get("/api/config"))).toBe(false);
    expect(wantsHealth(undefined)).toBe(false);
    expect(wantsSwitch(get("/api/admin/switch"))).toBe(true);
    expect(wantsSwitch(get("/api/admin/revoke?switch=1"))).toBe(true);
    expect(wantsSwitch(get("/api/admin/revoke"))).toBe(false);
    const { readFileSync } = await import("node:fs");
    const { join } = await import("node:path");
    const rewrites = JSON.parse(readFileSync(join(import.meta.dirname, "..", "vercel.json"), "utf-8")).rewrites;
    expect(rewrites).toEqual([
      { source: "/api/health", destination: "/api/config?health=1" },
      { source: "/api/admin/switch", destination: "/api/admin/revoke?switch=1" },
      { source: "/api/v1/audio/speech", destination: "/api/v1/chat/completions?speak=1" },
      { source: "/api/taste", destination: "/api/me?taste=1" },
    ]);
    expect(wantsSpeak(post("/api/v1/audio/speech", {}))).toBe(true);
    expect(wantsSpeak(post("/api/v1/chat/completions?speak=1", {}))).toBe(true);
    expect(wantsSpeak(post("/api/v1/chat/completions", {}))).toBe(false);
  });
});

describe("who has signed up", () => {
  it("lists the accounts for the founder: totals, where they stand, and the newest first", async () => {
    const store = new MemoryStore();
    await signedIn(store, paidCfg, { sub: "108000000000000000011", email: "first@example.com" });
    await signedIn(store, paidCfg, { sub: "108000000000000000012", email: "second@example.com" });
    const res = await adminAccount(store, paidCfg, post("/api/admin/account", { signups: true }, as(ADMIN)));
    expect(res.status).toBe(200);
    const body = (await res.json()) as { accounts: number; today: number; last_7_days: number; where_they_stand: Record<string, number>; newest: { email: string; plan: string; status: string }[] };
    expect(body).toMatchObject({ accounts: 2, today: 2, last_7_days: 2, where_they_stand: { "on trial": 2 } });
    expect(body.newest.map((n) => n.email).sort()).toEqual(["first@example.com", "second@example.com"]);
    expect(body.newest[0]).toMatchObject({ plan: "trial", status: "trial" });
    // Only with the admin token.
    expect((await adminAccount(store, paidCfg, post("/api/admin/account", { signups: true }, as("wrong")))).status).toBe(403);
  });

  it("tells the founder that someone new signed up, once, and never who", async () => {
    const store = new MemoryStore();
    const sent: string[] = [];
    vi.stubGlobal("fetch", async (_url: string, init?: RequestInit) => {
      sent.push(String(init?.body));
      return new Response("ok");
    });
    await signedIn(store, alertCfg, { sub: "108000000000000000021", email: "new@example.com" });
    await signedIn(store, alertCfg, { sub: "108000000000000000021", email: "new@example.com" }); // signing in again
    vi.unstubAllGlobals();
    expect(sent).toEqual(["Pyxi: someone new signed up."]);
  });
});

describe("the cloud voice", () => {
  /** Two seconds of silence as a WAV (24 kHz, 16 bit, mono), the shape the speech model sends. */
  function wav(seconds = 2): Uint8Array {
    const rate = 24000;
    const data = new Uint8Array(44 + Math.round(seconds * rate * 2));
    const view = new DataView(data.buffer);
    data.set([82, 73, 70, 70], 0); // RIFF
    view.setUint32(4, data.length - 8, true);
    data.set([87, 65, 86, 69, 102, 109, 116, 32], 8); // WAVEfmt
    view.setUint32(16, 16, true);
    view.setUint16(20, 1, true);
    view.setUint16(22, 1, true);
    view.setUint32(24, rate, true);
    view.setUint32(28, rate * 2, true);
    view.setUint16(32, 2, true);
    view.setUint16(34, 16, true);
    data.set([100, 97, 116, 97], 36); // data
    view.setUint32(40, data.length - 44, true);
    return data;
  }
  /** A fetch that plays OpenRouter's speech endpoint and keeps what it was asked. */
  function voiceNet(status = 200) {
    const asked: { url: string; headers: Record<string, string>; body: Record<string, unknown> }[] = [];
    const fetchImpl = (async (url: string | URL, init?: RequestInit) => {
      asked.push({ url: String(url), headers: (init?.headers ?? {}) as Record<string, string>, body: JSON.parse(String(init?.body ?? "{}")) as Record<string, unknown> });
      return status === 200 ? new Response(wav(2).buffer as ArrayBuffer, { headers: { "Content-Type": "audio/wav" } }) : new Response(JSON.stringify({ error: { message: "no" } }), { status });
    }) as unknown as typeof fetch;
    return { fetchImpl, asked };
  }
  const say = (store: MemoryStore, token: string, body: unknown, fetchImpl: typeof fetch, cfg = paidCfg) =>
    speak(store, cfg, post("/api/v1/audio/speech", body, as(token)), fetchImpl);
  const LINE = { input: "July had the lowest revenue.", voice: "Achird" };

  it("measures a WAV by its own header", () => {
    expect(wavSeconds(wav(2))).toBeCloseTo(2, 5);
    expect(wavSeconds(new Uint8Array(10))).toBe(0);
    expect(wavSeconds(new TextEncoder().encode("{\"error\": \"this is not audio, it is forty-four bytes of JSON\"}"))).toBe(0);
  });

  it("speaks a line for someone signed in, with the server's key, and counts what it cost", async () => {
    const store = new MemoryStore();
    const token = await signedIn(store);
    const { fetchImpl, asked } = voiceNet();
    const res = await say(store, token, { ...LINE, instructions: "Say it warmly." }, fetchImpl);
    expect(res.status).toBe(200);
    expect(res.headers.get("Content-Type")).toBe("audio/wav");
    expect(wavSeconds(new Uint8Array(await res.arrayBuffer()))).toBeCloseTo(2, 5);
    expect(asked).toHaveLength(1);
    expect(asked[0].url).toBe("https://openrouter.ai/api/v1/audio/speech");
    expect(asked[0].headers.Authorization).toBe("Bearer sk-or-test"); // the founder's key, never the device's token
    expect(asked[0].body).toEqual({ model: "google/gemini-3.8-flash-lite-tts", input: LINE.input, voice: "Achird", response_format: "wav", provider: { data_collection: "deny", zdr: true }, instructions: "Say it warmly." });
    // two seconds of audio and 28 characters, at the configured rates, off the allowance
    const used = ((await account(store, token)).allowance as { used_usd: number }).used_usd;
    expect(used).toBeCloseTo(2 * paidCfg.voiceUsdPerSecond + (28 / 1000) * paidCfg.voiceUsdPer1kChars, 8);
  });

  it("is for people who are signed in, and stops with everything else", async () => {
    const store = new MemoryStore();
    const { fetchImpl, asked } = voiceNet();
    expect((await say(store, "pyxi_nobody", LINE, fetchImpl)).status).toBe(401);
    const token = await signedIn(store);
    await adminSwitch(store, paidCfg, post("/api/admin/switch", { pause: true }, as(ADMIN)));
    const paused = await say(store, token, LINE, fetchImpl);
    expect(paused.status).toBe(503);
    expect(await errorOf(paused)).toMatchObject({ code: "paused" });
    expect(asked).toHaveLength(0); // nothing reached the speech model
  });

  it("refuses what isn't one line in one of its own voices", async () => {
    const store = new MemoryStore();
    const token = await signedIn(store);
    const { fetchImpl, asked } = voiceNet();
    for (const bad of [{ voice: "Achird" }, { input: "   ", voice: "Achird" }, { input: "x".repeat(MAX_INPUT + 1), voice: "Achird" }, { input: "Hello.", voice: "alloy" }, { input: "Hello." }, "not json"]) {
      const res = await say(store, token, bad, fetchImpl);
      expect(res.status).toBe(400);
      expect(await errorOf(res)).toMatchObject({ code: "bad_voice_request" });
    }
    expect(asked).toHaveLength(0);
  });

  it("says so when the speech model fails, and counts nothing", async () => {
    const store = new MemoryStore();
    const token = await signedIn(store);
    const res = await say(store, token, LINE, voiceNet(500).fetchImpl);
    expect(res.status).toBe(502);
    expect(await errorOf(res)).toMatchObject({ code: "voice_failed" });
    expect(((await account(store, token)).allowance as { used_usd: number }).used_usd).toBe(0);
  });

  it("can be switched off, and holds one device to a number of lines a minute", async () => {
    const off = configFromEnv({ ...STRIPE_ENV, VOICE_MODEL: "" });
    const store = new MemoryStore();
    const token = await signedIn(store, off);
    const res = await say(store, token, LINE, voiceNet().fetchImpl, off);
    expect(res.status).toBe(503);
    expect(await errorOf(res)).toMatchObject({ code: "voice_off" });
    expect(((await config(off).json()) as { cloud_voice: boolean }).cloud_voice).toBe(false);
    expect(((await config(paidCfg).json()) as { cloud_voice: boolean }).cloud_voice).toBe(true);

    const few = configFromEnv({ ...STRIPE_ENV, SPEAK_PER_MINUTE: "2" });
    const store2 = new MemoryStore();
    const token2 = await signedIn(store2, few);
    const { fetchImpl } = voiceNet();
    expect((await say(store2, token2, LINE, fetchImpl, few)).status).toBe(200);
    expect((await say(store2, token2, LINE, fetchImpl, few)).status).toBe(200);
    const third = await say(store2, token2, LINE, fetchImpl, few);
    expect(third.status).toBe(429);
    // spoken lines have their own count: a chat call still goes through
    expect((await ask(store2, token2, few)).status).toBe(200);
  });
});

describe("nothing sent is used to train a model", () => {
  /** A fetch that keeps the body of every chat request sent to OpenRouter. */
  function bodies() {
    const sent: Record<string, unknown>[] = [];
    const fetchImpl = (async (url: string | URL, init?: RequestInit) => {
      if (String(url).startsWith("https://openrouter.ai/api/v1/chat")) sent.push(JSON.parse(String(init?.body)));
      return new Response(JSON.stringify({ usage: { cost: 0.001 } }));
    }) as unknown as typeof fetch;
    return { fetchImpl, sent };
  }
  const send = (store: MemoryStore, token: string, body: Record<string, unknown>, fetchImpl: typeof fetch) =>
    chat(store, paidCfg, post("/api/v1/chat/completions", { model: MODEL, ...body }, as(token)), fetchImpl);

  it("asks OpenRouter for providers that don't keep or train on data, on every request", async () => {
    const store = new MemoryStore();
    const token = await signedIn(store);
    const { fetchImpl, sent } = bodies();
    expect((await send(store, token, {}, fetchImpl)).status).toBe(200);
    expect(sent[0].provider).toEqual({ data_collection: "deny", zdr: true });
  });

  it("keeps any other routing the app asked for, and a request can't switch the rule off", async () => {
    const store = new MemoryStore();
    const token = await signedIn(store);
    const { fetchImpl, sent } = bodies();
    await send(store, token, { provider: { sort: "latency", data_collection: "allow", zdr: false } }, fetchImpl);
    await send(store, token, { provider: "anything" }, fetchImpl);
    expect(sent[0].provider).toEqual({ sort: "latency", data_collection: "deny", zdr: true });
    expect(sent[1].provider).toEqual({ data_collection: "deny", zdr: true });
  });
});
