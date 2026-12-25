import { describe, expect, it } from "vitest";
import type { PcFinding } from "../shared/protocol";
import { mood, share, tidyFindings } from "./pcCheckText";

const row = (label: string, over: Partial<PcFinding> = {}): PcFinding => ({ label, value: "x", state: "good", ...over });

describe("the PC check card", () => {
  it("gives each settings page one button, on the first finding it would mend", () => {
    const rows = tidyFindings({ title: "Sound", verdict: "", rows: [row("Volume", { state: "bad", page: "sound" }), row("Calls", { state: "look", page: "sound" }), row("Apps", { state: "look", page: "mixer" }), row("Memory", { page: "storage" })] });
    expect(rows.map((r) => r.opens)).toEqual(["Sound settings", "", "Volume mixer", ""]);
  });
  it("shows nothing it can't name, and no button for a page it doesn't know", () => {
    expect(tidyFindings({ title: "", verdict: "", rows: [row(""), row("A", { value: " " }), row("B", { state: "bad", page: "toString" })] }).map((r) => [r.label, r.opens])).toEqual([["B", ""]]);
    expect(tidyFindings({} as never)).toEqual([]);
  });
  it("looks worried only when something is wrong", () => {
    expect(mood([row("a"), row("b", { state: "info" })])).toBe("good");
    expect(mood([row("a", { state: "look" })])).toBe("look");
    expect(mood([row("a", { state: "look" }), row("b", { state: "bad" })])).toBe("bad");
  });
  it("draws a bar only for a real share", () => {
    expect([share(41), share(140), share(-3), share(null), share(undefined), share(Number.NaN)]).toEqual([41, 100, 0, null, null, null]);
  });
});
