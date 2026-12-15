import { describe, expect, it } from "vitest";
import { MOOD_CHOICES, moodChoice, resolveMood } from "./moodChoice";

describe("the panel's mood", () => {
  it("follows Windows until Settings says otherwise", () => {
    expect(resolveMood("system", false)).toBe("light");
    expect(resolveMood("system", true)).toBe("dark");
  });

  it("the choice in Settings overrides Windows", () => {
    expect(resolveMood("light", true)).toBe("light");
    expect(resolveMood("dark", false)).toBe("dark");
  });

  it("trusts nothing it was not given", () => {
    expect(moodChoice("light")).toBe("light");
    expect(moodChoice("dark")).toBe("dark");
    expect(moodChoice("system")).toBe("system");
    expect(moodChoice(undefined)).toBe("system"); // nothing saved yet
    expect(moodChoice("sepia")).toBe("system");
    expect(moodChoice({ mood: "dark" })).toBe("system");
  });

  it("offers exactly the three choices", () => {
    expect(MOOD_CHOICES.map((m) => m.id)).toEqual(["system", "light", "dark"]);
  });
});
