import { describe, expect, it } from "vitest";
import { countdown, timerOf } from "./timerText";

describe("a running timer's sign", () => {
  it("says what it is for", () => {
    const job = { role: "reminder", status: "running" as const, data: { due: 100, label: "stretch" } };
    expect(timerOf(job)).toEqual({ name: "Stretch", due: 100 });
    expect(timerOf({ ...job, data: { due: 100 } })?.name).toBe("Timer");
  });
  it("is nothing for other work, or once it rang", () => {
    expect(timerOf({ role: "writer", status: "running", data: { due: 1 } })).toBeNull();
    expect(timerOf({ role: "reminder", status: "done", data: { due: 1 } })).toBeNull();
    expect(timerOf({ role: "reminder", status: "running", data: null })).toBeNull();
  });
  it("counts down", () => {
    expect(countdown(195, 100)).toBe("1:35");
    expect(countdown(105, 100)).toBe("0:05");
    expect(countdown(3825, 100)).toBe("1:02:05");
    expect(countdown(90, 100)).toBe("0:00");
  });
});
