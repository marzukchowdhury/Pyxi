import { describe, expect, it } from "vitest";
import type { BookingCard } from "../shared/protocol";
import { calendarLeaf, drawingFor, tidyBooking, whenLine } from "./bookingText";

describe("the booking cards", () => {
  it("tears the right page off the calendar, or none at all", () => {
    const thursday = new Date(2026, 11, 31, 10); // the last day of the year
    expect(calendarLeaf("tomorrow afternoon", thursday)).toEqual({ day: "FRI", date: 1 });
    expect(calendarLeaf("tonight", thursday)).toEqual({ day: "THU", date: 31 });
    expect(calendarLeaf("Saturday morning", thursday)).toEqual({ day: "SAT", date: 2 });
    expect(calendarLeaf("the day after tomorrow", thursday)).toEqual({ day: "SAT", date: 2 });
    for (const unsure of ["next Friday", "Friday or Saturday", "January 5th", "any time", undefined]) expect(calendarLeaf(unsure, thursday)).toBeNull();
  });
  it("reads a date written out in full, and says it the way a person would", () => {
    const now = new Date(2026, 11, 24);
    expect(calendarLeaf("Fri 25 Dec 2026, afternoon", now)).toEqual({ day: "FRI", date: 25 });
    expect(calendarLeaf("2026-12-26 at 3 pm", now)).toEqual({ day: "SAT", date: 26 });
    expect(whenLine("Fri 25 Dec 2026, afternoon")).toBe("Friday afternoon");
    expect(whenLine("Friday 25 Dec 2026, afternoon (tomorrow)")).toBe("Friday afternoon");
    expect(whenLine("Fri 25 Dec 2026, afternoon (12:00 to 5:00 PM), Vancouver time")).toBe("Friday afternoon");
    expect(whenLine("2026-12-26 at 3 pm")).toBe("Saturday, at 3 pm");
    expect(whenLine("Fri 25 Dec 2026")).toBe("Friday");
    expect(whenLine("tomorrow after work")).toBe("tomorrow after work");
    expect(whenLine(undefined)).toBe("");
  });
  it("draws what is being booked", () => {
    expect(["a haircut", "a dentist cleaning", "dog grooming", "an oil change", "an eye exam", "a massage", "movie tickets", "a table for two", "a passport photo"].map(drawingFor))
      .toEqual(["scissors", "tooth", "paw", "wrench", "eye", "leaf", "ticket", "plate", "calendar"]);
  });
  it("leaves out a place with nowhere to go, and survives a broken card", () => {
    const items = [{ id: "1", name: "A", ask: "Book it at A.", book_url: "https://a.example" }, { id: "2", name: "B" }, { id: "3", name: " ", site_url: "https://c.example" }];
    expect(tidyBooking({ id: "x", title: "t", items }).map((p) => p.name)).toEqual(["A"]);
    expect(tidyBooking({ id: "x", title: "t" } as unknown as BookingCard)).toEqual([]);
  });
});
