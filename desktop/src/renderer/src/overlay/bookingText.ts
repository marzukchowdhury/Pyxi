// The booking cards (BookingCard.tsx), the parts that are words.
import type { BookingCard, BookingPlace } from "../shared/protocol";

/** At most four places, each with a name and somewhere to go. */
export function tidyBooking(card: BookingCard): BookingPlace[] {
  return (Array.isArray(card.items) ? card.items : []).filter((p) => p && p.id && p.ask && p.name?.trim() && (p.book_url || p.site_url)).slice(0, 4);
}

const DAYS = ["sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday"];

/** The page of the calendar they mean, for the card's corner: "tomorrow afternoon" on the 24th is
 *  FRI 25. Null when the words name no day we can be sure of. */
export function calendarLeaf(when: string | undefined, now: Date): { day: string; date: number } | null {
  const said = (when ?? "").toLowerCase();
  const leaf = (d: Date) => ({ day: DAYS[d.getDay()].slice(0, 3).toUpperCase(), date: d.getDate() });
  const exact = dateIn(said);
  if (exact) return leaf(exact);
  let ahead = -1;
  if (/\bday after tomorrow\b/.test(said)) ahead = 2;
  else if (/\btomorrow\b/.test(said)) ahead = 1;
  else if (/\b(today|tonight|this (morning|afternoon|evening))\b/.test(said)) ahead = 0;
  else if (!/\b(next|or|every|between|to)\b|\d(st|nd|rd|th)\b/.test(said)) {
    const named = DAYS.filter((d) => new RegExp(`\\b${d}\\b`).test(said));
    if (named.length === 1) ahead = (DAYS.indexOf(named[0]) - now.getDay() + 7) % 7 || 7;
  }
  if (ahead < 0) return null;
  return leaf(new Date(now.getFullYear(), now.getMonth(), now.getDate() + ahead));
}

const MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"];
const WRITTEN = /\b(?:(?:sun|mon|tue|wed|thu|fri|sat)[a-z]*,?\s+)?(\d{1,2}) (jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?,? (\d{4})\b/i;

/** The one date written out in full, "Fri 25 Dec 2026" (how Pyxi passes a day on) or 2026-12-25. */
function dateIn(said: string): Date | null {
  const w = WRITTEN.exec(said), iso = /\b(\d{4})-(\d\d)-(\d\d)\b/.exec(said);
  const [y, m, d] = w ? [+w[3], MONTHS.indexOf(w[2].toLowerCase()), +w[1]] : iso ? [+iso[1], +iso[2] - 1, +iso[3]] : [0, 0, 0];
  const date = new Date(y, m, d);
  return y && date.getMonth() === m && date.getDate() === d ? date : null;
}

/** The day as a person says it: "Friday afternoon", not "Fri 25 Dec 2026, afternoon". */
export function whenLine(when: string | undefined): string {
  const said = when?.trim() ?? "", date = dateIn(said);
  if (!date) return said;
  const name = DAYS[date.getDay()], day = name[0].toUpperCase() + name.slice(1);
  const rest = said.replace(WRITTEN, "").replace(/\b\d{4}-\d\d-\d\d\b/, "").replace(/\([^)]*\)/g, "").replace(/,\s*[\p{L} ]+ time\s*$/iu, "").replace(/\b(?:today|tomorrow)\b/gi, "").replace(/\s+(?=,|\s)/g, "").replace(/^[\s,]+|[\s,]+$/g, "");
  return !rest ? day : /^(morning|afternoon|evening|night)$/i.test(rest) ? `${day} ${rest.toLowerCase()}` : `${day}, ${rest}`;
}

export type Drawing = "scissors" | "tooth" | "wrench" | "eye" | "paw" | "ticket" | "leaf" | "cross" | "plate" | "calendar";
const DRAWN: [Drawing, RegExp][] = [
  ["paw", /\b(dog|cat|pet|vet|puppy|kitten|grooming)/],
  ["scissors", /hair|barber|\bcut\b|salon|beard|\bshave/],
  ["tooth", /dent|teeth|tooth|orthodon/],
  ["eye", /\beyes?\b|optom|vision|glasses|contact lens/],
  ["wrench", /\bcar\b|\boil\b|tyre|tire|mechanic|repair|brake|detailing/],
  ["leaf", /massage|\bspa\b|facial|nails?\b|manicure|pedicure|yoga|wax/],
  ["cross", /doctor|clinic|check-?up|physio|chiro|therap|vaccin|flu shot/],
  ["ticket", /movie|film|cinema|ticket|show|concert|bowling|seats?\b/],
  ["plate", /table|dinner|lunch|brunch|restaurant/],
];

/** What is drawn on a ticket whose place has no picture of its own. */
export function drawingFor(what: string | undefined): Drawing {
  const said = (what ?? "").toLowerCase();
  return DRAWN.find(([, words]) => words.test(said))?.[0] ?? "calendar";
}
