import { describe, expect, it } from "vitest";
import { saidCount, wordsOf } from "./saidWords";

describe("the caption lights each word as it is said", () => {
  const line = "July had the lowest revenue, at about $2,350.";

  it("keeps the line whole: its words and its spaces, in order", () => {
    expect(wordsOf(line).join("")).toBe(line);
    expect(wordsOf("Done.")).toEqual(["Done."]);
    expect(wordsOf("")).toEqual([]);
  });

  it("starts with the first word and ends with every word", () => {
    const n = wordsOf(line).length;
    expect(saidCount(line, 3000, -50)).toBe(0);
    expect(saidCount(line, 3000, 0)).toBe(1);
    expect(saidCount(line, 3000, 3000)).toBe(n);
    expect(saidCount(line, 3000, 9999)).toBe(n);
    expect(saidCount(line, 0, 10)).toBe(n); // no length known: nothing is held back
  });

  it("only ever moves forward, about a word at a time", () => {
    let last = 0;
    let biggest = 0;
    for (let t = 0; t <= 3000; t += 20) {
      const now = saidCount(line, 3000, t);
      expect(now).toBeGreaterThanOrEqual(last);
      biggest = Math.max(biggest, now - last);
      last = now;
    }
    expect(biggest).toBeLessThanOrEqual(2); // a word and the space after it
    expect(last).toBe(wordsOf(line).length);
  });

  it("gives a long word longer than a short one, and a pause after a comma", () => {
    const at = (text: string, k: number) => {
      for (let t = 0; t <= 4000; t += 5) if (saidCount(text, 4000, t) > k) return t;
      return 4000;
    };
    const text = "It is extraordinarily big, so go.";
    const parts = wordsOf(text); // It, " ", is, " ", extraordinarily, " ", big, ...
    const starts = parts.map((_, k) => at(text, k));
    const long = starts[6] - starts[4]; // how long "extraordinarily" holds
    const short = starts[4] - starts[2]; // how long "is" holds
    expect(long).toBeGreaterThan(short * 3);
    const afterComma = starts[8] - starts[6]; // "big," holds for its letters and the breath
    expect(afterComma).toBeGreaterThan(starts[2] - starts[0]); // longer than "It", which has fewer letters and no comma
  });
});
