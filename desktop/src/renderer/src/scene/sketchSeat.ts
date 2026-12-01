/**
 * Seating a freehand sketch's labels. The model draws a box and writes its name as a separate
 * piece of text, and it misjudges where that text lands: live, a sketch came out as two empty
 * boxes and an arrow, with the names floating under them. A name that starts inside a box, or
 * sits just under an empty one, belongs in that box: it is centred there (set a little smaller
 * if it must be), so the drawing reads as a labelled diagram. Everything else is left where the
 * model put it. No drawing here, so it can be tested.
 */
import type { SketchShape } from "../shared/protocol";

const TEXT_GRID = 3.2; // label size in grid units (sketchPaths.ts)
const CHAR = 0.56; // a character's width, as a share of the label size (sketchPaths.ts placeText)
const UNDER = 9; // how far under a box a name may sit and still be that box's name
const PAD = 1.2; // air between a name and the box's sides

export type Seated = SketchShape & { textSize?: number; seat?: number };

interface Frame { x: number; y: number; w: number; h: number; index: number }

const widthOf = (text: string, size = TEXT_GRID) => text.length * size * CHAR;

/** The shapes, with each box's name moved into its box. `textSize` (grid units) is set on a
 * label that had to be made smaller to fit; the board draws it at that size. */
export function seatLabels(shapes: SketchShape[]): Seated[] {
  const frames: Frame[] = [];
  shapes.forEach((s, index) => {
    if ((s.kind === "rect" || s.kind === "ellipse") && s.at && s.size && s.size[0] >= 8 && s.size[1] >= 4.5) frames.push({ x: s.at[0], y: s.at[1], w: s.size[0], h: s.size[1], index });
  });
  if (!frames.length) return shapes;
  const labels = shapes.map((s, index) => ({ s, index })).filter(({ s }) => s.kind === "text" && s.at && s.text);
  const inside = (f: Frame, x: number, y: number) => x >= f.x && x <= f.x + f.w && y >= f.y && y <= f.y + f.h;
  // A label whose own ink is already inside a box is that box's: boxes that have one are full.
  const home = new Map<number, Frame>();
  const full = new Set<number>();
  for (const { s, index } of labels) {
    const [x, y] = s.at!;
    const mid = x + widthOf(s.text!) / 2;
    const f = frames.filter((fr) => inside(fr, x, y - TEXT_GRID * 0.35) || inside(fr, mid, y - TEXT_GRID * 0.35)).sort((a, b) => a.w * a.h - b.w * b.h)[0];
    if (f) {
      home.set(index, f);
      full.add(f.index);
    }
  }
  // A label just under an empty box, in line with it, is its name too.
  for (const { s, index } of labels) {
    if (home.has(index)) continue;
    const [x, y] = s.at!;
    const mid = x + widthOf(s.text!) / 2;
    const f = frames
      .filter((fr) => !full.has(fr.index) && y - TEXT_GRID > fr.y + fr.h - 0.5 && y - TEXT_GRID <= fr.y + fr.h + UNDER && mid >= fr.x && mid <= fr.x + fr.w)
      .sort((a, b) => a.y + a.h - (b.y + b.h))
      .pop();
    if (f) {
      home.set(index, f);
      full.add(f.index);
    }
  }
  if (!home.size) return shapes;
  return shapes.map((s, index) => {
    const f = home.get(index);
    if (!f) return s;
    const room = f.w - 2 * PAD;
    const fit = Math.min(1, (shapes[f.index].kind === "ellipse" ? room * 0.82 : room) / widthOf(s.text!));
    if (fit < 0.72) return s; // too long for the box even set smaller: leave it where it is
    const size = TEXT_GRID * fit;
    const w = widthOf(s.text!, size);
    // `seat` is the box's middle: the board draws the name centred on it, so a width that was
    // only estimated here cannot leave it off centre.
    return { ...s, at: [f.x + f.w / 2 - w / 2, f.y + f.h / 2 + size * 0.36] as [number, number], seat: f.x + f.w / 2, ...(fit < 1 ? { textSize: size } : {}) };
  });
}
