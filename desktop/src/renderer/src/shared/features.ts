// What a plan includes, as the app understands it. Everyone gets the heart of Pyxi; four things
// come with Pro and Max, and the trial and Starter get one taste of each (the server's rule is
// cloud/lib/tastes.ts; the account carries its answer as `features`).
//
// This reads that answer and turns it into words. It is forgiving on purpose: no account (an
// invite-code tester), an account with no `features` (an older server or brain), an entry that
// is missing or not understood, a feature this app has never heard of: each of those means
// "allowed", and nothing about plans is shown.
// (Only types are imported here: the tests load it without the app around it.)
import type { FeatureAccess, FeatureId } from "./protocol";

export const FEATURES: readonly FeatureId[] = ["cloud_voice", "models_3d", "routines", "integrations"];

/** The least of an account this needs (shared/protocol.ts AccountState has all of it). */
export interface PlanFacts {
  signed_in?: boolean;
  plan?: string | null;
  status?: string | null;
  features?: unknown;
}

export const FEATURE_NAME: Record<FeatureId, string> = {
  cloud_voice: "Google's voices",
  models_3d: "3D models",
  routines: "Routines",
  integrations: "Integrations beyond Google",
};

/** The area of the panel a feature lives in (panel/Panel.tsx TABS). */
export const FEATURE_AREA: Record<FeatureId, "voice" | "gallery" | "routines" | "integrations"> = {
  cloud_voice: "voice",
  models_3d: "gallery",
  routines: "routines",
  integrations: "integrations",
};

/** How big each taste is, for words that have no account to read it from (the plan picker). */
export const TASTE_SIZE: Record<FeatureId, string> = {
  cloud_voice: "your first 15 spoken lines",
  models_3d: "your first build",
  routines: "one routine, for its first three runs",
  integrations: "one connection, for 48 hours",
};

const YES: FeatureAccess = { access: "yes" };
const UNITS = new Set(["lines", "builds", "runs", "hours"]);
const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);

/** One entry of `features`, made into something that can be trusted. Anything not understood
 * is "yes": a newer server must never lock an older app out of what it already does. */
export function readAccess(raw: unknown): FeatureAccess {
  if (!raw || typeof raw !== "object") return YES;
  const r = raw as Record<string, unknown>;
  if (r.access === "taste") {
    const of = num(r.of);
    const left = num(r.left);
    if (of === null || left === null || of <= 0 || !UNITS.has(String(r.unit))) return YES;
    return {
      access: "taste",
      left: Math.max(0, Math.min(of, left)),
      of,
      unit: r.unit as "lines" | "builds" | "runs" | "hours",
      ...(typeof r.bound === "boolean" ? { bound: r.bound } : {}),
      ...(typeof r.ends_at === "string" || r.ends_at === null ? { ends_at: r.ends_at as string | null } : {}),
    };
  }
  if (r.access === "no") return { access: "no", why: r.why === "taste_used" ? "taste_used" : "no_plan", message: typeof r.message === "string" ? r.message : "" };
  return YES;
}

/** Where the account stands with one feature. */
export function accessOf(account: PlanFacts | null | undefined, feature: FeatureId): FeatureAccess {
  if (!account || account.signed_in === false) return YES; // a tester, or nobody signed in
  const all = account.features;
  if (!all || typeof all !== "object") return YES; // an older server
  return readAccess((all as Record<string, unknown>)[feature]);
}

const onProOrMax = (a: PlanFacts) => (a.plan === "pro" || a.plan === "max") && a.status === "active";

/**
 * Is this someone to whom plans, tastes and offers are shown at all? Only an account on the
 * trial or Starter that the server has told about its tastes: at least one feature is a taste,
 * or a taste that is used up. Pro and Max, an invite-code tester, an account with no `features`,
 * and an account whose trial or plan is over (that has its own card) never see any of it.
 */
export function tasting(account: PlanFacts | null | undefined): boolean {
  if (!account || account.signed_in === false || onProOrMax(account)) return false;
  return FEATURES.some((f) => {
    const a = accessOf(account, f);
    return a.access === "taste" || (a.access === "no" && a.why === "taste_used");
  });
}

/** "taste": some is left. "spent": the taste is used up. "open": included, or nothing to say. */
export type Standing = "taste" | "spent" | "open";
export function standingOf(a: FeatureAccess): Standing {
  if (a.access === "taste") return a.left > 0 ? "taste" : "spent";
  return a.access === "no" && a.why === "taste_used" ? "spent" : "open";
}

const HOUR_MS = 3_600_000;

/** Whole hours left of the 48, counted up the way the server does (47.2 hours left reads 48).
 * From `ends_at` when the clock has started, so it keeps time between two looks at the server. */
export function hoursLeft(a: FeatureAccess, now: number = Date.now()): number | null {
  if (a.access !== "taste" || a.unit !== "hours") return null;
  const ends = a.ends_at ? Date.parse(a.ends_at) : Number.NaN;
  if (Number.isNaN(ends)) return a.left;
  return Math.max(0, Math.min(a.of, Math.ceil((ends - now) / HOUR_MS)));
}

/** How much of a taste is left, 0 to 1 (1 for an included feature, 0 for a spent one). */
export function shareLeft(a: FeatureAccess, now: number = Date.now()): number {
  if (a.access === "yes") return 1;
  if (a.access === "no") return 0;
  const left = a.unit === "hours" ? (hoursLeft(a, now) ?? a.left) : a.left;
  return Math.max(0, Math.min(1, left / a.of));
}

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const WORDS = ["no", "one", "two", "three"];
const word = (n: number) => WORDS[n] ?? String(n);
const Word = (n: number) => word(n).replace(/^./, (c) => c.toUpperCase());

/** What is left to try, in the feature's own terms: "15 lines to try", "One build to try",
 * "One routine to try, for three runs", "2 of 3 runs left", "31 hours left". "" when there is
 * nothing to say (included, or spent). */
export function tasteLine(feature: FeatureId, a: FeatureAccess, now: number = Date.now()): string {
  if (a.access !== "taste" || a.left <= 0) return "";
  if (feature === "cloud_voice") return `${plural(a.left, "line")} to try`;
  if (feature === "models_3d") return `${Word(a.left)} ${a.left === 1 ? "build" : "builds"} to try`;
  if (feature === "routines") {
    if (!a.bound && a.left === a.of) return `One routine to try, for ${word(a.of)} runs`;
    return `${a.left} of ${a.of} runs left`;
  }
  const hours = hoursLeft(a, now) ?? a.left;
  if (!a.bound || !a.ends_at) return `One connection to try, for ${a.of} hours`;
  return hours <= 1 ? "Less than an hour left" : `${hours} hours left`;
}

/** What to say once a taste is gone, when the server sent no sentence of its own. */
const SPENT: Record<FeatureId, string> = {
  cloud_voice: "You've heard your 15 lines in Google's voices. I'm using the voice on this PC now.",
  models_3d: "You've built your free 3D model.",
  routines: "Your routine has had its three free runs.",
  integrations: "Your 48 hours with this connection are up.",
};

export interface PlanNoteWords {
  standing: "taste" | "spent";
  /** "Part of Pro and Max" */
  head: string;
  /** What is left, or what happened: one short line. */
  line: string;
  /** 0 to 1, for the lamp. */
  share: number;
}

/**
 * The quiet line an area shows about its feature, or null when there is nothing to say: the
 * feature is included, or these are not people who are shown plans (see `tasting`).
 */
export function planNote(account: PlanFacts | null | undefined, feature: FeatureId, now: number = Date.now()): PlanNoteWords | null {
  if (!tasting(account)) return null;
  const a = accessOf(account, feature);
  const standing = standingOf(a);
  if (standing === "open") return null;
  if (standing === "spent") {
    const said = a.access === "no" ? a.message.trim() : "";
    return { standing, head: "Part of Pro and Max", line: said || `${SPENT[feature]} More come with Pro and Max.`, share: 0 };
  }
  return { standing, head: "Part of Pro and Max", line: tasteLine(feature, a, now), share: shareLeft(a, now) };
}

/** May one more of this be started from the panel? False once the taste is spent, and for a
 * second routine or connection while the taste is for the first. (The server is what decides;
 * this only keeps a button from promising what it would refuse.) */
export function mayStartAnother(account: PlanFacts | null | undefined, feature: "routines" | "integrations"): boolean {
  if (!tasting(account)) return true;
  const a = accessOf(account, feature);
  if (standingOf(a) === "spent") return false;
  return !(a.access === "taste" && a.bound === true);
}

/** Why another cannot be started, in a sentence (the server's own words for the same refusal). */
export function oneOnlyLine(feature: "routines" | "integrations"): string {
  return feature === "routines"
    ? "Your plan includes one routine to try. More come with Pro and Max."
    : "Your plan includes one connection beyond Google to try. More come with Pro and Max.";
}

/** One lamp for each taste: lit while unused, dimmer as it is used, out when spent. */
export interface Lamp {
  feature: FeatureId;
  name: string;
  state: "lit" | "used" | "out";
  /** 0 to 1: how bright. */
  share: number;
  /** Said when the pointer rests on it, and to a screen reader. */
  words: string;
}

/** The row of lamps, or none at all for people who are not shown plans. A feature that is
 * simply included has no lamp (there is nothing to use up). */
export function lamps(account: PlanFacts | null | undefined, now: number = Date.now()): Lamp[] {
  if (!tasting(account)) return [];
  const out: Lamp[] = [];
  for (const feature of FEATURES) {
    const a = accessOf(account, feature);
    const standing = standingOf(a);
    if (standing === "open") continue;
    const name = FEATURE_NAME[feature];
    if (standing === "spent") {
      out.push({ feature, name, state: "out", share: 0, words: `${name}: tried. Part of Pro and Max.` });
      continue;
    }
    const share = shareLeft(a, now);
    const untouched = a.access === "taste" && a.left === a.of && !a.bound;
    out.push({ feature, name, state: untouched ? "lit" : "used", share, words: `${name}: ${tasteLine(feature, a, now).replace(/^./, (c) => c.toLowerCase())}.` });
  }
  return out;
}

/** What every plan has, and what Pro and Max add: the same four lines the website's table has. */
export const IN_EVERY_PLAN = ["Answers about your screen", "Shown where to click", "Spoken answers with cards", "Teammates doing jobs in the background", "The voice on this PC"];
export const PRO_ADDS: { feature: FeatureId; name: string; about: string }[] = [
  { feature: "cloud_voice", name: "Google's voices", about: "Every line, not only the first 15" },
  { feature: "models_3d", name: "3D models built for you", about: "Past the first one" },
  { feature: "routines", name: "Routines", about: "More than one, past three runs" },
  { feature: "integrations", name: "Integrations beyond Google", about: "Discord and LinkedIn, past 48 hours" },
];
