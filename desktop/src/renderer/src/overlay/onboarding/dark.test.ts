import { describe, expect, it } from "vitest";
import { CLEAR, ease, rateFor, ROOM_RATE, stepLight } from "./dark";
import { DARK, type Light } from "./lights";

const FRAME = 1000 / 60;

describe("easing", () => {
  it("goes a share of the way, and arrives once it is close", () => {
    expect(ease(0, 100, 0.5, 0.5)).toBe(50);
    expect(ease(99.7, 100, 0.5, 0.5)).toBe(100);
    expect(ease(0, 100, 1, 0.5)).toBe(100);
    expect(ease(40, 40, 0.1, 0.5)).toBe(40);
  });

  it("covers the same ground in one slow frame as in the fast ones it stands for", () => {
    const one = rateFor(0.14, FRAME);
    expect(one).toBeCloseTo(0.14);
    const two = rateFor(0.14, FRAME * 2);
    expect(two).toBeCloseTo(1 - (1 - 0.14) ** 2);
    expect(rateFor(0.14, 5000)).toBeLessThan(1); // a stall never teleports past the end
    expect(rateFor(0.14, 0)).toBeGreaterThan(0);
  });
});

describe("the room coming up", () => {
  it("is clear within a second of being told to, from fully dark", () => {
    // What the end of the tour asks of the painter: the landing sets the room to 0 (lights.ts),
    // and this is how long the dark then takes to go.
    for (const dt of [FRAME, FRAME * 2, 100]) { // 60 a second, 30 a second, a slow machine
      let level = DARK;
      let ms = 0;
      while (level > CLEAR && ms < 5000) {
        level = ease(level, 0, rateFor(ROOM_RATE, dt), CLEAR);
        ms += dt;
      }
      expect(ms, `at ${Math.round(dt)} ms a frame`).toBeLessThanOrEqual(1000);
      expect(level).toBeLessThanOrEqual(CLEAR); // nothing of it is painted any more
    }
  });
});

describe("a light, frame by frame", () => {
  const pool = (over: Partial<{ x: number; y: number; r: number; k: number }> = {}): Light => ({ id: "jar", x: 100, y: 100, r: 60, k: 0.9, ...over });

  it("settles where it should be, and then says it is still", () => {
    let cur = pool({ r: 60, k: 0 });
    const to = pool({ r: 180 });
    let frames = 0;
    for (; frames < 400; frames++) {
      const next = stepLight(cur, to, FRAME, false);
      cur = next.light;
      if (!next.busy) break;
    }
    expect(cur).toMatchObject({ x: 100, y: 100, r: 180, k: 0.9 });
    expect(frames).toBeGreaterThan(5); // it took its time
    expect(frames).toBeLessThan(90); // and no more than a second and a half
    expect(stepLight(cur, to, FRAME, false).busy).toBe(false); // nothing more to paint
  });

  it("with animations off, its place steps there and only its brightness fades, quickly", () => {
    const next = stepLight(pool({ x: 0, y: 0, r: 10, k: 0 }), pool({ x: 400, y: 300, r: 200 }), FRAME, true);
    expect(next.light).toMatchObject({ x: 400, y: 300, r: 200 });
    expect(next.light.k).toBeGreaterThan(0);
    expect(next.light.k).toBeLessThan(0.9);
    let cur = next.light;
    let frames = 1;
    for (; frames < 100 && stepLight(cur, pool({ x: 400, y: 300, r: 200 }), FRAME, true).busy; frames++) cur = stepLight(cur, pool({ x: 400, y: 300, r: 200 }), FRAME, true).light;
    expect(frames).toBeLessThan(24); // under half a second
  });

  it("never moves a light that is led from outside (the firefly's, the cursor's)", () => {
    const cur: Light = { id: "fly", x: 10, y: 20, r: 105, k: 1, led: true };
    const to: Light = { id: "fly", x: 900, y: 500, r: 215, k: 1, led: true };
    const next = stepLight(cur, to, FRAME, false);
    expect([next.light.x, next.light.y]).toEqual([10, 20]);
    expect("r" in next.light && next.light.r).toBeGreaterThan(105); // its size still eases
    // Once its size has settled it is not busy, wherever it has been led.
    let l: Light = cur;
    for (let i = 0; i < 200; i++) l = stepLight(l, to, FRAME, false).light;
    expect(stepLight(l, to, FRAME, false).busy).toBe(false);
  });

  it("eases a lit rectangle, and a slow light goes slowly", () => {
    const from: Light = { id: "card", x: 0, y: 0, w: 100, h: 50, f: 40, k: 0 };
    const to: Light = { id: "card", x: 200, y: 100, w: 300, h: 150, f: 40, k: 0.6 };
    const quick = stepLight(from, to, FRAME, false).light;
    const slow = stepLight(from, { ...to, e: 0.035 }, FRAME, false).light;
    expect(quick.x).toBeGreaterThan(slow.x);
    expect("w" in quick && quick.w).toBeGreaterThan(100);
    expect(slow.x).toBeGreaterThan(0);
  });

  it("fades a light that was put out all the way to nothing", () => {
    let cur = pool();
    const out = pool({ k: 0 });
    for (let i = 0; i < 200; i++) cur = stepLight(cur, out, FRAME, false).light;
    expect(cur.k).toBe(0);
  });
});
