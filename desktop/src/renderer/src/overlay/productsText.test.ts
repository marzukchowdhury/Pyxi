import { describe, expect, it } from "vitest";
import type { ProductsCard } from "../shared/protocol";
import { sideSpot, SIDE_WIDTHS } from "./cardPlace";
import { countWords, lookedLine, tidyProducts } from "./productsText";

const item = (id: string, over = {}) => ({ id, name: `Thing ${id}`, price: "$20.00", store: "Amazon", url: `https://shop.example.com/${id}`, ...over });

describe("the product cards", () => {
  it("keeps three at most, each with a name, a price and a page to open", () => {
    const card = { id: "c", title: "Headset", items: [item("1"), item("2", { url: "javascript:alert(1)" }), item("3", { price: "" }), item("4"), item("5"), item("6")] } as ProductsCard;
    expect(tidyProducts(card).map((p) => p.id)).toEqual(["1", "4", "5"]);
    expect(tidyProducts({ id: "c", title: "t" } as unknown as ProductsCard)).toEqual([]);
  });
  it("says what was gone through, and nothing it doesn't know", () => {
    expect(lookedLine({ looked: 167, reviews: 6 })).toBe("Picked from 167 products and 6 review pages");
    expect(lookedLine({ looked: 140, reviews: 0 })).toBe("Picked from 140 products");
    expect(lookedLine({})).toBe("Press one to open its page");
  });
  it("shortens a count of ratings", () => {
    expect(countWords(8862)).toBe("8.9k ratings");
    expect(countWords(114307)).toBe("114k ratings");
    expect(countWords(1)).toBe("1 rating");
    expect(countWords(undefined)).toBe("");
  });
  it("stands clear of the answer card beside it", () => {
    const view = { w: 1920, h: 1080 };
    const products = sideSpot("products", ["answer"], view);
    expect(products + SIDE_WIDTHS.products(view)).toBe(1920 - 24);
    expect(sideSpot("answer", ["products"], view) + SIDE_WIDTHS.answer(view)).toBeLessThanOrEqual(products);
  });
});
