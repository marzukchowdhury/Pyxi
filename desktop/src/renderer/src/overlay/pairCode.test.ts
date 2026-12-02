import { describe, expect, it } from "vitest";
import { pairCodeAfter, timeLeft } from "./pairCode";

const up = { code: "ABCD-EFGH", until: 300_000 };

describe("the pairing code on Pyxi's card", () => {
  it("goes up when a setup they started makes a code", () => {
    expect(pairCodeAfter(null, { connected: false, code: "ABCD-EFGH", expires_in: 300, card: true }, 0)).toEqual(up);
  });

  it("is not put up for a code asked for in Settings, which shows it itself", () => {
    expect(pairCodeAfter(null, { connected: false, code: "WXYZ-2345", expires_in: 300 }, 0)).toBeNull();
    // That newer code replaced the one on the card, which no longer works.
    expect(pairCodeAfter(up, { connected: false, code: "WXYZ-2345", expires_in: 300 }, 1000)).toBeNull();
  });

  it("stays when the walk-through ends without a browser connected", () => {
    expect(pairCodeAfter(up, { connected: false }, 120_000)).toEqual(up);
  });

  it("goes the moment a browser connects, and when the code has run out", () => {
    expect(pairCodeAfter(up, { connected: true }, 1000)).toBeNull();
    expect(pairCodeAfter(up, { connected: false }, 300_001)).toBeNull();
  });

  it("says how long the code still works", () => {
    expect(timeLeft(up, 0)).toBe("5 minutes");
    expect(timeLeft(up, 200_000)).toBe("1 minute");
    expect(timeLeft(up, 280_000)).toBe("less than a minute");
  });
});
