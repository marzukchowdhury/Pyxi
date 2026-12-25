import { describe, expect, it } from "vitest";
import type { PcFinding } from "../shared/protocol";
import { footer, hasCheck, mood, planLines, share, soFar, tidyFindings } from "./pcCheckText";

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
  it("is a card for findings, for steps and for a write-up, and for nothing else", () => {
    const none = { title: "x", verdict: "", rows: [] };
    expect([undefined, none, { ...none, rows: [row("a")] }, { ...none, todo: ["Off now"] }, { ...none, ticket: "words" }].map((c) => hasCheck(c))).toEqual([false, false, true, true, true]);
  });
  it("says only what is true at the foot of each kind", () => {
    const card = { title: "x", verdict: "", rows: [] };
    expect(footer(card, [])).toContain("Nothing was changed");
    expect(footer({ ...card, more: 3 }, [])).toContain("3 more checked");
    const before = row("Before", { state: "bad" });
    expect(footer({ ...card, kind: "fix" }, [before, row("Now")])).toContain("looked again");
    expect(footer({ ...card, kind: "fix" }, [before, row("Now", { state: "look" })])).toContain("isn't mended");
    expect(footer({ ...card, kind: "fix", back: true }, [before, row("Now", { state: "look" })])).not.toContain("isn't mended");
    for (const kind of ["fix", "aid", "ticket"] as const) expect(footer({ ...card, kind }, [before])).not.toContain("Nothing was changed");
  });
  it("shows how far it is, the last five lines, without empty ones", () => {
    const step = { kind: "seen", says: "Seen", text: "Volume: muted", at: "14:05" };
    const card = { title: "x", verdict: "", rows: [] };
    expect(soFar({ ...card, steps: [step, { ...step, text: " " }] })).toEqual([step]);
    expect(soFar({ ...card, steps: Array(8).fill(step) })).toHaveLength(5);
    expect(soFar(card)).toEqual([]);
  });
  it("lays a repair out before it is allowed, without empty lines", () => {
    expect(planLines({ now: "Sound: muted", does: "Unmutes", costs: "", back: "Put back" }).map(([n]) => n)).toEqual(["Now", "What it does", "The way back"]);
  });
  it("draws a bar only for a real share", () => {
    expect([share(41), share(140), share(-3), share(null), share(undefined), share(Number.NaN)]).toEqual([41, 100, 0, null, null, null]);
  });
});
