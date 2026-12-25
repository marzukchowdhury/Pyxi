import { describe, expect, it } from "vitest";
import { askWords } from "./askWords";

describe("what an Allow card says", () => {
  it("leaves a short one alone", () => {
    expect(askWords("Move 6 files into 2 folders?")).toEqual({ head: "Move 6 files into 2 folders?", detail: "" });
  });
  it("puts a long job under a short question", () => {
    const job = "open Windows Settings, go to Apps, then Default apps. Find GenOffice in the list and set it as the default for PDF files.";
    const w = askWords(`Use your mouse and keyboard to: ${job}`);
    expect(w.head).toBe("Use your mouse and keyboard?");
    expect(w.detail).toBe(`O${job.slice(1)}`);
  });
  it("never loses words", () => {
    const text = "Send the whole team the notes from this morning and the plan for next week. Copy Sam in as well, and attach the budget.";
    const w = askWords(text);
    expect(`${w.head} ${w.detail}`).toBe(text);
    const one = "word ".repeat(40).trim();
    expect(askWords(one).detail).toBe(one);
  });
});
