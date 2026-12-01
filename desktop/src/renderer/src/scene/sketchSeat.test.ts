import { describe, expect, it } from "vitest";
import type { SketchShape } from "../shared/protocol";
import { seatLabels } from "./sketchSeat";

const shape = (kind: SketchShape["kind"], o: Partial<SketchShape>): SketchShape => ({ kind, points: [], at: null, size: null, text: null, color: "ink", fill: false, weight: "normal", dashed: false, flow: false, step: 0, ask: null, ...o });
const box = (x: number, y: number, w = 26, h = 18) => shape("rect", { at: [x, y], size: [w, h] });
const label = (x: number, y: number, text: string) => shape("text", { at: [x, y], text });
/** Where a seated label's ink is, left to right. */
const span = (s: SketchShape & { textSize?: number }) => { const size = s.textSize ?? 3.2; return [s.at![0], s.at![0] + s.text!.length * size * 0.56]; };

describe("seatLabels: a box's name goes in its box", () => {
  it("centres a name that was written under an empty box (the founder's two empty boxes)", () => {
    const out = seatLabels([box(8, 18), box(51, 18), label(10, 42, "Sets rate"), label(53, 42, "Lends")]);
    const [a0, a1] = span(out[2]);
    expect(a0).toBeGreaterThanOrEqual(8);
    expect(a1).toBeLessThanOrEqual(34);
    expect((a0 + a1) / 2).toBeCloseTo(21, 0); // the middle of the first box
    expect(out[2].at![1]).toBeGreaterThan(18);
    expect(out[2].at![1]).toBeLessThan(36);
    expect((span(out[3])[0] + span(out[3])[1]) / 2).toBeCloseTo(64, 0);
  });
  it("centres a name whose start is inside its box but runs out of it", () => {
    const out = seatLabels([box(8, 18), label(21, 27, "Sets the rate")]);
    const [a0, a1] = span(out[1]);
    expect(a0).toBeGreaterThanOrEqual(8);
    expect(a1).toBeLessThanOrEqual(34.01);
  });
  it("sets a long name smaller rather than let it leave the box", () => {
    const out = seatLabels([box(8, 18), label(9, 27, "Lends at that rate")]);
    expect((out[1] as { textSize?: number }).textSize).toBeLessThan(3.2);
    expect(span(out[1])[1]).toBeLessThanOrEqual(34.01);
  });
  it("leaves a name that is far too long for the box where the model put it", () => {
    const far = label(9, 44, "A very long sentence that is no name for a box");
    expect(seatLabels([box(8, 18), far])[1]).toBe(far);
  });
  it("does not move a second name into a box that already has one", () => {
    const caption = label(10, 42, "paid back");
    const out = seatLabels([box(8, 18), label(12, 28, "Bank"), caption]);
    expect(out[2]).toBe(caption);
  });
  it("leaves free labels, and sketches with no boxes, alone", () => {
    const shapes = [shape("arrow", { points: [[10, 10], [40, 10]] }), label(50, 50, "lift")];
    expect(seatLabels(shapes)).toBe(shapes);
    const free = label(80, 8, "sky");
    expect(seatLabels([box(8, 18), free])[1]).toBe(free);
  });
});
