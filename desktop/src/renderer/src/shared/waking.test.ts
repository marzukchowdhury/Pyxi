import { describe, expect, it } from "vitest";
import { offlineLabel, offlineWords, RETRY_QUICK_MS, RETRY_SLOW_MS, retryDelay, SLOW_MS, WAKE_MS } from "./waking";

describe("what Pyxi says while its brain is not connected", () => {
  it("never tells someone who installed it to run a command", () => {
    for (const waited of [0, WAKE_MS - 1, WAKE_MS, 40_000, SLOW_MS - 1, SLOW_MS, 600_000]) {
      const w = offlineWords(waited, false);
      expect(w.command).toBe(false);
      expect(w.text).not.toMatch(/serve|brain/i);
    }
    expect(offlineLabel(false)).toBe("Waking up");
  });

  it("is patient through a slow first start, then says what to do", () => {
    expect(offlineWords(5_000, false)).toEqual({ text: "Waking up", busy: true, command: false });
    expect(offlineWords(35_000, false).busy).toBe(true);
    expect(offlineWords(35_000, false).text).toMatch(/first start/);
    const stuck = offlineWords(SLOW_MS, false);
    expect(stuck.busy).toBe(false);
    expect(stuck.text).toMatch(/tray icon/);
  });

  it("still tells a developer how to start the brain", () => {
    expect(offlineWords(5_000, true).command).toBe(false);
    expect(offlineWords(WAKE_MS, true)).toEqual({ text: "Can't reach Pyxi's brain. Run", busy: false, command: true });
    expect(offlineLabel(true)).toMatch(/pyxi serve/);
  });
});

describe("how often the brain is asked for while it is away", () => {
  it("every second at most while it is starting, so it is noticed as soon as it is up", () => {
    expect(retryDelay(0)).toBe(500); // the first try after a drop comes quickly
    // The wait once doubled up to eight seconds: a brain ready at ten was found at fifteen.
    for (const away of [500, 2_000, 10_000, 20_000, 60_000, SLOW_MS - 1]) expect(retryDelay(away), `${away} ms away`).toBe(RETRY_QUICK_MS);
    let at = 0;
    let gap = 0;
    while (at < 30_000) {
      const wait = retryDelay(at);
      gap = Math.max(gap, wait);
      at += wait;
    }
    expect(gap).toBeLessThanOrEqual(1000);
  });

  it("less often once it has stayed away longer than a first start takes", () => {
    expect(retryDelay(SLOW_MS)).toBe(RETRY_SLOW_MS);
    expect(retryDelay(3_600_000)).toBe(RETRY_SLOW_MS);
  });
});
