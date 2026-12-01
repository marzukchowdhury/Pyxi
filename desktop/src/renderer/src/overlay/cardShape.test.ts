import { describe, expect, it } from "vitest";
import { barShare, factShape, figureOf, rankingOf, toneOf, versusHeads } from "./cardShape";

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
