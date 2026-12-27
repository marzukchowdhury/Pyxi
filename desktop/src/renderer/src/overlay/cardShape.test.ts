import { describe, expect, it } from "vitest";
import { barShare, type CardQuiet, factShape, figureOf, litPoints, rankingOf, SETTLE_ANYWAY_MS, SETTLE_MS, settledNext, heroOf, restOf, seriesOf, tilesOf, toneOf, versusHeads } from "./cardShape";

/** A cue card lived through, one look every 200 ms as the card itself does: what was lit when. */
function live(points: number[], script: (ms: number) => { talking: boolean; idle: boolean; revealed: number[] }, forMs: number) {
  const was = { settled: false, saidThen: 0 };
  let quietSince = -1;
  const seen: { ms: number; tones: string[] }[] = [];
  for (let ms = 0; ms <= forMs; ms += 200) {
    const now = script(ms);
    if (now.talking) quietSince = -1;
    else if (quietSince < 0) quietSince = ms;
    const q: CardQuiet = { talking: now.talking, idle: now.idle, quietMs: quietSince < 0 ? 0 : ms - quietSince, shownMs: ms, revealed: now.revealed.length };
    const next = settledNext(was, q);
    if (next && !was.settled) was.saidThen = now.revealed.length;
    was.settled = next;
    seen.push({ ms, tones: points.map((n) => toneOf(n, now.revealed, now.talking, next)) });
  }
  return seen;
}
const at = (seen: { ms: number; tones: string[] }[], ms: number) => seen.find((s) => s.ms === ms)!.tones;
const allSaid = (tones: string[]) => tones.every((t) => t === "said");

describe("a cue card that is not read aloud point by point is never left dim", () => {
  const POINTS = [1, 2, 3, 4, 5];
  it("fewer sentences than points: every point is lit a moment after Pyxi stops", () => {
    // Two sentences, each two seconds, for a card of five points.
    const seen = live(POINTS, (ms) => ({ talking: ms < 4000, idle: ms >= 4000, revealed: ms < 2000 ? [1] : [1, 2] }), 8000);
    expect(at(seen, 1000)).toEqual(["live", "waiting", "waiting", "waiting", "waiting"]);
    expect(at(seen, 3000)).toEqual(["said", "live", "waiting", "waiting", "waiting"]);
    expect(allSaid(at(seen, 4000 + SETTLE_MS + 200))).toBe(true);
    expect(allSaid(at(seen, 8000))).toBe(true);
  });
  it("muted: the words take their time in silence, then every point is lit", () => {
    // Muted, a line still counts as being said for as long as it would have taken (shared/audio.ts).
    const seen = live(POINTS, (ms) => ({ talking: ms >= 400 && ms < 3000, idle: ms >= 3000, revealed: ms >= 400 ? [1] : [] }), 6000);
    expect(allSaid(at(seen, 3000 + SETTLE_MS + 200))).toBe(true);
  });
  it("nothing said at all: the card is given a moment, then shown in full", () => {
    const seen = live(POINTS, () => ({ talking: false, idle: true, revealed: [] }), 5000);
    expect(at(seen, 1400)).toEqual(["waiting", "waiting", "waiting", "waiting", "waiting"]);
    expect(allSaid(at(seen, 2600))).toBe(true);
  });
  it("Pyxi busy with something else after two points: lit after a short while, not at the end of the job", () => {
    const seen = live(POINTS, (ms) => ({ talking: ms < 2000, idle: false, revealed: [1, 2] }), 12000);
    expect(allSaid(at(seen, 2000 + SETTLE_MS + 200))).toBe(false); // she may only be drawing breath
    expect(allSaid(at(seen, 2000 + SETTLE_ANYWAY_MS + 200))).toBe(true);
  });
  it("stays lit through later talk that is not about the card", () => {
    const seen = live(POINTS, (ms) => ({ talking: ms < 2000 || (ms >= 6000 && ms < 8000), idle: (ms >= 2000 && ms < 6000) || ms >= 8000, revealed: [1, 2] }), 9000);
    expect(allSaid(at(seen, 5000))).toBe(true);
    expect(allSaid(at(seen, 7000))).toBe(true); // talking again: nothing goes dim, nothing shows as being said
  });
  it("goes back to being talked through only when she says a point she had not said, and settles again", () => {
    // The card settled before the voice was ready; then she talks it through after all.
    const seen = live(POINTS, (ms) => ({ talking: ms >= 5000 && ms < 9000, idle: ms < 5000 || ms >= 9000, revealed: ms < 5000 ? [] : ms < 7000 ? [1] : [1, 2] }), 12000);
    expect(allSaid(at(seen, 4000))).toBe(true);
    expect(at(seen, 6000)).toEqual(["live", "waiting", "waiting", "waiting", "waiting"]);
    expect(at(seen, 8000)).toEqual(["said", "live", "waiting", "waiting", "waiting"]);
    expect(allSaid(at(seen, 9000 + SETTLE_MS + 200))).toBe(true);
  });
  it("never calls a card finished while Pyxi is talking it through", () => {
    expect(settledNext({ settled: false, saidThen: 0 }, { talking: true, idle: false, quietMs: 0, shownMs: 60000, revealed: 2 })).toBe(false);
  });
});

describe("litPoints: the marks, sketches and picture tags that come with the points", () => {
  it("is what has been said while Pyxi is talking", () => {
    expect(litPoints([1, 2, 3], [2], false)).toEqual([2]);
  });
  it("is every point once she has finished, the said ones first and none twice", () => {
    expect(litPoints([1, 2, 3], [2], true)).toEqual([2, 1, 3]);
    expect(litPoints([1, 2, 3], [], true)).toEqual([1, 2, 3]);
  });
});

describe("figureOf: a line that carries a figure", () => {
  it("reads a name, its figure and what follows", () => {
    expect(figureOf("West: CA$2,130 total")).toEqual({ label: "West", figure: "CA$2,130", value: 2130, unit: "$", rest: "total" });
    expect(figureOf("South: $1,185, most units")).toMatchObject({ label: "South", figure: "$1,185", value: 1185, rest: "most units" });
  });
  it("keeps a name that comes before the figure, and the unit it counts in", () => {
    expect(figureOf("Top pick: Marigold Cafe, 4.7 stars")).toMatchObject({ label: "Top pick: Marigold Cafe", figure: "4.7 stars", value: 4.7, unit: "star" });
    expect(figureOf("Share: 12%")).toMatchObject({ value: 12, unit: "%" });
    expect(figureOf("Fjell Stand 2: $429, ships Monday")).toMatchObject({ label: "Fjell Stand 2", value: 429, rest: "ships Monday" });
  });
  it("is not fooled by a sentence, a date or a time of day", () => {
    expect(figureOf("All three hold two monitors.")).toBeNull();
    expect(figureOf("4.8 out of 5 stars from 412 ratings")).toBeNull(); // nothing names it
    expect(figureOf("Order placed: 3 March")).toBeNull();
    expect(figureOf("Opens: 9:30")).toBeNull();
    expect(figureOf("Closes: 5 pm")).toBeNull();
  });
  it("scales thousands and millions", () => {
    expect(figureOf("Revenue: $2.5m")?.value).toBe(2_500_000);
  });
});

describe("rankingOf: lines to compare by a bar", () => {
  // Live, 27 December: a card of four projects with their stars drew a bar through each sentence, and lit the one with the fewest.
  it("draws no bar through a sentence, and never lights the fewest of a count", () => {
    expect(rankingOf(["OpenUltron: voice assistant that operates Windows and Android devices, 5.2k stars", "OpenSky: controls your computer by voice or text via ChatGPT or Gemini, 9.0k stars"])).toBeNull();
    const r = rankingOf(["OpenUltron: 5.2k stars", "OpenSky: 9.0k stars", "Hush: 950 stars"].slice(0, 2))!;
    expect(r.marked).toBe(1);
    expect(r.rows.map((f) => f!.value)).toEqual([5200, 9000]);
    expect(rankingOf(["Oakline Rise: $389", "Fjell Stand 2: $429"])!.marked).toBe(0); // the cheapest still can be
  });
  const regions = ["West: $2,130 total", "East: $1,611", "North: $1,260", "South: $1,185, most units"];
  it("ranks lines that carry the same kind of figure, and marks the one the card leads with", () => {
    const r = rankingOf(regions)!;
    expect(r.top).toBe(2130);
    expect(r.marked).toBe(0);
    expect(r.rows.map((f) => f?.value)).toEqual([2130, 1611, 1260, 1185]);
  });
  it("marks the leading line when it is the smallest too (the cheapest pick comes first)", () => {
    expect(rankingOf(["Oakline Rise: $389, ships Friday", "Fjell Stand 2: $429", "Brightwork Lift: $512"])!.marked).toBe(0);
  });
  it("marks the largest when the leading line is neither end", () => {
    expect(rankingOf(["East: $1,611", "West: $2,130", "South: $1,185"])!.marked).toBe(1);
  });
  it("lets the brain say which one matters", () => {
    expect(rankingOf(regions, 2)!.marked).toBe(2);
  });
  it("leaves plain sentences out of the ranking, and keeps their place", () => {
    const r = rankingOf(["Oakline Rise: $389", "All three hold two monitors.", "Fjell Stand 2: $429"])!;
    expect(r.rows[1]).toBeNull();
    expect(r.rows[2]?.value).toBe(429);
  });
  it("does not compare apples and pears, or a single figure", () => {
    expect(rankingOf(["Price: $48.95", "Rating: 4.8 stars"])).toBeNull();
    expect(rankingOf(["West: $2,130", "It sold the fewest units."])).toBeNull();
    expect(rankingOf(["Row: 4", "Column: 7"])).toBeNull(); // two bare numbers are not a ranking
  });
  it("gives every bar a share of the largest, never too short to see", () => {
    expect(barShare(2130, 2130)).toBe(1);
    expect(barShare(1065, 2130)).toBe(0.5);
    expect(barShare(1, 2130)).toBe(0.04);
  });
});

describe("factShape: a fact drawn as what it is", () => {
  it("knows a rating", () => {
    expect(factShape("4.8 out of 5 stars from 412 ratings")).toEqual({ kind: "rating", value: 4.8, of: 5, text: "from 412 ratings" });
    expect(factShape("4.5 stars from 41,200 ratings")).toEqual({ kind: "rating", value: 4.5, of: 5, text: "from 41,200 ratings" });
    expect(factShape("7 stars hotel")?.kind).not.toBe("rating");
  });
  it("knows a name and its value", () => {
    expect(factShape("Reviews checked: Soundbench, Quiet Guide")).toEqual({ kind: "pair", label: "Reviews checked", value: "Soundbench, Quiet Guide" });
  });
  it("knows two sides of a comparison", () => {
    expect(factShape("Battery: 30 hours vs 22 hours")).toEqual({ kind: "versus", label: "Battery", left: "30 hours", right: "22 hours" });
    expect(versusHeads("Aria vs Go")).toEqual(["Aria", "Go"]);
    expect(versusHeads("Renting or buying")).toEqual(["Renting", "buying"]);
    expect(versusHeads("Best breakfast near you")).toBeNull();
  });
  it("leaves a sentence a sentence", () => {
    expect(factShape("Nothing was ordered and nothing was changed.")).toEqual({ kind: "plain", text: "Nothing was ordered and nothing was changed." });
    expect(factShape("See https://example.com/page for more")).toMatchObject({ kind: "plain" });
  });
});

describe("toneOf: what is lit while Pyxi talks the card through", () => {
  it("shows every point from the start, quiet until it is said", () => {
    expect([1, 2, 3].map((n) => toneOf(n, [], true, false))).toEqual(["waiting", "waiting", "waiting"]);
  });
  it("lights the point being said, and keeps the ones already said", () => {
    expect([1, 2, 3].map((n) => toneOf(n, [1, 2], true, false))).toEqual(["said", "live", "waiting"]);
  });
  it("has no live point between sentences", () => {
    expect([1, 2, 3].map((n) => toneOf(n, [1, 2], false, false))).toEqual(["said", "said", "waiting"]);
  });
  it("leaves nothing dim once Pyxi has finished, even a point she never reached", () => {
    expect([1, 2, 3].map((n) => toneOf(n, [1], false, true))).toEqual(["said", "said", "said"]);
  });
});

describe("a card drawn as what it is", () => {
  const weeks = ["Week of 1 Dec: 30h 40m", "Week of 7 Dec: 38h55", "Week of 14 Dec: 37 hours 25 minutes"];
  it("reads hours and minutes as one length of time, with nothing left over", () => {
    expect(figureOf(weeks[0])).toEqual({ label: "Week of 1 Dec", figure: "30h 40m", value: 30 + 40 / 60, unit: "h", rest: "" });
    expect(weeks.map((w) => figureOf(w)!.figure)).toEqual(["30h 40m", "38h 55m", "37h 25m"]);
    expect(figureOf("Battery: 40 hours, 25 with noise cancelling")).toMatchObject({ figure: "40 hours", rest: "25 with noise cancelling" });
  });
  it("draws weeks as columns, and says what they share once", () => {
    expect(seriesOf(rankingOf(weeks)!)).toEqual({ lead: "Week of", names: ["1 Dec", "7 Dec", "14 Dec"] });
    expect(seriesOf(rankingOf(["January: $120", "February: $90", "March: $140"])!)).toMatchObject({ lead: "", names: ["January", "February", "March"] });
    expect(seriesOf(rankingOf(["West: $120", "East: $90"])!)).toBeNull();
  });
  it("never gives one side of a comparison a bar", () => {
    expect(rankingOf(["Build: $2,400 vs $2,950", "Hosting: $300 vs $960"])).toBeNull();
  });
  it("leaves no lone bracket behind, nor a word the drawing already says", () => {
    expect(restOf(figureOf("West: 13,980 (25 rows), highest")!)).toBe("25 rows");
    expect(figureOf("Week of 7 Dec: 38.92, $2,529.58 (5 rows)")!.rest).toBe("$2,529.58 (5 rows)");
  });
  it("puts the figure that matters at the head", () => {
    expect(heroOf("December timesheet: 107 hours", "$6,955.00")).toEqual({ title: "December timesheet", big: "$6,955.00", beside: "107 hours" });
    expect(heroOf("Total hours by week: 107 in all, which is $6,955.00 at $65 each.", null, true)).toEqual({ title: "Total hours by week", big: "$6,955.00", beside: "107 hours at $65" });
    expect(heroOf("Total Amount by Region: Highest is West with 13,980.", null, true)).toEqual({ title: "Total Amount by Region", big: "13,980", beside: "West, the highest" });
    expect(heroOf("Dinner split three ways: $96.40", null, true)).toMatchObject({ title: "Dinner split three ways", big: "$96.40" });
    expect(heroOf("Your landlord has to give 24 hours' notice", null)).toMatchObject({ big: "" });
  });
  it("shows a few short facts as tiles, and longer ones as lines", () => {
    expect(tilesOf(["Leaves: 7:15 am", "Gate: C41", "Lands: 2:40 pm, Toronto"])).toEqual([{ label: "Leaves", value: "7:15 am", more: "" }, { label: "Gate", value: "C41", more: "" }, { label: "Lands", value: "2:40 pm", more: "Toronto" }]);
    expect(tilesOf(["Reviews checked: Soundbench, Quiet Guide", "Gate: C41"])).toBeNull();
  });
});
