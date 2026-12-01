// What a plan may use. Everyone gets the heart of Pyxi: asking about the screen, being shown
// where to click, spoken answers with cards, teammates working in the background. Four things
// come with Pro and Max only: Google's voices, 3D models, routines, and integrations beyond
// Google. The trial and Starter get one taste of each, once per account, then it locks.
//
// A taste is counted here, on the server, against the account: a new device, a fresh install,
// a longer trial or a plan that came and went never bring one back.
// What is kept is listed in cloud/README.md; test/tastes.test.ts proves the rules.

import { type AccountRecord, accountGate, standing } from "./accounts.js";
import type { Config, Who } from "./beta.js";
import type { Store } from "./store.js";
import { json, sha256 } from "./util.js";

export const FEATURES = ["cloud_voice", "models_3d", "routines", "integrations"] as const;
export type Feature = (typeof FEATURES)[number];

/** How big each taste is. */
export const TASTE = {
  /** Spoken lines in Google's voices. */
  voiceLines: 15,
  /** 3D models built. */
  modelBuilds: 1,
  /** Runs of the one routine. */
  routineRuns: 3,
  /** Hours the one integration beyond Google stays connected, from its first use. */
  integrationHours: 48,
} as const;
const HOUR_MS = 3_600_000;

export type Access =
  | { access: "yes" }
  | {
      access: "taste";
      /** What is left of the taste, in `unit`. */
      left: number;
      of: number;
      unit: "lines" | "builds" | "runs" | "hours";
      /** Routines and integrations: the taste is one routine, one connection. True once the
       * account has chosen which. */
      bound?: boolean;
      /** Integrations: when the 48 hours are up (null until the first use starts them). */
      ends_at?: string | null;
    }
  | {
      access: "no";
      /** "taste_used": the taste is gone, a plan with the feature opens it. "no_plan": the
       * trial or plan is over, so nothing runs. */
      why: "taste_used" | "no_plan";
      /** The sentence to show. */
      message: string;
    };
export type Features = Record<Feature, Access>;

/** What an account has used of its tastes, ever. */
export interface TastesUsed {
  voice: number;
  models: number;
  runs: number;
  /** True once a routine has been chosen for the taste. */
  routine: boolean;
  /** When the one integration was first used (ms); 0 if never. */
  integration: number;
}
export const NOTHING_USED: TastesUsed = { voice: 0, models: 0, runs: 0, routine: false, integration: 0 };

/** The sentences a person reads when a taste is gone, exactly as the app shows them. */
export const LOCKED: Record<Feature, string> = {
  cloud_voice: "You've heard your 15 lines in Google's voices. They come with Pro and Max. Pyxi is using the voice on this PC for now.",
  models_3d: "You've built your free 3D model. More come with Pro and Max.",
  routines: "Your routine has had its three free runs. Routines come with Pro and Max.",
  integrations: "Your 48 hours with this connection are up. Connections beyond Google come with Pro and Max.",
};
/** A second routine or a second integration, while the taste is for the first. */
export const ONE_ONLY: Record<"routines" | "integrations", string> = {
  routines: "Your plan includes one routine to try. More come with Pro and Max.",
  integrations: "Your plan includes one connection beyond Google to try. More come with Pro and Max.",
};
const NO_PLAN = "Choose a plan to carry on.";

/** Where someone stands: standing() of their account, or null for an invite-code tester (no
 * account). */
export type Where = { plan: "trial" | "starter" | "pro" | "max" | "none"; status: "trial" | "active" | "past_due" | "ended"; stop: string } | null;

/** The whole rule, as one pure function: for each paid feature, "yes", "taste" (and how much
 * is left) or "no".
 *
 *   Pro, Max                       yes to everything
 *   trial, Starter                 a taste of each, while any of it is left; then no
 *   payment failed, in its grace   what the plan gave: nothing is taken away while Pyxi still works
 *   payment failed, grace over     no (Pyxi itself is stopped until the card is fixed)
 *   trial over, plan ended         no (Pyxi itself is stopped until a plan is chosen)
 *   invite-code tester             yes: a tester the founder let in by hand has no account to
 *                                  count against and no plan to move up to
 */
export function entitlements(where: Where, used: TastesUsed = NOTHING_USED, now = Date.now()): Features {
  const all = (a: Access) => Object.fromEntries(FEATURES.map((f) => [f, a])) as Features;
  if (!where) return all({ access: "yes" });
  if (where.stop || where.plan === "none") return all({ access: "no", why: "no_plan", message: NO_PLAN });
  if (where.plan === "pro" || where.plan === "max") return all({ access: "yes" });
  const gone = (f: Feature): Access => ({ access: "no", why: "taste_used", message: LOCKED[f] });
  const count = (f: Feature, usedUp: number, of: number, unit: "lines" | "builds" | "runs", bound?: boolean): Access =>
    usedUp >= of ? gone(f) : { access: "taste", left: of - Math.max(0, usedUp), of, unit, ...(bound === undefined ? {} : { bound }) };
  const ends = used.integration ? used.integration + TASTE.integrationHours * HOUR_MS : 0;
  return {
    cloud_voice: count("cloud_voice", used.voice, TASTE.voiceLines, "lines"),
    models_3d: count("models_3d", used.models, TASTE.modelBuilds, "builds"),
    routines: count("routines", used.runs, TASTE.routineRuns, "runs", used.routine),
    integrations: !ends
      ? { access: "taste", left: TASTE.integrationHours, of: TASTE.integrationHours, unit: "hours", bound: false, ends_at: null }
      : now >= ends
        ? gone("integrations")
        : { access: "taste", left: Math.ceil((ends - now) / HOUR_MS), of: TASTE.integrationHours, unit: "hours", bound: true, ends_at: new Date(ends).toISOString() },
  };
}

// Where the tastes are kept, per account (the Google account id, as everything else is):
//   taste:<id>:voice        how many lines were spoken in Google's voices (a count)
//   taste:<id>:models       how many 3D models were built (a count)
//   taste:<id>:runs         how many times the routine ran (a count)
//   taste:<id>:routine      which routine the taste is for (a short hash of the app's own id for it)
//   taste:<id>:integration  which integration, the same way, and when it was first used
//   taste:<id>:id:<hash>    that this spend was already counted (so a retry isn't counted twice)
const key = (sub: string, what: string) => `taste:${sub}:${what}`;
const short = async (text: string) => (await sha256(text)).slice(0, 16);

interface Bound {
  item: string;
  at: number;
}
const boundOf = (raw: string | null): Bound | null => {
  try {
    const b = raw ? (JSON.parse(raw) as Bound) : null;
    return b && typeof b.item === "string" ? { item: b.item, at: Number(b.at) || 0 } : null;
  } catch {
    return null;
  }
};

export async function tastesUsed(store: Store, sub: string): Promise<TastesUsed> {
  const [voice, models, runs, routine, integration] = await Promise.all(
    ["voice", "models", "runs", "routine", "integration"].map((w) => store.get(key(sub, w))),
  );
  return {
    voice: Math.max(0, Number(voice ?? 0)),
    models: Math.max(0, Number(models ?? 0)),
    runs: Math.max(0, Number(runs ?? 0)),
    routine: boundOf(routine) !== null,
    integration: boundOf(integration)?.at ?? 0,
  };
}

/** The features of an account right now. Someone on Pro or Max, or with nothing running, needs
 * no look at the store. */
export async function featuresOf(store: Store, cfg: Config, acct: AccountRecord | null | undefined, now = Date.now()): Promise<Features> {
  if (!acct) return entitlements(null);
  const where = standing(acct, cfg, now);
  const tasting = !where.stop && (where.plan === "trial" || where.plan === "starter");
  return entitlements(where, tasting ? await tastesUsed(store, acct.sub) : NOTHING_USED, now);
}

/** The refusal for a taste that is gone: the contract's error shape, and the features as they
 * now stand so the app need not ask again. */
function locked(code: string, feature: Feature, message: string, features: Features): Response {
  return json({ error: { code, message, feature }, features }, 402);
}

/** Take one from a count if any is left: the new count, or 0 when none was left. Two requests
 * at once can never both take the last one: the count is raised first and put back if it
 * went over. */
async function takeOne(store: Store, k: string, of: number): Promise<number> {
  const n = await store.incr(k, 1);
  if (n <= of) return n;
  await store.incr(k, -1);
  return 0;
}

/** The voice, before a line is spoken (lib/speak.ts): "free" for Pro, Max and testers,
 * "counted" when the line came off the taste, or the refusal to send when the taste is gone.
 * The app then says the line with the voice on the PC and shows the offer. */
export async function takeVoiceLine(store: Store, cfg: Config, who: Who, now = Date.now()): Promise<"free" | "counted" | Response> {
  const acct = who.account;
  if (!acct) return "free";
  const where = standing(acct, cfg, now);
  if (!where.stop && (where.plan === "pro" || where.plan === "max")) return "free";
  const n = await takeOne(store, key(acct.sub, "voice"), TASTE.voiceLines);
  if (n) {
    if (n === 1) await mark(store, acct.sub, { taste: "cloud_voice" });
    return "counted";
  }
  await mark(store, acct.sub, { lock: "cloud_voice" });
  return locked("voice_taste_used", "cloud_voice", LOCKED.cloud_voice, await featuresOf(store, cfg, acct, now));
}

/** A line that was counted and then never spoken (the speech model failed) is given back. */
export async function giveBackVoiceLine(store: Store, who: Who): Promise<void> {
  if (who.account) await store.incr(key(who.account.sub, "voice"), -1);
}

const ID = /^[\w.:-]{8,80}$/;
const SPENDABLE: readonly Feature[] = ["models_3d", "routines", "integrations"];
const bad = (message: string) => json({ error: { code: "bad_taste_request", message } }, 400);

/** POST /api/taste (Bearer) {"feature", "id", "item"?, "claim_only"?}: the app asks this before
 * it uses a paid feature that only it can see being used: building a 3D model, running a
 * routine, connecting or using an integration beyond Google. (The voice is counted where it
 * is spoken, lib/speak.ts, and is refused here.)
 *
 *   feature     "models_3d", "routines" or "integrations"
 *   id          the app's own id for this one use (8 to 80 letters, digits, - _ . :). The same
 *               id sent again is the same use: it is never counted twice
 *   item        routines and integrations: the app's own id for the routine or the integration.
 *               The taste is for one of each, the first one named; only a short hash is kept
 *   claim_only  routines: true when the routine is being made, not run. It chooses the routine
 *               the taste is for and spends no run
 *
 * 200 {"ok": true, "feature", "access": "yes" | "taste", "spent": bool, "features": {...}}
 *     "spent" is false for Pro, Max and testers, for a repeat of the same id, for claim_only,
 *     and for an integration already inside its 48 hours.
 * 402 {"error": {"code": "taste_used", "message", "feature"}, "features"}: the taste is gone.
 * 402 {"error": {"code": "taste_other", ...}, "features"}: the taste is for another routine or
 *     integration than this one.
 * 402 / 429 with the account's own code (trial_ended, subscription_ended, payment_failed,
 *     allowance_used) when Pyxi itself is stopped: nothing is spent.
 * 400 bad_taste_request, 401 not_signed_in, 429 too_fast. */
export async function taste(store: Store, cfg: Config, req: Request, who: Who | null, now = Date.now()): Promise<Response> {
  // A website sign-in sees the plan and opens Stripe's pages; it uses nothing.
  if (!who || who.web) return json({ error: { code: "not_signed_in", message: "Sign in to Pyxi to carry on." } }, 401);
  const body = (await req.json().catch(() => null)) as { feature?: unknown; id?: unknown; item?: unknown; claim_only?: unknown } | null;
  const feature = SPENDABLE.find((f) => f === body?.feature);
  if (!feature) return bad('"feature" is "models_3d", "routines" or "integrations".');
  const id = typeof body?.id === "string" && ID.test(body.id) ? body.id : "";
  if (!id) return bad('Send an "id" for this use: 8 to 80 letters, digits or dashes.');
  const named = typeof body?.item === "string" && ID.test(body.item) ? body.item : "";
  if (feature !== "models_3d" && !named) return bad('Send an "item": your id for the routine or the integration.');
  const claimOnly = feature === "routines" && body?.claim_only === true;

  const minute = Math.floor(now / 60_000);
  if ((await store.incr(`rl:taste:${who.id}:${minute}`, 1, 120)) > 60)
    return json({ error: { code: "too_fast", message: "Pyxi is being asked too fast. Give it a minute, then try again." } }, 429);

  const acct = who.account;
  const done = async (spent: boolean) => {
    const features = await featuresOf(store, cfg, acct, now);
    const access = features[feature].access;
    // The last unit was just spent: this use goes ahead, the next one is refused.
    return json({ ok: true, feature, access: access === "no" ? "taste" : access, spent, features });
  };
  if (!acct) return done(false); // an invite-code tester
  // Pyxi itself stopped (trial over, plan ended, card failing, allowance used): say that, in
  // its own words, and spend nothing on a build that could not run.
  const stop = await accountGate(store, cfg, acct, now);
  if (stop) return stop;
  const where = standing(acct, cfg, now);
  if (where.plan === "pro" || where.plan === "max") return done(false);

  const refuse = async (code: "taste_used" | "taste_other", message: string) => {
    await mark(store, acct.sub, { lock: feature });
    return locked(code, feature, message, await featuresOf(store, cfg, acct, now));
  };
  const item = named ? await short(named) : "";

  if (feature === "integrations") {
    // A window of time, not a count: the first use starts it, and the same integration is
    // free to use until it closes. "add" writes only if nothing is there, so two first uses
    // at once can't start two.
    const k = key(acct.sub, "integration");
    const started = await store.add(k, JSON.stringify({ item, at: now }));
    if (started) await mark(store, acct.sub, { taste: feature });
    const bound = started ? { item, at: now } : boundOf(await store.get(k));
    if (!bound) return refuse("taste_used", LOCKED.integrations);
    if (now >= bound.at + TASTE.integrationHours * HOUR_MS) return refuse("taste_used", LOCKED.integrations);
    if (bound.item !== item) return refuse("taste_other", ONE_ONLY.integrations);
    return done(started);
  }

  if (feature === "routines") {
    const k = key(acct.sub, "routine");
    const chose = await store.add(k, JSON.stringify({ item, at: now }));
    const bound = chose ? { item, at: now } : boundOf(await store.get(k));
    if (!bound || bound.item !== item) return refuse("taste_other", ONE_ONLY.routines);
    if (claimOnly) {
      if (Number((await store.get(key(acct.sub, "runs"))) ?? 0) >= TASTE.routineRuns) return refuse("taste_used", LOCKED.routines);
      return done(false);
    }
  }

  // A count: one model, three runs. The id makes a retry the same use.
  const [count, of] = feature === "models_3d" ? ["models", TASTE.modelBuilds] as const : ["runs", TASTE.routineRuns] as const;
  const idKey = key(acct.sub, `id:${await short(`${feature}:${id}`)}`);
  if ((await store.get(idKey)) !== null) return done(false);
  if (!(await takeOne(store, key(acct.sub, count), of))) {
    // Over the edge: unless this very use was counted a moment ago by its twin.
    if ((await store.get(idKey)) !== null) return done(false);
    return refuse("taste_used", LOCKED[feature]);
  }
  if (!(await store.add(idKey, "1"))) {
    await store.incr(key(acct.sub, count), -1); // its twin got there first: one use, one count
    return done(false);
  }
  await mark(store, acct.sub, { taste: feature });
  return done(true);
}

// ---------------------------------------------------------------------------------------------
// The funnel: for the founder, how many accounts got how far. Counts only. What is kept per
// account is a handful of day stamps (a date, never a time or anything that was asked):
//   fun:<id>  {"first": day of the first request, "second": the first later day with a request,
//              "taste": {feature: day it was first used}, "lock": {feature: day it first
//              refused}, "checkout": day a payment page was first opened, "paid": day a plan
//              first started, "paid_plan": which plan that was}

export interface FunnelRecord {
  first?: string;
  second?: string;
  taste?: Partial<Record<Feature, string>>;
  lock?: Partial<Record<Feature, string>>;
  checkout?: string;
  paid?: string;
  paid_plan?: "starter" | "pro" | "max";
}
const dayOf = (ms: number) => new Date(ms).toISOString().slice(0, 10);

export async function funnelOf(store: Store, sub: string): Promise<FunnelRecord> {
  try {
    return (JSON.parse((await store.get(`fun:${sub}`)) ?? "{}") ?? {}) as FunnelRecord;
  } catch {
    return {};
  }
}

/** Write a step down the first time it happens; later times change nothing. Never throws: a
 * count for the founder must not be why someone's request fails. */
export async function mark(
  store: Store,
  sub: string,
  step: { active?: true; taste?: Feature; lock?: Feature; checkout?: true; paid?: "starter" | "pro" | "max" },
  now = Date.now(),
): Promise<void> {
  try {
    const rec = await funnelOf(store, sub);
    const today = dayOf(now);
    let changed = false;
    const once = <K extends "first" | "second" | "checkout" | "paid">(k: K) => {
      if (!rec[k]) {
        rec[k] = today;
        changed = true;
      }
    };
    if (step.active) {
      if (!rec.first) once("first");
      else if (rec.first !== today) once("second");
    }
    for (const kind of ["taste", "lock"] as const) {
      const f = step[kind];
      if (f && !rec[kind]?.[f]) {
        rec[kind] = { ...rec[kind], [f]: today };
        changed = true;
      }
    }
    if (step.checkout) once("checkout");
    if (step.paid && !rec.paid) {
      rec.paid = today;
      rec.paid_plan = step.paid;
      changed = true;
    }
    if (changed) await store.set(`fun:${sub}`, JSON.stringify(rec));
  } catch {
    /* the count is lost; the request is not */
  }
}

const DAY = /^\d{4}-\d\d-\d\d$/;
/** The days a funnel covers: both given and in order, or the last 30 days. */
export function funnelRange(from: unknown, to: unknown, now = Date.now()): { from: string; to: string } {
  const f = typeof from === "string" && DAY.test(from) && !Number.isNaN(Date.parse(from)) ? from : "";
  const t = typeof to === "string" && DAY.test(to) && !Number.isNaN(Date.parse(to)) ? to : "";
  const end = t || dayOf(now);
  const start = f || dayOf(Date.parse(end) - 29 * 86_400_000);
  return start <= end ? { from: start, to: end } : { from: end, to: start };
}

/** Of the accounts made between two days (UTC, both included), how many reached each step, at
 * any time since. Counts, and nothing else: no email, no id, nothing anyone asked. */
export async function funnel(store: Store, accounts: Pick<AccountRecord, "sub" | "created">[], range: { from: string; to: string }) {
  const cohort = accounts.filter((a) => dayOf(a.created) >= range.from && dayOf(a.created) <= range.to);
  const none = () => Object.fromEntries(FEATURES.map((f) => [f, 0])) as Record<Feature, number>;
  const out = {
    from: range.from,
    to: range.to,
    accounts_created: cohort.length,
    made_a_request: 0,
    active_on_a_second_day: 0,
    used_taste: none(),
    hit_lock: none(),
    checkout_started: 0,
    paid: 0,
    paid_by_plan: { starter: 0, pro: 0, max: 0 },
  };
  for (let i = 0; i < cohort.length; i += 25) {
    const page = await Promise.all(cohort.slice(i, i + 25).map((a) => funnelOf(store, a.sub)));
    for (const rec of page) {
      if (rec.first) out.made_a_request += 1;
      if (rec.second) out.active_on_a_second_day += 1;
      for (const f of FEATURES) {
        if (rec.taste?.[f]) out.used_taste[f] += 1;
        if (rec.lock?.[f]) out.hit_lock[f] += 1;
      }
      if (rec.checkout) out.checkout_started += 1;
      if (rec.paid) {
        out.paid += 1;
        if (rec.paid_plan && rec.paid_plan in out.paid_by_plan) out.paid_by_plan[rec.paid_plan] += 1;
      }
    }
  }
  return out;
}
