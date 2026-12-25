import { describe, expect, it } from "vitest";
import { rungLine, tidyRungs } from "./bookText";

describe("the book card", () => {
  it("says where a copy is and what comes with it", () => {
    expect(rungLine({ store: "AbeBooks", ship: "with postage", note: "international edition" })).toBe("AbeBooks, with postage. International edition");
    expect(rungLine({ store: "Amazon", ship: "" })).toBe("Amazon");
  });
  it("keeps only copies with a price and a page", () => {
    const good = { label: "New", price: "$10", store: "A", url: "https://example.com/a" };
    const book = { title: "T", rungs: [good, { ...good, url: "javascript:alert(1)" }, { ...good, price: " " }, good, good, good, good] };
    expect(tidyRungs(book)).toHaveLength(4);
    expect(tidyRungs({ title: "T", rungs: undefined as never })).toEqual([]);
  });
});
