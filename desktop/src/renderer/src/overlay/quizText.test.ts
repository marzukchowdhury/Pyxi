import { describe, expect, it } from "vitest";
import { dots, endLine, markLine, saveLabel, tileTone, wide } from "./quizText";

describe("the quiz card's words", () => {
  it("a dot for every question, with how it went", () => {
    expect(dots({ marks: [true, false], total: 4, n: 3, state: "ask" })).toEqual(["right", "wrong", "now", "todo"]);
    expect(dots({ marks: [true, false], total: 4, n: 2, state: "marked" })).toEqual(["right", "wrong", "todo", "todo"]);
    expect(dots({ marks: [true], total: 1, n: 1, state: "done" })).toEqual(["right"]);
  });
  it("tiles say nothing until the question is marked", () => {
    expect([0, 1, 2].map((i) => tileTone({ state: "ask" }, i))).toEqual(["", "", ""]);
    expect([0, 1, 2].map((i) => tileTone({ state: "marked", answer: 1, picked: 2 }, i))).toEqual(["rest", "right", "wrong"]);
    expect([0, 1].map((i) => tileTone({ state: "marked", answer: 1, picked: null }, i))).toEqual(["rest", "right"]);
  });
  it("the marking and the score", () => {
    expect(markLine({ marks: [false, true] })).toBe("That's right");
    expect(markLine({ marks: [true, false] })).toBe("Not quite");
    expect(endLine({ right: 5, total: 5 })).toContain("Every one");
    expect(endLine({ right: 1, total: 5 })).toContain("practise");
  });
  it("a saved quiz opens instead of saving twice", () => {
    expect(saveLabel({ saving: "", files: {} }, "slides")).toBe("Save as slides");
    expect(saveLabel({ saving: "word", files: {} }, "word")).toBe("Saving");
    expect(saveLabel({ saving: "", files: { word: "C:/a.docx" } }, "word")).toBe("Open Word");
  });
  it("long choices get a line each", () => {
    expect(wide(["5.9", "6.7"])).toBe(false);
    expect(wide(["It covers one class and relies on guessed sleep times"])).toBe(true);
  });
});
