/**
 * "Lights off", as plain arithmetic: how dark the room is at each moment of the tour, which
 * lamps are lit, where the pools of light are, where the firefly sits and how it flies, and how
 * a name is written in light. Onboarding.tsx measures the screen and draws what these say;
 * dark.ts paints the dark. Nothing here touches a screen, so all of it is tested (lights.test.ts).
 */
import { screenClear, type Step, STEPS, T, type Tour, writing } from "./machine";

/* ------------------------------------------------------------------ the lamps */

export type LampState = "lit" | "passed" | "now" | "ahead";
export interface Lamp {
  step: Step;
  state: LampState;
  /** For a screen reader: "Your name". */
  label: string;
  /** How long its cord is, in px: they hang at slightly different heights. */
  cord: number;
}

const CORDS = [20, 30, 24, 34, 26, 34, 24, 30, 20];

function lampLabel(step: Step, t: Tour): string {
  switch (step) {
    case "code": return t.signIn ? "Sign in" : "Your invite code";
    case "arrival": return "Your name";
    case "talk": return "Your voice";
    case "screen": return "Your screen";
    case "about": return "About you";
    case "google": return "Google";
    case "browser": return "Your browser";
    default: return "Things I can do";
  }
}

/** One lamp for each step (the landing has none: it is where they all go). A step that was
 * done is lit; one that was passed by stays unlit; signing back in, alone, has no row. */
export function lampRow(t: Tour): Lamp[] {
  if (t.only) return [];
  const steps: Step[] = [...(t.withCode ? (["code"] as Step[]) : []), ...STEPS.filter((s) => s !== "landing")];
  const shift = t.withCode ? 0 : 1; // the same lamp hangs at the same height with or without the first one
  return steps.map((step, i) => ({
    step,
    label: lampLabel(step, t),
    cord: CORDS[(i + shift) % CORDS.length],
    state: t.lit.includes(step) ? "lit" : t.passed.includes(step) ? "passed" : step === t.step ? "now" : "ahead",
  }));
}

/** "Step 3 of 7, 2 lamps lit", for a screen reader. */
export function lampWords(row: Lamp[]): string {
  if (!row.length) return "";
  const lit = row.filter((l) => l.state === "lit").length;
  const now = row.findIndex((l) => l.state === "now");
  const where = now >= 0 ? `Step ${now + 1} of ${row.length}: ${row[now].label}` : `${row.length} steps`;
  return `${where}. ${lit === 1 ? "1 lamp lit" : `${lit} lamps lit`}.`;
}

/* ------------------------------------------------------------------ the dim */

/** How dark the room is with no lamp lit (0: the screen as it is, 1: black). Dark enough that
 * every card reads over any app, light enough that the windows under it can still be made out. */
export const DARK = 0.84;
/** Each lit lamp brings the room up a little. */
export const PER_LAMP = 0.025;
/** How far their voice brings it up, held for T.voiceFull. */
export const VOICE = 0.5;
/** Pointing at something: the room is half up, and the light is where they point. */
export const POINTING = 0.5;
/** Below this the big words no longer read on the desktop alone: they get a soft dark backing. */
export const NEEDS_BACKING = 0.6;

export interface Dim {
  /** 0 to 1: how much of the screen's light is taken away. */
  level: number;
  /** The cards stand on a soft dark backing of their own (the room is not dark enough to read on). */
  backing: boolean;
}

/** The room with the lamps that are lit so far. */
export function roomLevel(t: Tour): number {
  return Math.max(NEEDS_BACKING, round(DARK - t.lit.length * PER_LAMP));
}

/**
 * What the dim does at this moment.
 *  - `plain`: the dark can't be trusted to cover the screen (something is drawn over Pyxi, or
 *    the dark could not be made): no dim at all, cards on a soft dark backing.
 *  - they asked for the lights (`t.up`): the same, until they come back.
 *  - signing in, or connecting Google, in the browser: the lights come up on this screen. Pyxi
 *    can't know which window Google opened in, so it does not pretend to light one.
 *  - pointing at something: half up, so they can see what they point at; all the way up once
 *    they start to ask, and while Pyxi answers (its marks are drawn under this).
 *  - talking: their voice brings the room up.
 *  - the landing: the lights are up from its first moment. The tour is over for them once the
 *    last card is gone, so the room never waits for the firefly's flight or for the last line
 *    to be said (it once stayed dark for some fifteen seconds after "Carry on"). The last
 *    words stand on a backing while the firefly rises.
 */
export function dimFor(t: Tour, o: { plain?: boolean } = {}): Dim {
  if (t.ended) return { level: 0, backing: false };
  if (t.step === "landing") return { level: 0, backing: t.phase === "rise" };
  let level = roomLevel(t);
  if (o.plain || t.up) level = 0;
  else if (t.step === "screen" && t.phase === "wait") level = POINTING * (1 - Math.min(1, t.held / 600));
  else if (screenClear(t)) level = 0;
  else if (t.step === "talk" && t.phase === "wait") level -= VOICE * Math.min(1, t.held / T.voiceFull);
  level = round(Math.max(0, level));
  return { level, backing: level < NEEDS_BACKING };
}

/** The step the brain is told (and the rest of the app sees). While their name is being
 * written the tour's own firefly is still at work, so it is not yet the talk step for anyone
 * else: the cursor's firefly stays away until the writing is over. */
export function telling(t: Tour): Step {
  return writing(t) ? "arrival" : t.step;
}

/** Is the firefly on screen the tour's own? (In the talk and screen steps the real one, at
 * their cursor, takes over: that is the one they will live with.) */
export function ownFirefly(t: Tour): boolean {
  const step = telling(t);
  return step !== "talk" && step !== "screen";
}

/* ------------------------------------------------------------------ the pools of light */

export interface Rect { x: number; y: number; w: number; h: number }
export type Point = [x: number, y: number];

/** A light is a hole in the dark: a round pool, or a soft-edged rectangle. `k` is how far it
 * cuts through (1: all the way). `warm`: it has the firefly's own glow. `led`: something moves
 * it frame by frame (the firefly's flight, the cursor), so the painter never eases its place.
 * `e`: how fast it changes (the share of the way it goes each frame). */
export type Light =
  | { id: string; x: number; y: number; r: number; k: number; warm?: boolean; led?: boolean; e?: number }
  | { id: string; x: number; y: number; w: number; h: number; f: number; k: number; e?: number };

/** What the view has measured on this screen. */
export interface Seen {
  view: { w: number; h: number };
  /** Where the firefly is headed (null: it is not on screen). */
  fly: Point | null;
  /** The cursor, when it is on this screen. */
  cursor: Point | null;
  /** The middle of each lamp. */
  lamps: Partial<Record<Step, Point>>;
  /** The jar on the about card, and how many lights are in it. */
  jar: Rect | null;
  jarLights: number;
  /** Their name, where it is being written. */
  name: Rect | null;
  /** The card that is lit as a whole (the rehearsed Allow, the rooms once connected). */
  card: Rect | null;
  /** Where the notch is: the firefly's home, and where the lights come back on from. */
  notch: Point;
}

/** How wide the firefly's own pool is at this moment. */
export function flyRadius(t: Tour): number {
  if (t.phase === "fly") return t.elapsed < T.land ? 150 : 215; // its first line is about what is under it
  if (screenClear(t)) return 80; // the lights are up: only its own glow
  if (writing(t)) return 120;
  if (t.step === "landing") return 150;
  return 105;
}

/** When the firefly is home in the notch and the lamps go out, in milliseconds into the landing.
 * (The room itself is already up: see dimFor.) */
export const DAWN = 1900;

/** Every light on this screen at this moment. With the dim at 0 there is nothing to cut. */
export function lightsFor(t: Tour, s: Seen): Light[] {
  const out: Light[] = [];
  if (t.ended) return out;
  const own = ownFirefly(t);
  if (own && s.fly) out.push({ id: "fly", x: s.fly[0], y: s.fly[1], r: flyRadius(t), k: 1, warm: true, led: true });
  if (!own && s.cursor && t.phase === "wait") {
    const r = t.step === "talk" ? 150 + 210 * Math.min(1, t.held / T.voiceFull) : 250;
    out.push({ id: "cursor", x: s.cursor[0], y: s.cursor[1], r: Math.round(r), k: 1, warm: true, led: true });
  }
  for (const step of t.lit) {
    const at = s.lamps[step];
    if (at) out.push({ id: `lamp-${step}`, x: at[0], y: at[1], r: 30, k: 0.85 });
  }
  if (t.step === "about" && t.phase !== "underage" && s.jar) {
    const n = Math.max(0, Math.min(5, s.jarLights));
    out.push({ id: "jar", x: s.jar.x + s.jar.w / 2, y: s.jar.y + s.jar.h / 2, r: 64 + n * 30, k: n ? 0.9 : 0 });
  }
  if (writing(t) && s.name) out.push({ id: "name", x: s.name.x - 30, y: s.name.y - 14, w: s.name.w + 60, h: s.name.h + 28, f: 70, k: 0.45, e: 0.05 });
  const cardLit = (t.step === "demos" && (t.phase === "allow" || (t.phase === "play" && t.demo === "tidy"))) || (t.step === "google" && t.phase === "connected") || (t.step === "browser" && t.phase === "paired");
  if (cardLit && s.card) out.push({ id: "card", x: s.card.x - 26, y: s.card.y - 26, w: s.card.w + 52, h: s.card.h + 52, f: 56, k: 0.6 });
  return out;
}

/* ------------------------------------------------------------------ where things sit */

/** Is the tour stepped aside (bottom corner), so that what is under it can be seen and used? */
export function aside(t: Tour): boolean {
  return screenClear(t) && (t.step === "screen" || t.step === "google" || t.step === "browser" || t.step === "code");
}

/** Where the words and their card go, whatever the size of the screen: left of centre, clear of
 * the lamps at the top and of the taskbar; in the bottom corner when stepped aside. */
export function stagePlace(t: Tour, size: { w: number; h: number }, view: { w: number; h: number }): Point {
  const top = 96; // under the notch and the lamps
  const room = view.w - size.w - 24; // the most it can be pushed right and still fit
  if (aside(t)) return [Math.round(Math.max(24, Math.min(86, room))), Math.round(Math.max(top, view.h - size.h - 96))];
  const left = Math.max(150, view.w * 0.12);
  const x = Math.max(24, Math.min(left, room));
  const y = Math.max(top, Math.min((view.h - size.h) / 2, view.h - size.h - 56));
  return [Math.round(x), Math.round(y)];
}

/** The firefly's place beside the words: just left of the first line. */
export function flyHome(stage: Rect, line: Rect | null): Point {
  const l = line ?? { x: stage.x, y: stage.y, w: 0, h: 60 };
  return [Math.round(Math.max(26, stage.x - 46)), Math.round(l.y + Math.min(34, l.h / 2))];
}

/** Where the firefly is headed at this moment (null: the real one, at the cursor, has taken over). */
export function flyTarget(t: Tour, s: { home: Point; cursor: Point | null; name: Rect | null; notch: Point; plan: NamePlan | null }): Point | null {
  if (writing(t) && s.name && s.plan) {
    const y = s.name.y + s.name.h * 0.42;
    const [from, to] = s.plan.rtl ? [s.name.x + s.name.w + 18, s.name.x - 18] : [s.name.x - 18, s.name.x + s.name.w + 18];
    return [Math.round(t.elapsed < s.plan.start ? from : to), Math.round(y)];
  }
  if (!ownFirefly(t)) return s.cursor; // it flies to their cursor and hands over
  if (t.step === "landing" && t.elapsed >= 500) return s.notch;
  return s.home;
}

/* ------------------------------------------------------------------ the flight */

/** A point on the way from `a` to `b` (0 to 1), eased, along a gentle curve. */
export function arc(a: Point, b: Point, t: number, bend = 0.16): Point {
  const u = Math.max(0, Math.min(1, t));
  const e = u < 0.5 ? 4 * u * u * u : 1 - Math.pow(-2 * u + 2, 3) / 2;
  const mx = (a[0] + b[0]) / 2 - (b[1] - a[1]) * bend;
  const my = (a[1] + b[1]) / 2 + (b[0] - a[0]) * bend;
  const p = (1 - e) * (1 - e), q = 2 * (1 - e) * e, r = e * e;
  return [p * a[0] + q * mx + r * b[0], p * a[1] + q * my + r * b[1]];
}

/** How long a flight of `d` px takes: never slow, never a teleport. */
export function flightMs(d: number): number {
  return Math.round(Math.min(1250, 420 + d * 0.7));
}

/* ------------------------------------------------------------------ the name, written in light */

export interface Reveal {
  /** "letters": one at a time. "sweep": the whole name at once, uncovered in its own direction
   * (a joined script falls apart when its letters are drawn separately). */
  mode: "letters" | "sweep";
  /** What appears one at a time: whole characters as a person sees them, never half of one. */
  units: string[];
  /** Written right to left. */
  rtl: boolean;
}

/** Scripts whose letters stand alone, so each can be lit by itself. Anything else (Arabic,
 * Bangla and the other joined or stacked scripts, emoji, a mix) is swept instead. */
const STANDALONE = /^[\p{Script=Latin}\p{Script=Greek}\p{Script=Cyrillic}\p{Script=Armenian}\p{Script=Georgian}\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Hangul}\p{Script=Inherited}\p{Nd}\p{Zs}'’.\-]+$/u;
const RTL = /[\p{Script=Arabic}\p{Script=Hebrew}\p{Script=Syriac}\p{Script=Thaana}\p{Script=Nko}\p{Script=Adlam}]/u;
const LETTER = /\p{L}/u;

function graphemes(text: string): string[] | null {
  const Seg = (Intl as unknown as { Segmenter?: new (l?: string, o?: { granularity: "grapheme" }) => { segment(s: string): Iterable<{ segment: string }> } }).Segmenter;
  return Seg ? Array.from(new Seg(undefined, { granularity: "grapheme" }).segment(text), (s) => s.segment) : null;
}

/** How a name is written. Any name the tour accepts (one line, up to 40 characters, any
 * script) has a way that draws it correctly. */
export function nameReveal(name: string): Reveal {
  const first = Array.from(name).find((ch) => LETTER.test(ch)) ?? "";
  const rtl = RTL.test(first);
  const units = graphemes(name);
  // No way to tell where one character ends: marks could be split from their letters.
  if (!units || !STANDALONE.test(name)) return { mode: "sweep", units: [name], rtl };
  return { mode: "letters", units, rtl };
}

export interface NamePlan {
  /** When the first letter appears (the firefly has flown to where the name starts). */
  start: number;
  /** From one letter to the next; the whole sweep takes `sweep`. */
  step: number;
  sweep: number;
  /** When the name lifts to its place beside the lamps. */
  lift: number;
  rtl: boolean;
}

/** The timing of the writing, inside the T.written it is given. */
export function namePlan(r: Reveal): NamePlan {
  const seen = r.mode === "letters" ? r.units.filter((u) => u.trim()).length : 1;
  const sweep = r.mode === "letters" ? Math.min(1500, Math.max(360, seen * 150)) : 1100;
  return { start: 500, step: r.mode === "letters" ? sweep / Math.max(1, seen) : sweep, sweep, lift: T.written - 800, rtl: r.rtl };
}

/** When each unit appears, in milliseconds from the start of the writing (a space takes no time). */
export function unitDelays(r: Reveal, plan: NamePlan = namePlan(r)): number[] {
  let n = 0;
  return r.units.map((u) => Math.round(plan.start + (u.trim() ? n++ : Math.max(0, n - 1)) * plan.step));
}

/** The size the name is written at: large, but always inside the screen. `natural` is its
 * width when set at 100 px. */
export function nameSize(natural: number, view: { w: number; h: number }): number {
  const want = Math.min(view.h * 0.2, 170);
  const fits = (view.w * 0.74 * 100) / Math.max(1, natural);
  return Math.round(Math.max(26, Math.min(want, fits)));
}

function round(n: number): number {
  return Math.round(n * 1000) / 1000;
}
