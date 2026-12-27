// What a card's lines are, read from the words the brain already sends: a figure, a ranking, a
// name and its value, a rating, a comparison. The cards draw each as what it is (cardKit.tsx).
// Nothing is guessed that the words do not say; a line that is just a sentence stays a sentence.
// (Nothing is imported here: the tests load it without the app around it.)

/** A number found in a line, as it was written and as a value. */
export interface Figure {
  /** What comes before it, without the colon: "West", "Cheaper pick: Tessel Go". */
  label: string;
  /** The figure as written: "CA$2,130", "4.7 stars", "12%". */
  figure: string;
  value: number;
  /** What kind of number it is, so only like is compared with like: "$", "%", "stars", "". */
  unit: string;
  /** What comes after it: "total", "most units", "ships Friday". */
  rest: string;
}

const DIGITS = /\d(?:[\d,]*\d)?(?:\.\d+)?/;
const NUMBER = /(?:\b[A-Z]{1,3})?[$€£¥₹]\s?\d(?:[\d,]*\d)?(?:\.\d+)?\s?(?:k|m|bn|million|billion)?\b|\d(?:[\d,]*\d)?(?:\.\d+)?\s?(?:%|[a-zA-Z]{1,10})?/;
const SCALE: Record<string, number> = { k: 1e3, m: 1e6, bn: 1e9, million: 1e6, billion: 1e9 };
// Words after a number that are not what it counts.
const NOT_UNITS = new Set(["and", "or", "of", "to", "in", "on", "at", "for", "from", "the", "a", "an", "is", "are", "was", "per", "with", "by", "than", "out", "more", "less", "vs", "am", "pm", "st", "nd", "rd", "th"]);
const MONTHS = /^(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)/i;

/** A length of time in hours and minutes: "30h 40m", "2 hours 15 minutes", "30h10". */
const DURATION = /(\d{1,4})\s?h(?:(?:ou)?rs?)?\.?(?:\s?(\d{1,2})\s?m(?:in(?:ute)?s?)?\b|(\d{2})\b)/i;

const tidy = (s: string) => {
  const t = s.replace(/^[\s,;:.\-–(]+|[\s,;:\-–(]+$/g, "").trim();
  // "(25 rows), highest": without its opening bracket, the closing one goes too.
  return t.includes(")") && !t.includes("(") ? t.replace(")", "") : t;
};

/** The first figure in a line that has a name before it ("West: CA$2,130 total"), or null.
 * A line that starts with its number, a date, or a line with no number is not a figure line. */
export function figureOf(text: string): Figure | null {
  const colon = text.match(/^(.{1,48}?)(?::\s+|\s+[-–]\s+)(.+)$/);
  const head = colon ? colon[1] : "";
  const body = colon ? colon[2] : text;
  const long = DURATION.exec(body);
  if (long && head && !tidy(body.slice(0, long.index))) {
    const minutes = Number(long[2] ?? long[3]);
    if (minutes < 60) return { label: head, figure: `${long[1]}h ${minutes}m`, value: Number(long[1]) + minutes / 60, unit: "h", rest: tidy(body.slice(long.index + long[0].length)) };
  }
  const m = NUMBER.exec(body);
  if (!m) return null;
  const before = body.slice(0, m.index);
  const label = tidy(colon ? (tidy(before) ? `${head}: ${tidy(before)}` : head) : before);
  if (!label || /\d/.test(label.replace(head, ""))) return null; // a second number before it: not a simple figure
  let figure = m[0].trim();
  const money = /[$€£¥₹]/.exec(figure)?.[0] ?? "";
  const digits = DIGITS.exec(figure)![0];
  let word = figure.slice(figure.indexOf(digits) + digits.length).trim().toLowerCase();
  let value = Number(digits.replace(/,/g, ""));
  if (!Number.isFinite(value)) return null;
  // A time of day is not a figure to compare ("Opens: 9:30", "Closes: 5 pm").
  if (body[m.index + m[0].indexOf(digits) + digits.length] === ":" || word === "am" || word === "pm") return null;
  let unit = money;
  if (money) {
    if (SCALE[word]) value *= SCALE[word];
  } else if (word === "%") unit = "%";
  else if (SCALE[word]) {
    // "5.2k stars", "1.4 million downloads": the count written short, and what it counts after it.
    value *= SCALE[word];
    const counted = /^\s*([a-z]{3,14})\b/i.exec(body.slice(m.index + m[0].length));
    if (counted && !NOT_UNITS.has(counted[1].toLowerCase())) {
      unit = counted[1].toLowerCase().replace(/s$/, "");
      // "star" is a rating out of five everywhere here; thousands of them are a count.
      if (unit === "star") unit = "starred";
      return { label, figure, value, unit, rest: tidy(body.slice(m.index + m[0].length)) };
    }
  }
  else if (word && !NOT_UNITS.has(word) && !MONTHS.test(word)) unit = word.replace(/s$/, "");
  else if (word) {
    // "3 March", "4 of 5": the word belongs to the sentence, not to the number.
    if (MONTHS.test(word)) return null;
    figure = digits;
    word = "";
  }
  const rest = tidy(body.slice(m.index + (word || money ? m[0].length : m[0].indexOf(digits) + digits.length)));
  return { label, figure, value, unit, rest };
}

export interface Ranking {
  /** For each line given: its figure when it is part of the ranking, else null. */
  rows: (Figure | null)[];
  /** The largest value: every bar is a share of it. */
  top: number;
  /** The row to mark: the one the card leads with when it is the largest or the smallest (the
   * brain leads with its pick), else the largest. */
  marked: number;
}

/** The longest name a bar is drawn behind. */
const LONGEST_NAME = 44;
/** Things there is no virtue in having the fewest of. */
const COUNTS = new Set(["starred", "star", "download", "user", "follower", "review", "rating", "view", "install", "like", "vote", "fork", "member"]);

/** Two or more lines that carry the same kind of figure are a ranking: each gets a bar to compare
 * by. null when there is nothing to compare (fewer than two, or apples and pears). */
export function rankingOf(texts: string[], focus: number | null = null): Ranking | null {
  // "Build: $2,400 vs $2,950" is two figures side by side, never one with a bar of its own.
  const found = texts.map((t) => (factShape(t).kind === "versus" ? null : figureOf(t)));
  const counts = new Map<string, number>();
  for (const f of found) if (f) counts.set(f.unit, (counts.get(f.unit) ?? 0) + 1);
  let unit: string | null = null;
  // Bare numbers ("Row 4: 12") need three alike before they are taken for a ranking.
  for (const [u, n] of counts) if (n >= (u ? 2 : 3) && (unit === null || n > counts.get(unit)!)) unit = u;
  if (unit === null) return null;
  const rows = found.map((f) => (f && f.unit === unit && f.value >= 0 ? f : null));
  const at = rows.map((f, i) => (f ? i : -1)).filter((i) => i >= 0);
  if (at.length < 2) return null;
  const values = at.map((i) => rows[i]!.value);
  const top = Math.max(...values);
  if (!(top > 0)) return null;
  // A sentence is not a name to put on a bar: drawn over it, the words change colour half way.
  if (at.some((i) => rows[i]!.label.length > LONGEST_NAME)) return null;
  const first = at[0];
  const lead = rows[first]!.value;
  // The smallest can be the pick by its price or its time; the fewest stars or downloads never is.
  const extreme = lead === top || (lead === Math.min(...values) && !COUNTS.has(unit));
  const marked = focus != null && rows[focus] ? focus : extreme ? first : at[values.indexOf(top)];
  return { rows, top, marked };
}

/** How long a row's bar is, 0 to 1. Never so short it cannot be seen. */
export function barShare(value: number, top: number): number {
  return top > 0 ? Math.max(0.04, Math.min(1, value / top)) : 0;
}

const TIME = /^(?:week\b|wk\b|day\b|q[1-4]\b|mon|tue|wed|thu|fri|sat|sun|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|(?:19|20)\d\d\b|\d{1,2}(?:st|nd|rd|th)?\s(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec))/i;

export interface Series {
  /** What every label begins with, said once: "Week of". */
  lead: string;
  names: string[];
}

/** Are these lines the same thing over time (weeks, months, years)? Then they are drawn as
 * columns, left to right, and not as a list of winners. */
export function seriesOf(r: Ranking): Series | null {
  const figs = r.rows;
  if (figs.length < 2 || figs.length > 8 || figs.some((f) => !f || f.unit === "star")) return null;
  const names = figs.map((f) => f!.label);
  if (!names.every((n) => TIME.test(n))) return null;
  const words = names.map((n) => n.split(" "));
  let same = 0;
  while (words.every((w) => w.length > same + 1 && w[same] === words[0][same])) same += 1;
  return { lead: words[0].slice(0, same).join(" "), names: words.map((w) => w.slice(same).join(" ")) };
}

/** What follows a figure, without what the drawing already says (which one is the highest). */
export const restOf = (f: Figure) => tidy(f.rest.replace(/,?\s*(?:the )?(?:highest|lowest)\b/i, ""));

/** Two or three short "name: value" facts read as tiles: the value large, its name under it.
 * What follows a comma in the value is its small print ("2:40 pm, Toronto"). null otherwise. */
export function tilesOf(facts: string[]): { label: string; value: string; more: string }[] | null {
  if (facts.length < 2 || facts.length > 3) return null;
  const out = facts.map((f) => {
    const s = factShape(f);
    if (s.kind !== "pair") return null;
    const [value, ...more] = s.value.split(/,\s+/);
    return { label: s.label, value, more: more.join(", ") };
  });
  return out.every((t) => t && t.value.length <= 9 && t.more.length <= 16 && t.label.length <= 14) ? (out as { label: string; value: string; more: string }[]) : null;
}

/** The head of a card: its title, the one figure to see from across the room, and what that
 * figure is. */
export interface Hero {
  title: string;
  big: string;
  beside: string;
}

export function heroOf(title: string, figure: string | null, own = false): Hero {
  const name = title.trim();
  // How a sheet's answer is worded (src/pyxi/agents/sheet_ask.py).
  const top = name.match(/^(.+?): (highest|lowest) is (.+) with ([^\s]+?)\.?$/i);
  if (top) return { title: top[1], big: top[4], beside: `${top[3]}, the ${top[2].toLowerCase()}` };
  const all = name.match(/^((?:Total )?(.+?)(?: by \w+)?(?: where .+)?): ([\d.,]+) in all(?:, which is (\S+) at (.+?))?\.?$/i);
  if (all) return all[4] ? { title: all[1], big: all[4], beside: `${all[3]} ${all[2]} at ${all[5].replace(/ each$/, "")}` } : { title: all[1], big: all[3], beside: "in all" };
  if (figure) {
    const two = name.match(/^(.{3,48}?): (.{1,18})$/);
    return two && /\d/.test(two[2]) && two[2] !== figure ? { title: two[1], big: figure, beside: two[2] } : { title: name, big: figure, beside: "" };
  }
  const f = own ? figureOf(name) : null;
  return f ? { title: f.label, big: f.figure, beside: f.rest } : { title: name, big: "", beside: "" };
}

export type FactShape =
  | { kind: "rating"; value: number; of: number; text: string }
  | { kind: "versus"; label: string; left: string; right: string }
  | { kind: "pair"; label: string; value: string }
  | { kind: "plain"; text: string };

/** One fact on an answer card, as what it is. */
export function factShape(text: string): FactShape {
  const rating = text.match(/^\s*(\d(?:\.\d+)?)\s*(?:out of|\/)\s*(5|10)\b\s*(?:stars?)?[\s,]*(.*)$/i);
  if (rating && Number(rating[1]) <= Number(rating[2])) return { kind: "rating", value: Number(rating[1]), of: Number(rating[2]), text: tidy(rating[3]) };
  // "4.5 stars from 41,200 ratings", "4.7 stars on Google": how a pick's rating is usually said.
  const stars = text.match(/^\s*(\d(?:\.\d+)?)\s*stars?\b[\s,]*(.*)$/i);
  if (stars && Number(stars[1]) <= 5) return { kind: "rating", value: Number(stars[1]), of: 5, text: tidy(stars[2]) };
  const pair = text.match(/^([^:]{2,28}):\s+(\S.*)$/);
  if (pair && !/^https?$/i.test(pair[1])) {
    const versus = pair[2].match(/^(.+?)\s+(?:vs\.?|versus)\s+(.+)$/i);
    if (versus) return { kind: "versus", label: pair[1].trim(), left: versus[1].trim(), right: versus[2].trim() };
    return { kind: "pair", label: pair[1].trim(), value: pair[2].trim() };
  }
  return { kind: "plain", text };
}

/** The two things a card compares, from its title ("Renting or buying", "Aria vs Go"), for the
 * heads of a two-column table. null when the title does not name two. */
export function versusHeads(title: string): [string, string] | null {
  const m = title.match(/^(.{2,24}?)\s+(?:vs\.?|versus|or)\s+(.{2,24})$/i);
  return m ? [m[1].trim(), m[2].trim()] : null;
}

/** A point on the cue card: not said yet, being said now, or said. */
export type Tone = "waiting" | "live" | "said";

/**
 * How each point reads while Pyxi talks the card through. The whole card is on screen from the
 * start; a point lights as it is spoken and stays lit. Once Pyxi has stopped (`settled`), nothing
 * is left dim: a point she never got to (she was interrupted) can still be read.
 */
export function toneOf(n: number, revealed: number[], speaking: boolean, settled: boolean): Tone {
  const at = revealed.indexOf(n);
  if (at < 0) return settled ? "said" : "waiting";
  return speaking && !settled && at === revealed.length - 1 ? "live" : "said";
}

/** Quiet this long with nothing else going on, and Pyxi has finished talking the card through. */
export const SETTLE_MS = 1200;
/** Quiet this long while Pyxi is busy with something else (thinking, using the mouse, hearing
 * them out): the card is not being read aloud now, so it is not left dim meanwhile. */
export const SETTLE_ANYWAY_MS = 6000;
/** A card that has only just arrived is not "finished": Pyxi has yet to start on it. */
const JUST_ARRIVED_MS = 2500;

/** Where a cue card stands, at one look. */
export interface CardQuiet {
  /** Pyxi is saying something now (aloud, or silently when muted: the words still take their time). */
  talking: boolean;
  /** Nothing is going on at all (not thinking, not listening, not acting). */
  idle: boolean;
  /** How long it has been since Pyxi last said anything while this card was up (ms). */
  quietMs: number;
  /** How long the card has been on screen (ms). */
  shownMs: number;
  /** How many of its points have been said. */
  revealed: number;
}

/**
 * Has Pyxi finished with the card, so that every point (and every mark) is shown in full?
 * `was`: whether it had, and how many points had been said when it did.
 *
 * It settles a moment after the talking stops, whether or not every point was said: muted, a
 * reply with fewer sentences than the card has points, an interruption. It also settles when
 * the card is not read aloud at all. Once settled it stays settled through anything that is not
 * about the card; only Pyxi saying a point she had not said yet takes it back to being talked
 * through, and it settles again when she stops.
 */
export function settledNext(was: { settled: boolean; saidThen: number }, q: CardQuiet): boolean {
  if (was.settled) return !(q.talking && q.revealed > was.saidThen);
  if (q.talking) return false;
  if (q.revealed === 0 && q.shownMs <= JUST_ARRIVED_MS) return false;
  return q.quietMs > (q.idle ? SETTLE_MS : SETTLE_ANYWAY_MS);
}

/** The points to show as said: the ones Pyxi has said, or all of them once she has finished. */
export function litPoints(all: number[], revealed: number[], settled: boolean): number[] {
  return settled ? [...new Set([...revealed, ...all])] : revealed;
}
