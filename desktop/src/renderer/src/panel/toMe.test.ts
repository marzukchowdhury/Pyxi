import { expect, it } from "vitest";
import { toMe } from "./toMe";

it("says a routine the way the person would", () => {
  expect(toMe("Tell the user the weather in Lisbon")).toBe("Tell me the weather in Lisbon");
  expect(toMe("Check the user's email")).toBe("Check my email");
  expect(toMe("Tidy the user guide folder")).toBe("Tidy the user guide folder");
  expect(toMe("Remind me to drink some water")).toBe("Remind me to drink some water");
});
