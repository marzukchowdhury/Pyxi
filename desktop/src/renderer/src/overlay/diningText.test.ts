import { describe, expect, it } from "vitest";
import type { DiningCard, DiningPlace } from "../shared/protocol";
import { sideSpot, SIDE_WIDTHS } from "./cardPlace";
import { dishArt, goneThrough, mealFit, tableAsk, tableTimes, tidyDining } from "./diningText";

const place = (id: string, over: Partial<DiningPlace> = {}): DiningPlace => ({ id, name: `Place ${id}`, total: "$28", amount: 28, dishes: [{ name: "Black Cod", price: "$23" }, { name: "Miso Soup", price: "$5" }], ...over });

describe("the dinner cards", () => {
  it("keeps three at most, each with dishes or the plain word that there is no menu", () => {
    const card = { id: "c", title: "Dinner", items: [place("1"), place("2", { dishes: [] }), place("3", { dishes: undefined, no_menu: true }), place("4", { name: " " }), place("5"), place("6")] } as DiningCard;
    expect(tidyDining(card).map((p) => p.id)).toEqual(["1", "3", "5"]);
    expect(tidyDining({ id: "c", title: "t" } as unknown as DiningCard)).toEqual([]);
  });
  it("says what was gone through", () => {
    expect(goneThrough({ looked: 174, menus: 6, near: "Vancouver" })).toBe("Around Vancouver · 174 places, 6 menus read");
    expect(goneThrough({ menus: 1 })).toBe("1 menu read");
  });
  it("draws the dish it names", () => {
    expect(["Tonkotsu Ramen", "Salmon Oshi Sushi", "Chirashi Donburi", "Pork Katsu", "Margherita Pizza", "Miso Soup", "Something Else"].map(dishArt)).toEqual(["noodles", "sushi", "bowl", "cutlet", "pizza", "soup", "plate"]);
  });
  it("measures the meal against the budget, and draws no bar it can't stand behind", () => {
    const fit = mealFit(place("1"), 30)!;
    expect(fit.parts.reduce((a, b) => a + b, 0)).toBeCloseTo(93.3, 1);
    expect(fit.left).toBe("$2 left");
    expect(mealFit(place("1"), 20)).toBeNull();
    expect(mealFit(place("1"), undefined)).toBeNull();
  });
  it("offers times around the one they want, never one that has gone", () => {
    expect(tableTimes("2026-11-17T19:00", new Date("2026-11-17T12:00"))).toEqual(["6:00 pm", "6:30 pm", "7:00 pm", "7:30 pm", "8:00 pm"]);
    expect(tableTimes("2026-11-17T19:00", new Date("2026-11-17T18:45"))[0]).toBe("7:30 pm");
    expect(tableTimes("2026-11-17T23:30", new Date("2026-11-17T23:40"))).toEqual([]); // past midnight is another day, not "today"
    expect(tableTimes("soon", new Date())).toEqual([]);
  });
  it("asks Pyxi in words its booking understands", () => {
    expect(tableAsk({ name: "Kaze", address: "12 Example Street" }, "Vancouver", 2, "today", "7:00 pm")).toBe("Book a table at Kaze, 12 Example Street, for 2 people, today at 7:00 pm.");
    expect(tableAsk({ name: "Kaze" }, "Vancouver", 1, "tomorrow", "6:30 pm")).toBe("Book a table at Kaze, Vancouver, for 1 person, tomorrow at 6:30 pm.");
  });
  it("stands clear of the shopping cards beside it", () => {
    const view = { w: 1920, h: 1080 };
    expect(sideSpot("dining", ["products"], view) + SIDE_WIDTHS.dining(view)).toBeLessThanOrEqual(sideSpot("products", ["dining"], view));
  });
});
