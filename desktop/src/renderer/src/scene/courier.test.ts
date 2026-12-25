import { describe, expect, it } from "vitest";
import { clearest, overheard, progress, road, TRIP_MS, tripsFor } from "./courier";
import { thingFor } from "./things";

const e = (from: string, to: string, kind: "flow" | "arrow" | "link" | "dashed" = "flow", bidirectional = false) => ({ from, to, kind, bidirectional });

describe("which roads a step uses", () => {
  const edges = [e("a", "b", "arrow"), e("b", "a"), e("b", "c", "flow", true), e("c", "a", "link")];
  it("lights only the direction it names when both exist", () => {
    expect(tripsFor(edges, { edges: ["a->b"] })).toEqual({ lit: new Set([0]), trips: [{ edge: 0, back: false }] });
  });
  it("reads a key written the wrong way round", () => {
    expect(tripsFor(edges, { edges: ["c->b"] }).trips).toEqual([{ edge: 2, back: true }, { edge: 2, back: false }]);
  });
  it("keeps the order the step tells it in, and sends nothing over a plain link", () => {
    const got = tripsFor(edges, { edges: ["c->a", "b->a", "a->b"] });
    expect(got.trips.map((t) => t.edge)).toEqual([1, 0]);
    expect(got.lit).toEqual(new Set([3, 1, 0]));
  });
  it("lights everything when the step names none", () => {
    const got = tripsFor(edges, { edges: null });
    expect(got.lit.size).toBe(4);
    expect(got.trips).toEqual([{ edge: 1, back: false }, { edge: 2, back: false }, { edge: 2, back: true }]);
  });
});

describe("taking turns", () => {
  it("has one messenger on the road at a time", () => {
    for (let ms = 0; ms < 20000; ms += 130) {
      expect([0, 1, 2].filter((i) => progress(i, 3, ms) !== null).length).toBeLessThanOrEqual(1);
    }
    expect(progress(1, 3, TRIP_MS * 1.5)).toBeCloseTo(0.5);
  });
  it("lets a crowd go together", () => {
    expect([...Array(12).keys()].filter((i) => progress(i, 12, 2200) !== null).length).toBeGreaterThan(6);
  });
});

describe("what someone on the road sees", () => {
  const says = "password: tulip42";
  it("reads an open message all the way", () => expect(overheard(says, false, 0.5, 3)).toBe(says));
  it("reads a sealed one only at the two ends", () => {
    expect(overheard(says, true, 0, 3)).toBe(says);
    expect(overheard(says, true, 1, 3)).toBe(says);
    const mid = overheard(says, true, 0.5, 3);
    expect(mid).toHaveLength(says.length);
    expect(mid).not.toContain("tulip");
  });
});

describe("roads", () => {
  it("keeps a question and its answer apart, whichever way they run", () => {
    const there = road([0, 0, 0], [8, 0, 0], false);
    const back = road([8, 0, 0], [0, 0, 0], true);
    expect(there.mid[1]).toBeGreaterThan(0.5);
    expect(back.mid[1]).toBeLessThan(-0.5);
    expect(there.start[0]).toBeGreaterThan(0.5);
    expect(there.end[0]).toBeLessThan(7.5);
  });
  it("copes with two things in the same place", () => {
    for (const v of Object.values(road([1, 1, 1], [1, 1, 1], false)).flat()) expect(Number.isFinite(v)).toBe(true);
  });
});

describe("where a road's label goes", () => {
  const places = [{ x: 100, y: 100 }, { x: 140, y: 100 }, { x: 220, y: 100 }];
  it("stays in the middle when that is free", () => expect(clearest(places, 40, 16, [{ x: 100, y: 200, w: 90, h: 30 }])).toBe(0));
  it("moves off a name it would cover", () => expect(clearest(places, 40, 16, [{ x: 90, y: 104, w: 110, h: 30 }])).toBe(2));
});

describe("naming things", () => {
  it("draws a plain block as what its name says", () => {
    expect(thingFor({ shape: "chip", label: "Session key" })).toBe("key");
    expect(thingFor({ shape: "user", label: "Your browser" })).toBe("laptop");
    expect(thingFor({ shape: "box", label: "Firewall" })).toBe("shield");
  });
  it("leaves the rest alone", () => {
    expect(thingFor({ shape: "server", label: "Key server" })).toBe("server");
    expect(thingFor({ shape: "user", label: "You" })).toBe("user");
    expect(thingFor({ shape: "sphere", label: "Earth" })).toBe("sphere");
    expect(thingFor({ shape: "box", label: "Monkey" })).toBe("box");
  });
});
