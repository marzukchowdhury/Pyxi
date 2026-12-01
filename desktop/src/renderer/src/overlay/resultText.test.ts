import { describe, expect, it } from "vitest";
import { guideAge, GUIDE_GONE_MS, GUIDE_QUIET_MS } from "./guideMarks";
import { checklist, detailOf, isWorked, type Notice, repeats, shortTask, somethingDrawn, stripJobs, summaryOf } from "./resultText";

const notice = (o: Partial<Notice> = {}): Notice => ({ job_id: "j1", agent: "Ledger", ok: true, title: "West earned the most: $2,130", body: "", link: null, files: [], changes: [], notes: [], actions: [], ...o });

describe("a notice never repeats its headline as its detail", () => {
  it("sees the same sentence, whatever its punctuation or case", () => {
    expect(repeats("Three desks compared", "Three desks compared.")).toBe(true);
    expect(repeats("Three desks compared", "three desks compared!")).toBe(true);
    expect(repeats("Three desks compared", "The second store is cheapest at $389.")).toBe(false);
  });
  it("draws nothing for a detail that is the headline again", () => {
    expect(detailOf("Ledger finished the March sheet", "Ledger finished the March sheet.")).toBe("");
  });
  it("drops a first sentence that is the headline, and keeps the rest", () => {
    expect(detailOf("Three desks compared", "Three desks compared. The Oakline is cheapest.")).toBe("The Oakline is cheapest.");
  });
  it("leaves a real detail alone", () => {
    expect(detailOf("Three desks compared", "The Oakline is cheapest.")).toBe("The Oakline is cheapest.");
  });
});

describe("a worked answer gets the result sheet", () => {
  const lines = ["West: $2,130", "East: $1,611", "North: $1,260"];
  it("takes a sheet's breakdown and a split bill", () => {
    expect(isWorked(notice({ job_id: "sheet-answer", changes: lines }))).toBe(true);
    expect(isWorked(notice({ job_id: "split-bill", changes: lines.slice(0, 2) }))).toBe(true);
  });
  it("leaves a one-line result, a failure, a file or anything to mend with the notch", () => {
    expect(isWorked(notice({ changes: ["Opened three stores", "Read the reviews"] }))).toBe(false);
    expect(isWorked(notice({ job_id: "sheet-answer", changes: lines, ok: false }))).toBe(false);
    expect(isWorked(notice({ job_id: "sheet-answer", changes: lines, files: ["C:\\made-up\\a.pdf"] }))).toBe(false);
    expect(isWorked(notice({ job_id: "sheet-answer", changes: lines, actions: ["retry"] }))).toBe(false);
  });
  it("turns joined cautions into a list to check", () => {
    const n = notice({ body: "Row 14 has no date, so it is left out. Two orders are in US dollars." });
    expect(checklist(n)).toEqual(["Row 14 has no date, so it is left out.", "Two orders are in US dollars."]);
    expect(summaryOf(n)).toBe("");
  });
  it("keeps a single sentence as the line under the headline", () => {
    const n = notice({ body: "Read from the open sheet." });
    expect(checklist(n)).toEqual([]);
    expect(summaryOf(n)).toBe("Read from the open sheet.");
  });
  it("uses the notice's own notes when it has them, each once", () => {
    const n = notice({ body: "Tip of 18% is included. Sam had the extra drink.", notes: ["Tip of 18% is included.", "Sam had the extra drink.", "Tip of 18% is included."] });
    expect(checklist(n)).toEqual(["Tip of 18% is included.", "Sam had the extra drink."]);
    expect(summaryOf(n)).toBe("");
  });
});

describe("the job strip", () => {
  const job = (id: string, status: string, ended_at?: number) => ({ id, role: "browser", status, created_at: 100, ended_at });
  it("shows what is running, and what has just finished", () => {
    expect(stripJobs([job("a", "running"), job("b", "done", 195)], 200, new Set()).map((j) => j.id)).toEqual(["a", "b"]);
  });
  it("never shows a job the notch is already showing the result of", () => {
    expect(stripJobs([job("a", "running"), job("b", "done", 195)], 200, new Set(["b"])).map((j) => j.id)).toEqual(["a"]);
  });
  it("lets a finished job go after a few seconds, and never shows the model's own work", () => {
    expect(stripJobs([job("b", "done", 100)], 200, new Set())).toEqual([]);
    expect(stripJobs([{ ...job("m", "running"), role: "model" }], 200, new Set())).toEqual([]);
  });
  it("cuts a long task on a word, with an ellipsis, and takes only its first line", () => {
    const long = "Compare three standing desks under $500 and tell me which ships soonest. Internal note: use the shop search first.\nSecond line";
    const short = shortTask(long);
    expect(short.length).toBeLessThanOrEqual(65);
    expect(short.endsWith("…")).toBe(true);
    expect(short).not.toContain("Second line");
    expect(shortTask("Total the March sheet")).toBe("Total the March sheet");
  });
});

describe("Clear is only there while something is drawn", () => {
  const nothing = { annotations: [], notes: null, sketch: null, answerCard: null, places: null, worked: null, scene: null, object: null, pins: [] };
  it("is not there for an empty screen", () => {
    expect(somethingDrawn(nothing, 1000)).toBe(false);
  });
  it("is there for a mark until its time runs out", () => {
    const marked = { ...nothing, annotations: [{ bornAt: 0, ttl_s: 5 }] };
    expect(somethingDrawn(marked, 4000)).toBe(true);
    expect(somethingDrawn(marked, 6000)).toBe(false);
  });
  it("is there for a card", () => {
    expect(somethingDrawn({ ...nothing, notes: {} }, 0)).toBe(true);
    expect(somethingDrawn({ ...nothing, places: {} }, 0)).toBe(true);
  });
});

describe("a walk-through step that nobody touches", () => {
  it("is live at first, goes quiet, and is taken away in the end", () => {
    expect(guideAge(0, 1000)).toBe("live");
    expect(guideAge(0, GUIDE_QUIET_MS)).toBe("quiet");
    expect(guideAge(0, GUIDE_GONE_MS)).toBe("gone");
  });
});
