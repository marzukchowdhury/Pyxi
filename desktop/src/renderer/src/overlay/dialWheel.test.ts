import { describe, expect, it } from "vitest";
import { clicksBetween, dialKey, dialSize, DRAG_STEP, dragSteps, layoutWheel, offsetOf, ROOM, SHORT_SCREEN, SHOWN, turnBy, wordAngle, wrap } from "./dialWheel";

// The panel's nine areas, in the dial's order, with the widths the app measures for them (Inter 600, 15 px, padding included).
const LABELS = ["Chat", "Team", "Routines", "Memory", "Activity", "3D", "Voice", "Integrations", "Settings"];
const WIDTHS = [47, 53, 75, 73, 67, 34, 53, 97, 71];
const N = LABELS.length;

describe("the dial: which way it turns", () => {
  it("wraps round both ends", () => {
    expect(wrap(-1, N)).toBe(8);
    expect(wrap(9, N)).toBe(0);
    expect(wrap(4, N)).toBe(4);
  });

  it("measures each word from the lit one, the short way round", () => {
    expect(offsetOf(0, 0, N)).toBe(0);
    expect(offsetOf(1, 0, N)).toBe(1);
    expect(offsetOf(8, 0, N)).toBe(-1); // Settings sits just left of Chat
    expect(offsetOf(4, 0, N)).toBe(4);
    expect(offsetOf(5, 0, N)).toBe(-4);
  });

  it("turns the short way", () => {
    expect(turnBy(0, 8, N)).toBe(-1);
    expect(turnBy(8, 0, N)).toBe(1);
    expect(turnBy(2, 6, N)).toBe(4);
    expect(turnBy(2, 7, N)).toBe(-4);
    expect(turnBy(3, 3, N)).toBe(0);
  });

  it("reaches any area from any other in two clicks at most", () => {
    for (let from = 0; from < N; from++) {
      for (let to = 0; to < N; to++) {
        const clicks = clicksBetween(from, to, N);
        expect(clicks).toBeLessThanOrEqual(2);
        if (from === to) expect(clicks).toBe(0);
      }
    }
    // ... and it is the words in view that make it so: with one a side it would take four.
    expect(clicksBetween(0, 4, N, 1)).toBe(4);
  });
});

describe("the dial: which words show, and where", () => {
  it("shows the lit word and two each side, and no others", () => {
    const names = (cur: number) => {
      const spots = layoutWheel(WIDTHS, cur);
      return LABELS.filter((_, i) => spots[i].shown).sort((a, b) => spots[LABELS.indexOf(a)].x - spots[LABELS.indexOf(b)].x);
    };
    expect(names(0)).toEqual(["Integrations", "Settings", "Chat", "Team", "Routines"]);
    expect(names(4)).toEqual(["Routines", "Memory", "Activity", "3D", "Voice"]);
    expect(names(8)).toEqual(["Voice", "Integrations", "Settings", "Chat", "Team"]);
    for (let cur = 0; cur < N; cur++) expect(layoutWheel(WIDTHS, cur).filter((s) => s.shown)).toHaveLength(2 * SHOWN + 1);
  });

  it("puts the lit word in the middle and marks how far the rest are", () => {
    const spots = layoutWheel(WIDTHS, 2);
    expect(spots[2]).toMatchObject({ x: 0, far: 0, shown: true, offset: 0 });
    expect(spots[1].far).toBe(1);
    expect(spots[1].x).toBeLessThan(0);
    expect(spots[3].x).toBeGreaterThan(0);
    expect(spots[0].far).toBe(2);
    expect(spots[4].far).toBe(2);
    expect(spots[6]).toMatchObject({ far: 3, shown: false });
  });

  it("never lets a word in view cross the edge of the band, wherever the dial is", () => {
    // The mock-up's weakness: "Integrations" faded off the edge. Here every word in view is whole.
    for (const band of [476, 440]) {
      const room = { ...ROOM, band };
      for (let cur = 0; cur < N; cur++) {
        const spots = layoutWheel(WIDTHS, cur, room);
        spots.forEach((s, i) => {
          if (!s.shown) return;
          const half = (WIDTHS[i] * (s.far === 0 ? room.lit : 1)) / 2;
          expect(Math.abs(s.x) + half).toBeLessThanOrEqual(band / 2 - room.pad + 0.01);
        });
      }
    }
  });

  it("keeps words in view apart", () => {
    for (let cur = 0; cur < N; cur++) {
      const spots = layoutWheel(WIDTHS, cur);
      const row = spots.map((s, i) => ({ ...s, w: WIDTHS[i] * (s.far === 0 ? ROOM.lit : 1) })).filter((s) => s.shown).sort((a, b) => a.x - b.x);
      for (let i = 1; i < row.length; i++) {
        const gap = row[i].x - row[i].w / 2 - (row[i - 1].x + row[i - 1].w / 2);
        expect(gap).toBeGreaterThanOrEqual(ROOM.minGap - 0.01);
      }
    }
  });

  it("parks the words out of view past the edge, on their own side", () => {
    const spots = layoutWheel(WIDTHS, 0);
    spots.forEach((s, i) => {
      if (s.shown) return;
      expect(Math.sign(s.x)).toBe(Math.sign(s.offset));
      expect(Math.abs(s.x) - WIDTHS[i] / 2).toBeGreaterThan(ROOM.band / 2);
    });
  });

  it("turns a word's place into its tilt on the arc", () => {
    expect(wordAngle(0, 1000)).toBe(0);
    expect(wordAngle(500, 1000)).toBeCloseTo(30, 5);
    expect(wordAngle(-500, 1000)).toBeCloseTo(-30, 5);
    expect(wordAngle(5000, 1000)).toBe(90); // never NaN, however far it is parked
  });
});

describe("the dial: keys", () => {
  const key = (k: string, more: Partial<Parameters<typeof dialKey>[0]> = {}) => dialKey({ key: k, cur: 0, n: N, ...more });

  it("Left and Right turn one word, round the ends", () => {
    expect(key("ArrowRight")).toEqual({ to: 1, focus: false });
    expect(key("ArrowLeft")).toEqual({ to: 8, focus: false });
    expect(key("ArrowRight", { cur: 8 })).toEqual({ to: 0, focus: false });
  });

  it("focus follows the lit word only when it was on the dial", () => {
    expect(key("ArrowRight", { onDial: true })).toEqual({ to: 1, focus: true });
    expect(key("3", { onDial: true })).toEqual({ to: 2, focus: true });
    expect(key("3")).toEqual({ to: 2, focus: false });
  });

  it("number keys jump straight to an area", () => {
    expect(key("1", { cur: 5 })?.to).toBe(0);
    expect(key("8")?.to).toBe(7); // Integrations
    expect(key("9")?.to).toBe(8); // Settings
    expect(key("0")).toBeNull();
    expect(dialKey({ key: "9", cur: 0, n: 5 })).toBeNull(); // no ninth word on a wheel of five
  });

  it("Home and End work on the dial itself", () => {
    expect(key("Home", { cur: 4, onDial: true })).toEqual({ to: 0, focus: true });
    expect(key("End", { onDial: true })).toEqual({ to: 8, focus: true });
    expect(key("Home", { cur: 4 })).toBeNull(); // elsewhere Home scrolls the page
  });

  it("leaves typing alone, and keys held with Ctrl or Alt", () => {
    expect(key("ArrowLeft", { typing: true })).toBeNull();
    expect(key("5", { typing: true })).toBeNull();
    expect(key("ArrowRight", { held: true })).toBeNull();
  });

  it("never takes Tab or Escape", () => {
    expect(key("Tab", { onDial: true })).toBeNull();
    expect(key("Escape", { onDial: true })).toBeNull(); // the notch folds the panel
    expect(key("ArrowDown", { onDial: true })).toBeNull();
  });
});

describe("the dial: dragging", () => {
  it("passes one word every step, the way the hand moves", () => {
    expect(dragSteps(0)).toBe(0);
    expect(dragSteps(DRAG_STEP - 1)).toBe(0);
    expect(dragSteps(-DRAG_STEP)).toBe(1); // dragged left: the next word comes in
    expect(dragSteps(DRAG_STEP)).toBe(-1);
    expect(dragSteps(-DRAG_STEP * 2.5)).toBe(2);
  });
});

describe("the dial: its size on this screen", () => {
  it("is compact on a 1366 x 768 laptop and keeps the page tall", () => {
    const s = dialSize(768);
    expect(s.compact).toBe(true);
    expect(s.height).toBe(712); // the taskbar stays free
    expect(s.lipY).toBeLessThanOrEqual(70); // the mock-up's arc took about 104 px here
    expect(s.page).toBeGreaterThanOrEqual(640);
    expect(s.band).toBeLessThan(100); // the mock-up's band was 150 px
  });

  it("is roomier on a tall screen, and still shallower than the mock-up", () => {
    const s = dialSize(1080);
    expect(s.compact).toBe(false);
    expect(s.height).toBe(748);
    expect(s.band).toBeLessThan(120);
    expect(dialSize(SHORT_SCREEN).compact).toBe(false);
    expect(dialSize(SHORT_SCREEN - 1).compact).toBe(true);
  });

  it("covers the arc's sag with the band, so the page never shows a gap at the sides", () => {
    for (const h of [600, 768, 900, 1080, 1440]) {
      const s = dialSize(h);
      expect(s.band).toBeGreaterThanOrEqual(s.lipY + s.sag);
      expect(s.sag).toBeLessThan(34);
    }
  });

  it("never grows past the screen", () => {
    expect(dialSize(500).height).toBeLessThanOrEqual(500);
    expect(dialSize(2160).height).toBe(748);
  });
});
