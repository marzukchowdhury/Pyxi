import { describe, expect, it } from "vitest";
import { besideColumn, boardBox, boardWish, BOARD_MIN_W, columnOf, keepClear, settleCard, sideSpot, TOP_STRIP, topEdge } from "./cardPlace";

const FHD = { w: 1920, h: 1080 };
const LAPTOP = { w: 1366, h: 768 };
const overlap = (a: { x: number; y: number; w: number; h: number }, b: { x: number; y: number; w: number; h: number }) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;

describe("keepClear: a card never sits on what it marks", () => {
  const mark = { x: 600, y: 300, w: 400, h: 40 };
  it("leaves a card that is already clear where the brain put it", () => {
    expect(keepClear({ x: 1100, y: 280, w: 372, h: 300 }, [mark], FHD)).toEqual({ x: 1100, y: 280 });
  });
  it("moves a card off the row it frames, by the shortest way", () => {
    const at = keepClear({ x: 700, y: 310, w: 372, h: 300 }, [mark], FHD);
    expect(overlap({ ...at, w: 372, h: 300 }, mark)).toBe(false);
    expect(at).toEqual({ x: 700, y: 354 }); // just under the row
  });
  it("clears every mark, not only the first", () => {
    const marks = [mark, { x: 600, y: 360, w: 400, h: 40 }, { x: 600, y: 420, w: 400, h: 40 }];
    const at = keepClear({ x: 640, y: 330, w: 372, h: 260 }, marks, FHD);
    expect(marks.some((m) => overlap({ ...at, w: 372, h: 260 }, m))).toBe(false);
  });
  it("keeps the card whole on the screen", () => {
    const at = keepClear({ x: 1800, y: 1000, w: 372, h: 300 }, [], FHD);
    expect(at).toEqual({ x: 1920 - 372 - 12, y: 1080 - 300 - 12 });
  });
  it("stays put when there is nowhere clear to go", () => {
    const wall = { x: 0, y: 0, w: 1920, h: 1080 };
    expect(keepClear({ x: 700, y: 300, w: 372, h: 300 }, [wall], FHD)).toEqual({ x: 700, y: 300 });
  });
});

describe("besideColumn: beside a list, never on it", () => {
  // The founder's recording: a list of results down the left, the card put beside the first
  // name it marked, which is on the list.
  const names = [{ x: 18, y: 155, w: 90, h: 20 }, { x: 18, y: 264, w: 90, h: 20 }];
  it("takes the marks' column wider than the words: a row runs on past its name", () => {
    const col = columnOf(names)!;
    expect(col.x0).toBeLessThan(18);
    expect(col.x1 - col.x0).toBeGreaterThanOrEqual(420);
  });
  it("moves a card that was put on the list to the free side of it", () => {
    const x = besideColumn({ x: 168, y: 145, w: 372, h: 300 }, names, FHD);
    expect(x).toBeGreaterThanOrEqual(columnOf(names)!.x1);
  });
  it("leaves a card that is already clear of the column alone", () => {
    expect(besideColumn({ x: 900, y: 145, w: 372, h: 300 }, names, FHD)).toBe(900);
  });
  it("goes to the far side of the screen when there is no room beside", () => {
    // A column across most of a small screen: neither side has room for the card.
    const wide = [{ x: 200, y: 300, w: 900, h: 30 }];
    const x = besideColumn({ x: 500, y: 200, w: 372, h: 300 }, wide, LAPTOP);
    expect([12, LAPTOP.w - 372 - 12]).toContain(x);
    expect(x).toBe(LAPTOP.w - 372 - 12); // the edge that leaves least of it on the column
  });
  it("settles a card out of the column, under the top strip and off every mark", () => {
    const at = settleCard({ x: 168, y: 20, w: 372, h: 300 }, names, FHD);
    expect(at.x).toBeGreaterThanOrEqual(columnOf(names)!.x1);
    expect(at.y).toBeGreaterThanOrEqual(TOP_STRIP);
    expect(names.some((m) => overlap({ ...at, w: 372, h: 300 }, m))).toBe(false);
  });
});

describe("the top strip: the app's own title bar, tabs and toolbar", () => {
  it("keeps a card under it when the card fits there", () => {
    expect(topEdge(400, FHD)).toBe(TOP_STRIP);
    expect(settleCard({ x: 1500, y: 20, w: 372, h: 400 }, [], FHD).y).toBe(TOP_STRIP);
  });
  it("gives the strip up rather than cut a tall card off", () => {
    expect(topEdge(700, LAPTOP)).toBe(12);
  });
});

describe("sideSpot: cards tied to nothing stand side by side", () => {
  it("puts a lone card 24 px from the right edge", () => {
    expect(sideSpot("answer", [], FHD)).toBe(1920 - 24 - 400);
  });
  it("puts the answer card left of the places card, and the result sheet left of both", () => {
    const places = sideSpot("places", ["answer", "worked"], FHD);
    const answer = sideSpot("answer", ["places", "worked"], FHD);
    const worked = sideSpot("worked", ["places", "answer"], FHD);
    expect(places).toBe(1920 - 24 - 560);
    expect(answer + 400).toBeLessThanOrEqual(places);
    expect(worked + 460).toBeLessThanOrEqual(answer);
  });
  it("never leaves the screen", () => {
    expect(sideSpot("worked", ["places", "answer"], LAPTOP)).toBeGreaterThanOrEqual(12);
  });
});

describe("boardBox: the drawing board, large enough to read", () => {
  const ask = { gridH: 64, chrome: 170, anchor: null };
  it("wishes for about 690 px on a 1080p screen and 560 on a small laptop", () => {
    expect(boardWish(FHD)).toBe(691);
    expect(boardWish(LAPTOP)).toBe(560);
  });
  it("grows past a small spot from the brain to reading size", () => {
    const b = boardBox({ ...ask, view: FHD, place: { x: 1200, y: 200, w: 540, h: 470 } });
    expect(b.width).toBeGreaterThanOrEqual(560);
    expect(b.width).toBeLessThanOrEqual(720);
    expect(b.left + b.width).toBeLessThanOrEqual(FHD.w - 10);
    expect(b.top + b.height + ask.chrome).toBeLessThanOrEqual(FHD.h - 10);
  });
  it("takes a bigger spot when the brain offers one", () => {
    expect(boardBox({ ...ask, view: FHD, place: { x: 400, y: 100, w: 760, h: 700 } }).width).toBe(760);
  });
  it("is 560 wide on 1366 x 768 and all of it is on screen", () => {
    const b = boardBox({ ...ask, view: LAPTOP, place: null });
    expect(b.width).toBe(560);
    expect(b.top + b.height + ask.chrome).toBeLessThanOrEqual(LAPTOP.h - 10);
  });
  it("gives a tall diagram less width rather than run off the screen", () => {
    const b = boardBox({ ...ask, gridH: 92, view: LAPTOP, place: null });
    expect(b.top + b.height + ask.chrome).toBeLessThanOrEqual(LAPTOP.h - 10);
    expect(b.width).toBeGreaterThanOrEqual(BOARD_MIN_W);
  });
  it("does not grow onto the thing it explains", () => {
    const anchor = { x: 560, y: 380, w: 600, h: 60 };
    const place = { x: 1180, y: 300, w: 540, h: 470 };
    const b = boardBox({ ...ask, view: FHD, place, anchor });
    expect(overlap({ x: b.left, y: b.top, w: b.width, h: b.height + ask.chrome }, anchor)).toBe(false);
  });
});

describe("sideSpot beside a 3D model", () => {
  const stage = { x: 1390, w: 520 };
  it("steps to the left of it, and the next card beside that one", () => {
    const sheet = sideSpot("worked", [], FHD, stage);
    expect(sheet + 460).toBeLessThanOrEqual(stage.x);
    const answer = sideSpot("answer", ["worked"], FHD, stage);
    expect(sideSpot("worked", ["answer"], FHD, stage) + 460).toBeLessThanOrEqual(answer);
  });
  it("stays where it was when the model is elsewhere, or leaves no room", () => {
    expect(sideSpot("worked", [], FHD, { x: 200, w: 780 })).toBe(sideSpot("worked", [], FHD));
    expect(sideSpot("worked", [], FHD, { x: 100, w: 1800 })).toBe(sideSpot("worked", [], FHD));
  });
});
