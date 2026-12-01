// When Pyxi may offer a plan, and what the offer says. The rules that protect the customer are
// all here, as plain functions (offers.test.ts):
//
//   - an offer comes only after Pyxi has finished: never in the middle of a task, never while
//     Pyxi is speaking or listening (`quiet`, and it must have been quiet for QUIET_MS);
//   - a taste has fully worked before its offer: an offer is only ever made for a taste that is
//     used up, and the thing that used the last of it has finished (`quiet` again);
//   - each feature's card shows at most once a day (`mayOffer`);
//   - "Not now" is one press and is remembered: that card stays away for REST_DAYS, and the
//     trial's card for good (`afterDeclined`). Nothing is said about having declined;
//   - nothing is made up: a number that is not known is left out (`weekRows`), and the only
//     clocks shown are the server's own (`trialMoment`, shared/features.ts hoursLeft);
//   - Pro and Max, and people on an invite code, are never offered anything (`offerable`).
//
// (Only types and the pure shared/features.ts are imported: the tests load it without the app.)
import { accessOf, type PlanFacts, standingOf, tasting } from "./features";
import type { FeatureId } from "./protocol";

export type OfferKind = FeatureId | "trial";
export const OFFER_KINDS: readonly OfferKind[] = ["cloud_voice", "models_3d", "routines", "integrations", "trial"];

/** Pyxi must have been doing nothing for this long before a card comes up. */
export const QUIET_MS = 1500;
/** After "Not now", a feature's card stays away this many days, whatever happens. */
export const REST_DAYS = 7;
const DAY_MS = 86_400_000;

/** What the app remembers about its offers, on this PC (shared/tastes.ts keeps it). */
export interface OfferMemory {
  /** Whose memory this is (the account's email), so a second account starts clean. */
  who: string;
  /** The day (this PC's own date) each card was last shown. */
  shown: Partial<Record<OfferKind, string>>;
  /** When "Not now" was last pressed on each card (ms). */
  declined: Partial<Record<OfferKind, number>>;
  /** Features whose "the taste just ran out" card has had its turn: it is made once, ever. */
  ran_out: FeatureId[];
  /** The trial's cards that have had their turn: "day5", "last". */
  trial: string[];
}

export const NO_MEMORY: OfferMemory = { who: "", shown: {}, declined: {}, ran_out: [], trial: [] };

/** Whatever was saved, made into a memory that can be trusted (or a clean one). */
export function readMemory(raw: unknown, who: string): OfferMemory {
  let m: unknown = raw;
  if (typeof raw === "string") {
    try {
      m = JSON.parse(raw);
    } catch {
      m = null;
    }
  }
  if (!m || typeof m !== "object") return { ...NO_MEMORY, who };
  const r = m as Record<string, unknown>;
  if (r.who !== who) return { ...NO_MEMORY, who };
  const kinds = (v: unknown, ok: (x: unknown) => boolean) =>
    Object.fromEntries(Object.entries(v && typeof v === "object" ? (v as Record<string, unknown>) : {}).filter(([k, x]) => (OFFER_KINDS as readonly string[]).includes(k) && ok(x)));
  const list = (v: unknown) => (Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : []);
  return {
    who,
    shown: kinds(r.shown, (x) => typeof x === "string") as OfferMemory["shown"],
    declined: kinds(r.declined, (x) => typeof x === "number" && Number.isFinite(x)) as OfferMemory["declined"],
    ran_out: list(r.ran_out).filter((f) => (OFFER_KINDS as readonly string[]).includes(f) && f !== "trial") as FeatureId[],
    trial: list(r.trial),
  };
}

/** This PC's own date, "2026-12-01": "once a day" means once on the day the person is living. */
export function dayKey(now: number): string {
  const d = new Date(now);
  const two = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())}`;
}

/** May this card be shown now? Not twice in a day, and not while a "Not now" is being kept. */
export function mayOffer(kind: OfferKind, memory: OfferMemory, now: number): boolean {
  if (memory.shown[kind] === dayKey(now)) return false;
  const declined = memory.declined[kind];
  if (declined === undefined) return true;
  if (kind === "trial") return false; // the week's card is not brought back once it was waved off
  return now - declined >= REST_DAYS * DAY_MS;
}

export function afterShown(memory: OfferMemory, kind: OfferKind, now: number, moment?: string): OfferMemory {
  return {
    ...memory,
    shown: { ...memory.shown, [kind]: dayKey(now) },
    ran_out: kind !== "trial" && !memory.ran_out.includes(kind) ? [...memory.ran_out, kind] : memory.ran_out,
    trial: kind === "trial" && moment && !memory.trial.includes(moment) ? [...memory.trial, moment] : memory.trial,
  };
}

export function afterDeclined(memory: OfferMemory, kind: OfferKind, now: number): OfferMemory {
  return { ...memory, declined: { ...memory.declined, [kind]: now } };
}

/** Everything that has to be still before a card may come up. */
export interface Stillness {
  connected: boolean;
  /** The brain's state: only "idle" is quiet. */
  state: string;
  /** Pyxi's voice is playing or has lines waiting. */
  speaking: boolean;
  /** The microphone is open (a question, or dictation). */
  listening: boolean;
  /** Teammates at work, or waiting to start. */
  jobs: number;
  /** Something is waiting on the person: an Allow card, a question, an address to check. */
  asks: number;
  /** A walk-through is under way, or Pyxi has the mouse. */
  guiding: boolean;
  /** The first-run tour is playing. */
  touring: boolean;
}

/** Has Pyxi finished, with nothing under way? */
export function quiet(s: Stillness): boolean {
  return s.connected && s.state === "idle" && !s.speaking && !s.listening && s.jobs === 0 && s.asks === 0 && !s.guiding && !s.touring;
}

/** Are these people who may be offered a plan at all? (Never Pro, Max, or an invite-code tester.) */
export const offerable = tasting;

/** The features whose taste ran out between two looks at the account: it was a taste with some
 * left, and now it is spent. Nothing else counts (a plan that ended is not a taste running out). */
export function ranOut(before: PlanFacts | null | undefined, after: PlanFacts | null | undefined): FeatureId[] {
  if (!before || !offerable(after)) return [];
  const out: FeatureId[] = [];
  for (const f of ["cloud_voice", "models_3d", "routines", "integrations"] as const) {
    if (standingOf(accessOf(before, f)) === "taste" && standingOf(accessOf(after, f)) === "spent") out.push(f);
  }
  return out;
}

/** Is this feature's taste used up right now? An offer is only ever made for one that is. */
export function usedUp(account: PlanFacts | null | undefined, feature: FeatureId): boolean {
  return offerable(account) && standingOf(accessOf(account, feature)) === "spent";
}

/** The trial's two moments: day 5 (three days still to go, counted as people count them) and
 * the last day. `daysLeft` is shared/account.ts trialDaysLeft: 7 on day one, 1 on the last. */
export function trialMoment(account: { status?: string | null } | null | undefined, daysLeft: number | null): "day5" | "last" | null {
  if (!account || account.status !== "trial" || daysLeft === null) return null;
  if (daysLeft === 3) return "day5";
  if (daysLeft === 1) return "last";
  return null;
}

/**
 * The next card to show, or null. `waiting` is what has asked for a card, oldest first; one is
 * shown only after Pyxi has finished something (`finished`) and has then been quiet for QUIET_MS,
 * the account is one that is offered plans, no card is up already, and that card's own rules
 * allow it.
 */
export function nextOffer(a: { waiting: OfferKind[]; memory: OfferMemory; account: PlanFacts | null | undefined; quietFor: number; finished: boolean; showing: boolean; now: number }): OfferKind | null {
  if (a.showing || !a.finished || a.quietFor < QUIET_MS || !offerable(a.account)) return null;
  for (const kind of a.waiting) {
    if (kind === "trial" ? a.account?.status !== "trial" : !usedUp(a.account, kind)) continue;
    if (mayOffer(kind, a.memory, a.now)) return kind;
  }
  return null;
}

// ---------------------------------------------------------------------------- the week
export interface WeekFacts {
  /** When each question was answered (Unix seconds or ms), from the brain's own list of turns. */
  turns?: unknown;
  /** The activity log's entries (pyxi/audit.py): what was sent, booked, written, moved, clicked. */
  audit?: unknown;
  /** When the trial began (ms): only what happened since then is counted. */
  since: number;
  account?: PlanFacts | null;
}

export interface WeekRow {
  figure: string;
  label: string;
}

const ms = (ts: unknown): number | null => (typeof ts === "number" && Number.isFinite(ts) && ts > 0 ? (ts < 1e11 ? ts * 1000 : ts) : null);
const rows = (v: unknown): Record<string, unknown>[] => (Array.isArray(v) ? v.filter((x): x is Record<string, unknown> => !!x && typeof x === "object") : []);

/**
 * "Your week with Pyxi": only figures the app really has, and only those above zero. A list
 * that could not be fetched, or that was cut short (`capped`: the brain hands over at most that
 * many turns), is left out or said as "at least", never guessed.
 */
export function weekRows(f: WeekFacts, capped = 0): WeekRow[] {
  const out: WeekRow[] = [];
  const turns = rows(f.turns);
  const asked = turns.filter((t) => (ms(t.ts) ?? 0) >= f.since && !t.error).length;
  if (asked > 0) {
    const atLeast = capped > 0 && turns.length >= capped && turns.every((t) => (ms(t.ts) ?? 0) >= f.since);
    out.push({ figure: `${atLeast ? "at least " : ""}${asked}`, label: asked === 1 ? "question answered" : "questions answered" });
  }
  const done = rows(f.audit).filter((e) => (ms(e.ts) ?? 0) >= f.since && e.undone !== true && e.kind !== "undid");
  if (done.length > 0) out.push({ figure: String(done.length), label: done.length === 1 ? "thing done for you" : "things done for you" });
  const voice = accessOf(f.account, "cloud_voice");
  const heard = voice.access === "taste" ? voice.of - voice.left : voice.access === "no" && voice.why === "taste_used" ? 15 : 0;
  if (heard > 0) out.push({ figure: String(heard), label: heard === 1 ? "line in Google's voices" : "lines in Google's voices" });
  if (standingOf(accessOf(f.account, "models_3d")) === "spent") out.push({ figure: "1", label: "3D model built" });
  const runs = accessOf(f.account, "routines");
  const ran = runs.access === "taste" ? runs.of - runs.left : runs.access === "no" && runs.why === "taste_used" ? 3 : 0;
  if (ran > 0) out.push({ figure: String(ran), label: ran === 1 ? "routine run" : "routine runs" });
  return out;
}

/** What the last day's card says stops, in the trial's own terms: everything, until a plan is
 * chosen. (The server's rule: when the trial is over nothing runs.) */
export function trialEndLine(moment: "day5" | "last", endsOn: string): string {
  if (moment === "last") return "This is the last day of your trial. When it ends I stop answering until you choose a plan. What you made stays on this PC.";
  return endsOn ? `Your trial runs until ${endsOn}. After that I stop answering until you choose a plan.` : "Three days of the trial to go. After that I stop answering until you choose a plan.";
}

// ---------------------------------------------------------------------------- the words
export interface OfferWords {
  /** On the card's tab. */
  tab: string;
  title: string;
  /** The one button that opens the plans. */
  yes: string;
  /** The one press that sends the card away. */
  no: string;
}

export const OFFER_WORDS: Record<OfferKind, OfferWords> = {
  cloud_voice: { tab: "Google's voices", title: "Hear the difference.", yes: "Keep this voice", no: "The PC's voice is fine" },
  models_3d: { tab: "3D models", title: "Yours to keep.", yes: "Build the next one", no: "One is enough" },
  routines: { tab: "Routines", title: "Three runs, done.", yes: "Keep it running", no: "Let it rest" },
  integrations: { tab: "Integrations", title: "48 hours, up.", yes: "Keep it connected", no: "Not now" },
  trial: { tab: "Your trial", title: "Your week with Pyxi.", yes: "Choose a plan", no: "Not now" },
};

/** The small print under the button: what the button leads to, and the real price. */
export const PRICE_LINE = "Pro is $19 a month, or $15 a month billed yearly. You choose on the next screen.";
export const TRIAL_PRICE_LINE = "Plans start at $9 a month. You choose on the next screen.";
