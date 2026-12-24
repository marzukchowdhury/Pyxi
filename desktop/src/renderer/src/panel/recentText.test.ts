import { describe, expect, it } from "vitest";
import type { RecentItem } from "../shared/protocol";
import { badgeOf, barLabel } from "./recentText";

const item = (kind: RecentItem["kind"]): RecentItem => ({ id: kind, kind, title: kind, note: "", files: [], link: "", at: 0 });

describe("the Recent list", () => {
  it("counts cards and files in plain words", () => {
    expect(barLabel([item("booking"), item("written"), item("file")])).toBe("2 cards, 1 file");
    expect(barLabel([item("file"), item("link")])).toBe("2 files");
    expect(barLabel([item("dining")])).toBe("1 card");
  });
  it("has a badge for a kind it doesn't know yet", () => {
    expect(badgeOf("booking")).toBe("BOOK");
    expect(badgeOf("new" as RecentItem["kind"])).toBe("CARD");
  });
});
