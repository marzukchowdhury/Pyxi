import { describe, expect, it } from "vitest";
import { planSteps, progress } from "./jobPlan";

describe("a teammate's plan on screen", () => {
  it("keeps well-formed steps and makes an unknown status pending", () => {
    const steps = planSteps([
      { text: "Open the clinic's site", status: "done" },
      { text: "Pick 11:30", status: "in_progress" },
      { text: "Fill the form", status: "weird" },
      { text: "  ", status: "pending" },
      "not a step",
      null,
    ]);
    expect(steps).toEqual([
      { text: "Open the clinic's site", status: "done" },
      { text: "Pick 11:30", status: "in_progress" },
      { text: "Fill the form", status: "pending" },
    ]);
  });

  it("shows at most eight steps", () => {
    expect(planSteps(Array.from({ length: 12 }, (_, i) => ({ text: `Step ${i}`, status: "pending" })))).toHaveLength(8);
  });

  it("counts done and skipped steps for the pill", () => {
    expect(progress(undefined)).toBe("");
    expect(progress([])).toBe("");
    expect(
      progress([
        { text: "a", status: "done" },
        { text: "b", status: "skipped" },
        { text: "c", status: "in_progress" },
        { text: "d", status: "pending" },
      ]),
    ).toBe("2/4");
  });
});
