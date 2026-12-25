import { describe, expect, it } from "vitest";
import type { PlacesCard } from "../shared/protocol";
import { budgetFit, budgetLine, clockMinutes, dayHours, fitLine, hoursOf, initials, money, openTicket, phoneDigits, photoSrc, pickSource, placeTones, reviewCount, saidCount, tidyPlaces } from "./placesText";

const budget = { amount: 30, currency: "C$", per: "person" as const };

describe("money", () => {
  it("writes a sign before the number and a code this PC cannot name after it", () => {
    expect(money(30, "C$")).toBe("C$30");
    expect(money(18.5, "$")).toBe("$18.50");
    expect(money(12, "USD")).toBe("$12");
    expect(money(12, "XQZ")).toBe("12 XQZ");
    expect(money(12, "")).toBe("12");
  });
});

describe("budgetFit: a pick's price, plus tax and tip, against the budget", () => {
  it("adds the allowance and says what is left", () => {
    const fit = budgetFit(19, budget)!;
    expect(fit).toMatchObject({ price: 19, extra: 4.75, total: 23.75, over: false, gap: 6.25 });
    expect(fit.priceShare).toBeCloseTo(19 / 30);
    expect(fit.extraShare).toBeCloseTo(4.75 / 30);
    expect(fitLine(fit, budget)).toBe("About C$23.75 with tax and tip: C$6.25 to spare");
  });
  it("says when a pick goes over once tax and tip are counted, and keeps the bar full, not past it", () => {
    const fit = budgetFit(27, budget)!;
    expect(fit).toMatchObject({ total: 33.75, over: true, gap: 3.75 });
    expect(fit.priceShare + fit.extraShare).toBeCloseTo(1);
    expect(fitLine(fit, budget)).toBe("About C$33.75 with tax and tip: C$3.75 over");
  });
  it("knows right on budget", () => {
    expect(fitLine(budgetFit(24, budget)!, budget)).toBe("About C$30 with tax and tip: right on budget");
  });
  it("draws nothing without a budget or an amount", () => {
    expect(budgetFit(19, undefined)).toBeNull();
    expect(budgetFit(undefined, budget)).toBeNull();
    expect(budgetFit(19, { amount: 0, currency: "$" })).toBeNull();
  });
  it("words the budget", () => {
    expect(budgetLine(budget)).toBe("C$30 per person");
    expect(budgetLine({ amount: 60, currency: "$", per: "total" })).toBe("$60 in all");
    expect(budgetLine({ amount: 60, currency: "$" })).toBe("$60");
  });
});

describe("opening hours", () => {
  it("reads a time of day", () => {
    expect(clockMinutes("11 PM")).toBe(23 * 60);
    expect(clockMinutes("7:30 am")).toBe(450);
    expect(clockMinutes("12 AM")).toBe(0);
    expect(clockMinutes("23:15")).toBe(23 * 60 + 15);
    expect(clockMinutes("late")).toBeNull();
    expect(clockMinutes(undefined)).toBeNull();
  });
  const at8pm = 20 * 60;
  it("says open until when, with the clock lit from now to closing", () => {
    const h = hoursOf({ now: true, until: "11 PM" }, at8pm)!;
    expect(h.text).toBe("Open until 11 PM");
    expect(h.state).toBe("open");
    expect(h.arc!.to - h.arc!.from).toBeCloseTo(3 / 12);
  });
  it("keeps a page's own words when they are not a time", () => {
    // Live, 3 December: "Open until Open 24 hours".
    expect(hoursOf({ now: true, until: "Open 24 hours" }, at8pm)!.text).toBe("Open 24 hours");
    expect(hoursOf({ now: true, until: "24 hours" }, at8pm)!.text).toBe("Open 24 hours");
    expect(hoursOf({ now: false, opens: "opens at 7 AM" }, at8pm)!.text).toBe("Opens at 7 AM");
  });
  it("warns when it closes within the hour", () => {
    expect(hoursOf({ now: true, until: "8:40 PM" }, at8pm)).toMatchObject({ text: "Closes in 40 min", state: "closing" });
  });
  it("counts across midnight", () => {
    const h = hoursOf({ now: true, until: "1 AM" }, 23 * 60)!;
    expect(h.text).toBe("Open until 1 AM");
    expect(h.arc!.to - h.arc!.from).toBeCloseTo(2 / 12);
  });
  it("says closed, and when it opens if that is known", () => {
    expect(hoursOf({ now: false, opens: "7 AM" }, at8pm)).toMatchObject({ text: "Closed, opens 7 AM", state: "closed" });
    expect(hoursOf({ now: false }, at8pm)).toMatchObject({ text: "Closed now", state: "closed", arc: null });
  });
  it("says open now when no closing time is known, and nothing when nothing is", () => {
    expect(hoursOf({ now: true }, at8pm)).toMatchObject({ text: "Open now", arc: null });
    expect(hoursOf(undefined, at8pm)).toBeNull();
  });
});

describe("placeTones: what shows for a given spoken sentence", () => {
  const three = [{ step: 0 }, { step: 1 }, { step: 2 }];
  it("has every place there from the start, quiet", () => {
    expect(placeTones(three, [], true, false)).toEqual(["waiting", "waiting", "waiting"]);
  });
  it("lights the place whose sentence is being said, top pick first", () => {
    expect(placeTones(three, [0], true, false)).toEqual(["live", "waiting", "waiting"]);
    expect(placeTones(three, [0, 1], true, false)).toEqual(["said", "live", "waiting"]);
  });
  it("keeps the light on a place through a sentence that is about no place", () => {
    expect(placeTones([{ step: 0 }, { step: 3 }], [0, 1, 2], true, false)).toEqual(["live", "waiting"]);
  });
  it("leaves nothing dim once Pyxi has finished", () => {
    expect(placeTones(three, [0], false, true)).toEqual(["said", "said", "said"]);
  });
  it("lights everything when the brain sends no steps at all", () => {
    expect(placeTones([{}, {}], [], true, false)).toEqual(["said", "said"]);
    expect(saidCount(placeTones(three, [0, 1], true, false))).toBe(2);
  });
});

describe("openTicket: one ticket open at a time", () => {
  const places = [{ id: "a", focus: true }, { id: "b" }, { id: "c" }];
  it("opens the one Pyxi is on", () => {
    expect(openTicket(places, ["said", "live", "waiting"], null)).toBe(1);
    expect(openTicket(places, ["said", "live", "waiting"], "a")).toBe(1);
  });
  it("opens the one they chose once Pyxi has stopped", () => {
    expect(openTicket(places, ["said", "said", "said"], "c")).toBe(2);
  });
  it("falls back to the top pick, then to the first reached", () => {
    expect(openTicket(places, ["said", "said", "said"], null)).toBe(0);
    expect(openTicket([{ id: "a" }, { id: "b", focus: true }], ["said", "waiting"], null)).toBe(0);
  });
});

describe("pictures and small words", () => {
  it("draws only a picture handed over as data, or one this PC's brain serves", () => {
    expect(photoSrc("data:image/png;base64,AAAA")).toBe("data:image/png;base64,AAAA");
    expect(photoSrc("http://127.0.0.1:8766/photo/1?key=x", "http://127.0.0.1:8766")).toBe("http://127.0.0.1:8766/photo/1?key=x");
    expect(photoSrc("https://example.com/photo.jpg")).toBeNull(); // never loaded from the web
    expect(photoSrc("data:text/html;base64,AAAA")).toBeNull();
    expect(photoSrc(undefined)).toBeNull();
  });
  it("makes a tile's initials", () => {
    expect(initials("Marigold Cafe")).toBe("MC");
    expect(initials("Sora")).toBe("SO");
    expect(initials("")).toBe("?");
  });
  it("shortens a big review count", () => {
    expect(reviewCount(296)).toBe("296");
    expect(reviewCount(12400)).toBe("12.4k");
    expect(reviewCount(undefined)).toBe("");
  });
  it("says where a pick comes from, honestly, or nothing", () => {
    expect(pickSource("menu")).toBe("On the menu");
    expect(pickSource("reviews")).toBe("Praised in reviews");
    expect(pickSource(undefined)).toBe("");
  });
  it("knows a phone number from a word", () => {
    expect(phoneDigits("(555) 010-0142")).toBe("5550100142");
    expect(phoneDigits("call us")).toBeNull();
  });
});

describe("tidyPlaces: the card as it can be trusted", () => {
  it("keeps five named places, three picks each and one top pick", () => {
    const card = {
      id: "c", title: "t",
      places: [
        { id: "1", name: "A", focus: true, picks: [{ name: "x" }, { name: "y" }, { name: "z" }, { name: "w" }] },
        { id: "2", name: " ", focus: true },
        { id: "3", name: "B", focus: true },
        { id: "3", name: "B again" },
        ...["C", "D", "E", "F"].map((name, i) => ({ id: `n${i}`, name })),
      ],
    } as PlacesCard;
    const out = tidyPlaces(card);
    expect(out.map((p) => p.name)).toEqual(["A", "B", "C", "D", "E"]);
    expect(out.filter((p) => p.focus)).toHaveLength(1);
    expect(out[0].picks).toHaveLength(3);
  });
  it("is complete with nothing but names", () => {
    const out = tidyPlaces({ id: "c", title: "t", places: [{ id: "1", name: "Marigold Cafe" }] });
    expect(out).toEqual([{ id: "1", name: "Marigold Cafe", focus: false, picks: [] }]);
  });
  it("survives a card with no places at all", () => {
    expect(tidyPlaces({ id: "c", title: "t" } as unknown as PlacesCard)).toEqual([]);
  });
});

describe("the day they asked about", () => {
  it("shows that day's hours, or that they weren't checked, never today's", () => {
    expect(dayHours({ name: "Saturday", hours: "9 am to 5 pm" })).toMatchObject({ text: "Saturday: 9 am to 5 pm", state: "open" });
    expect(dayHours({ name: "Saturday", hours: "closed" })).toMatchObject({ text: "Saturday: closed", state: "closed" });
    expect(dayHours({ name: "Saturday", hours: "" })!.text).toBe("Saturday hours not checked");
    expect(dayHours(undefined)).toBeNull();
  });
});
