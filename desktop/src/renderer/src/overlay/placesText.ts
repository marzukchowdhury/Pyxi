// The places card (PlacesCard.tsx), the parts that are words and arithmetic: what a budget
// leaves once tax and tip are allowed for, how "open until 11 PM" reads and what the little
// clock shows, which places are lit for a given spoken sentence, and which pictures the card
// will draw. No drawing here, so it can be tested.
// (Only types are imported: the tests load it without the app around it.)
import type { Place, PlacesCard } from "../shared/protocol";

// ---------------------------------------------------------------- money

/** An amount as it reads: "$30", "C$18.50", "€12". `currency` may be a sign ("$", "C$") or a
 * code ("CAD"); a code this PC cannot name is written after the number ("30 XYZ"). */
export function money(amount: number, currency: string): string {
  const value = Number.isInteger(amount) ? String(amount) : amount.toFixed(2);
  const c = (currency ?? "").trim();
  if (!c) return value;
  if (/^[A-Z]{3}$/.test(c)) {
    try {
      const parts = new Intl.NumberFormat("en", { style: "currency", currency: c, currencyDisplay: "narrowSymbol" }).formatToParts(amount);
      const sign = parts.find((p) => p.type === "currency")?.value;
      if (sign && sign !== c) return `${sign}${value}`;
    } catch {
      /* not a currency this PC knows */
    }
    return `${value} ${c}`;
  }
  return `${c}${value}`;
}

/** What is allowed on top of a menu price for tax and tip: an estimate, and labelled as one. */
export const TAX_TIP = 0.25;

export interface Fit {
  price: number;
  /** The allowance for tax and tip on top of the price. */
  extra: number;
  total: number;
  /** The bar: the price's share of the budget, and the allowance's, each 0 to 1 and together
   * never more than 1 (a pick over the budget fills the bar and says by how much). */
  priceShare: number;
  extraShare: number;
  over: boolean;
  /** What is left of the budget, or how far over it is: never negative. */
  gap: number;
}

/** A pick's price against the budget, with tax and tip allowed for. null when there is nothing
 * to measure (no amount, or no budget). */
export function budgetFit(amount: number | undefined, budget: PlacesCard["budget"], rate = TAX_TIP): Fit | null {
  if (!budget || !(budget.amount > 0) || amount == null || !(amount > 0)) return null;
  const round = (n: number) => Math.round(n * 100) / 100;
  const extra = round(amount * rate);
  const total = round(amount + extra);
  const scale = Math.max(budget.amount, total);
  return {
    price: amount,
    extra,
    total,
    priceShare: amount / scale,
    extraShare: extra / scale,
    over: total > budget.amount,
    gap: round(Math.abs(budget.amount - total)),
  };
}

/** "$22.50 with tax and tip (estimate): $7.50 under your $30" in the card's own short words. */
export function fitLine(fit: Fit, budget: NonNullable<PlacesCard["budget"]>): string {
  const m = (n: number) => money(n, budget.currency);
  if (fit.over) return `About ${m(fit.total)} with tax and tip: ${m(fit.gap)} over`;
  return fit.gap === 0 ? `About ${m(fit.total)} with tax and tip: right on budget` : `About ${m(fit.total)} with tax and tip: ${m(fit.gap)} to spare`;
}

/** "Budget $30 per person" / "Budget $60 in all". */
export function budgetLine(budget: NonNullable<PlacesCard["budget"]>): string {
  const each = budget.per === "person" ? " per person" : budget.per === "total" ? " in all" : "";
  return `${money(budget.amount, budget.currency)}${each}`;
}

// ---------------------------------------------------------------- opening hours

/** "11 PM", "7:30 am", "23:00" as minutes into the day, or null. */
export function clockMinutes(text: string | undefined): number | null {
  const m = (text ?? "").trim().match(/^(\d{1,2})(?::(\d{2}))?\s*([ap])\.?\s?m?\.?$/i) ?? (text ?? "").trim().match(/^(\d{1,2}):(\d{2})()$/);
  if (!m) return null;
  let h = Number(m[1]);
  const min = Number(m[2] ?? 0);
  const half = m[3]?.toLowerCase();
  if (min > 59 || h > 24 || (half && (h < 1 || h > 12))) return null;
  if (half === "p" && h < 12) h += 12;
  if (half === "a" && h === 12) h = 0;
  return (h % 24) * 60 + min;
}

export interface Hours {
  /** The line beside the clock: "Open until 11 PM", "Closes in 40 min", "Closed, opens 7 AM". */
  text: string;
  state: "open" | "closing" | "closed";
  /** The clock: from now to when it closes (or opens), as shares of a 12-hour dial (0 at the
   * top, clockwise). null when no time is known: the clock is then just lit or unlit. */
  arc: { from: number; to: number } | null;
}

/** The hours of the day they asked about, in place of today's: "Saturday 9 am to 5 pm". */
export function dayHours(day: Place["day"]): Hours | null {
  const name = (day?.name ?? "").trim();
  if (!name) return null;
  const hours = (day?.hours ?? "").trim();
  if (!hours) return { text: `${name} hours not checked`, state: "closing", arc: null };
  return { text: `${name}: ${hours}`, state: hours === "closed" ? "closed" : "open", arc: null };
}

/** How a place's opening reads at `now` (minutes into the day). null when nothing is known. */
export function hoursOf(open: Place["open"], now: number): Hours | null {
  if (!open || typeof open.now !== "boolean") return null;
  const dial = (min: number) => ((min % 720) + 720) % 720 / 720;
  const until = (to: number | null) => (to == null ? null : (to - now + 1440) % 1440); // minutes from now
  if (open.now) {
    const left = until(clockMinutes(open.until));
    const arc = left == null ? null : { from: dial(now), to: dial(now) + Math.min(left, 720) / 720 };
    if (left != null && left <= 60) return { text: left <= 1 ? "Closing now" : `Closes in ${left} min`, state: "closing", arc };
    return { text: openLine(open.until), state: "open", arc };
  }
  const wait = until(clockMinutes(open.opens));
  const arc = wait == null ? null : { from: dial(now), to: dial(now) + Math.min(wait, 720) / 720 };
  const opens = (open.opens ?? "").trim();
  return { text: !opens ? "Closed now" : /^(opens|closed)\b/i.test(opens) ? cap(opens) : `Closed, opens ${opens}`, state: "closed", arc };
}

/** "Open until 2 p.m.", and a page's own words when they are not a time: "Open 24 hours",
 * never "Open until Open 24 hours". */
function openLine(until: string | undefined): string {
  const said = (until ?? "").trim();
  if (!said) return "Open now";
  if (/24\s*h|all day|around the clock/i.test(said)) return "Open 24 hours";
  if (/^(open|closes)\b/i.test(said)) return cap(said);
  return `Open until ${said}`;
}

function cap(s: string): string {
  return s.charAt(0).toUpperCase() + s.slice(1);
}

// ---------------------------------------------------------------- what shows when

export type PlaceTone = "waiting" | "live" | "said";

/**
 * How each place reads while Pyxi talks the card through. The whole card is there from the
 * start. A place with a `step` lights when that sentence starts (`said` holds the sentences
 * started so far); a place with none is lit from the start, and so is everything when no place
 * has a step at all. The place whose sentence is the latest one is "live" while Pyxi is still
 * talking. Once she has stopped (`settled`) nothing is left dim.
 */
export function placeTones(places: Pick<Place, "step">[], said: number[], talking: boolean, settled: boolean): PlaceTone[] {
  const stepped = places.some((p) => typeof p.step === "number");
  const latest = said.length ? Math.max(...said) : -1;
  // The newest sentence that has a place of its own: sentences in between (an aside) do not
  // take the light off the place being talked about.
  const steps = places.map((p) => p.step).filter((s): s is number => typeof s === "number" && s <= latest);
  const current = steps.length ? Math.max(...steps) : -1;
  return places.map((p) => {
    if (!stepped || typeof p.step !== "number" || settled) return "said";
    if (p.step > latest) return "waiting";
    return talking && p.step === current ? "live" : "said";
  });
}

/**
 * Which ticket is open (its picks, its budget bars, all its buttons); the others are folded to
 * one line each, so the whole card is in view at once. The one they chose by clicking, while
 * Pyxi is not on another; else the one Pyxi is on; else the top pick; else the first. A place
 * still waiting is never opened ahead of the voice.
 */
export function openTicket(places: Pick<Place, "id" | "focus">[], tones: PlaceTone[], chosen: string | null): number {
  const live = tones.indexOf("live");
  if (live >= 0) return live;
  const picked = places.findIndex((p) => p.id === chosen);
  if (picked >= 0) return picked;
  const reached = (i: number) => tones[i] !== "waiting";
  const focus = places.findIndex((p, i) => p.focus && reached(i));
  if (focus >= 0) return focus;
  const first = places.findIndex((_, i) => reached(i));
  return first >= 0 ? first : 0;
}

/** How many places have been reached, for the tab's "2 of 3". */
export function saidCount(tones: PlaceTone[]): number {
  return tones.filter((t) => t !== "waiting").length;
}

// ---------------------------------------------------------------- pictures, names, numbers

/**
 * The picture the card will draw, or null (the card then draws the place's own tile instead: no
 * empty frame, no broken-image box). The overlay never loads a picture from the web: only one
 * handed over as data, or one the brain on this PC serves.
 */
export function photoSrc(src: string | undefined, brainOrigin = "http://127.0.0.1"): string | null {
  if (!src) return null;
  if (/^data:image\/(jpeg|png|webp);base64,[A-Za-z0-9+/=]+$/.test(src)) return src;
  try {
    const url = new URL(src);
    const brain = new URL(brainOrigin);
    return url.protocol === "http:" && url.hostname === brain.hostname && url.hostname === "127.0.0.1" ? url.toString() : null;
  } catch {
    return null;
  }
}

/** One or two letters for a place's tile when it has no picture: "Marigold Cafe" -> "MC". */
export function initials(name: string): string {
  const words = name.replace(/[^\p{L}\p{N}\s]/gu, " ").split(/\s+/).filter(Boolean);
  return (words.length > 1 ? words[0][0] + words[1][0] : (words[0] ?? "?").slice(0, 2)).toUpperCase();
}

/** "296" -> "296", 12400 -> "12.4k": the review count beside the stars. */
export function reviewCount(n: number | undefined): string {
  if (n == null || !(n >= 0)) return "";
  return n >= 10000 ? `${(n / 1000).toFixed(n >= 100000 ? 0 : 1).replace(/\.0$/, "")}k` : String(Math.round(n));
}

/** Where a pick comes from, said honestly. */
export function pickSource(from: string | undefined): string {
  return from === "menu" ? "On the menu" : from === "reviews" ? "Praised in reviews" : "";
}

/** A phone number as digits to copy or dial; null if it is not one. */
export function phoneDigits(phone: string | undefined): string | null {
  const d = (phone ?? "").replace(/[^\d+]/g, "");
  return d.replace(/\D/g, "").length >= 7 ? d : null;
}

/** The card as it can be trusted: at most five places that have a name, at most three picks
 * each, at most one top pick. Anything else the brain sent is left out, never drawn broken. */
export function tidyPlaces(card: PlacesCard): Place[] {
  let focused = false;
  const seen = new Set<string>();
  const out: Place[] = [];
  for (const p of Array.isArray(card.places) ? card.places : []) {
    const name = typeof p?.name === "string" ? p.name.trim() : "";
    const id = String(p?.id ?? name);
    if (!name || seen.has(id)) continue;
    seen.add(id);
    const focus: boolean = !!p.focus && !focused;
    if (focus) focused = true;
    out.push({ ...p, id, name, focus, picks: (Array.isArray(p.picks) ? p.picks : []).filter((k) => typeof k?.name === "string" && k.name.trim()).slice(0, 3) });
    if (out.length === 5) break;
  }
  return out;
}
