/**
 * The dark of "Lights off": one canvas over the screen, and every light a hole cut in it, so
 * what shows in a pool of light is the person's real desktop.
 *
 * It is kept cheap on purpose (an earlier overlay had lag complaints):
 *  - it is painted at half size and stretched (it is all soft edges, so nothing is lost);
 *  - it only paints while something is still changing: a light moving, the room coming up.
 *    A still room costs nothing;
 *  - it never catches the mouse (the canvas is pointer-events: none, like the rest of the tour).
 *
 * `ease` and `stepLight` are the arithmetic (tested in dark.test.ts); `Dark` is the painter.
 */
import type { Light } from "./lights";

/** The share of the way a value goes each frame at 60 a second. */
const RATE = 0.14;
/** The room itself comes up and goes down a little slower than a light moves: still inside a
 * second from fully dark to clear (dark.test.ts), which is what the end of the tour needs.
 * (It was 0.6 of RATE, which took a frame or two over the second.) */
export const ROOM_RATE = RATE * 0.7;
/** Below this the dark is not painted at all. */
export const CLEAR = 0.004;
/** Reduced motion: places step, and light only fades, quickly. */
const FADE = 0.3;
const FRAME = 1000 / 60;
/** The dark's own colour: near black, a little blue, as the app's "lights off" mood. */
const NIGHT = "9, 8, 14";
/** How many frame times are remembered for the numbers (about ten seconds). */
const KEPT = 600;

/** One step from `a` towards `b`: `rate` of the way (1 or more: all of it). Close enough is there. */
export function ease(a: number, b: number, rate: number, near: number): number {
  if (rate >= 1 || Math.abs(b - a) <= near) return b;
  return a + (b - a) * rate;
}

/** `RATE` for a frame that took `dt` ms, so a slow frame goes as far as the frames it stands for. */
export function rateFor(rate: number, dt: number): number {
  return 1 - Math.pow(1 - Math.min(0.999, rate), Math.max(0.25, Math.min(6, dt / FRAME)));
}

const PLACE = ["x", "y", "r", "w", "h", "f"] as const;

/**
 * A light one frame on, towards where it should be. `snap`: reduced motion, so its place and
 * size step there and only how bright it is fades. Says whether it is still on its way.
 */
export function stepLight(cur: Light, to: Light, dt: number, snap: boolean): { light: Light; busy: boolean } {
  const rate = rateFor(to.e ?? RATE, dt);
  const fade = snap ? rateFor(FADE, dt) : rate;
  const out = { ...to } as Record<string, unknown>;
  const c = cur as unknown as Record<string, number>;
  const t = to as unknown as Record<string, number>;
  let busy = false;
  for (const p of PLACE) {
    if (typeof t[p] !== "number") continue;
    // A led light is put in its place from outside, frame by frame: never eased here.
    const led = (p === "x" || p === "y") && "led" in to && to.led;
    const v = led ? c[p] ?? t[p] : ease(c[p] ?? t[p], t[p], snap ? 1 : rate, 0.5);
    out[p] = v;
    if (!led && v !== t[p]) busy = true;
  }
  const k = ease(c.k ?? 0, t.k, fade, 0.004);
  out.k = k;
  if (k !== t.k) busy = true;
  return { light: out as unknown as Light, busy };
}

interface Lit {
  cur: Light;
  to: Light;
  /** Put out: it fades, then goes. */
  dead: boolean;
}

export interface FrameStats {
  frames: number;
  /** Milliseconds spent painting one frame. */
  paint: { mean: number; p95: number; max: number };
  /** Milliseconds from one frame to the next, while it was painting. */
  gap: { mean: number; p95: number; max: number };
}

function summary(ms: number[]): { mean: number; p95: number; max: number } {
  if (!ms.length) return { mean: 0, p95: 0, max: 0 };
  const sorted = [...ms].sort((a, b) => a - b);
  const r = (n: number) => Math.round(n * 100) / 100;
  return { mean: r(ms.reduce((a, b) => a + b, 0) / ms.length), p95: r(sorted[Math.min(sorted.length - 1, Math.floor(sorted.length * 0.95))]), max: r(sorted[sorted.length - 1]) };
}

export class Dark {
  private g: CanvasRenderingContext2D | null;
  private lights = new Map<string, Lit>();
  private level = 0;
  private want = 0;
  private snap = false;
  private raf = 0;
  private last = 0;
  private w = 0;
  private h = 0;
  private paints: number[] = [];
  private gaps: number[] = [];
  /** Frames painted since it was made (so a check can see that a still room paints none). */
  painted = 0;

  constructor(private canvas: HTMLCanvasElement, private scale = 0.5) {
    this.g = canvas.getContext("2d");
  }

  /** Could the dark be made at all? (No: the tour shows its cards on a backing instead.) */
  get ok(): boolean {
    return !!this.g;
  }

  /** The screen's size in CSS px. */
  size(w: number, h: number): void {
    if (w === this.w && h === this.h) return;
    this.w = w;
    this.h = h;
    this.canvas.width = Math.max(1, Math.round(w * this.scale));
    this.canvas.height = Math.max(1, Math.round(h * this.scale));
    this.run();
  }

  /** How dark the room should be, and every light in it. A light that is no longer named goes out. */
  set(level: number, lights: Light[], snap: boolean): void {
    this.want = level;
    this.snap = snap;
    const named = new Set<string>();
    for (const to of lights) {
      named.add(to.id);
      const l = this.lights.get(to.id);
      if (l) {
        l.to = to;
        l.dead = false;
      } else this.lights.set(to.id, { cur: { ...to, k: 0 } as Light, to, dead: false }); // a new light comes up where it is
    }
    for (const [id, l] of this.lights) {
      if (named.has(id) || l.dead) continue;
      l.dead = true;
      l.to = { ...l.to, k: 0 } as Light;
    }
    this.run();
  }

  /** Put a led light (the firefly's, the cursor's) where it is now. One paint a frame at most. */
  move(id: string, x: number, y: number): void {
    const l = this.lights.get(id);
    if (!l || (l.cur.x === x && l.cur.y === y)) return;
    l.cur = { ...l.cur, x, y };
    this.run();
  }

  stats(): FrameStats {
    return { frames: this.paints.length, paint: summary(this.paints), gap: summary(this.gaps) };
  }

  resetStats(): void {
    this.paints = [];
    this.gaps = [];
  }

  stop(): void {
    if (this.raf) cancelAnimationFrame(this.raf);
    this.raf = 0;
    this.lights.clear();
    this.level = this.want = 0;
    this.g?.clearRect(0, 0, this.canvas.width, this.canvas.height);
  }

  private run(): void {
    if (!this.raf && this.g) this.raf = requestAnimationFrame((now) => this.frame(now));
  }

  private frame(now: number): void {
    this.raf = 0;
    const dt = this.last && now - this.last < 250 ? now - this.last : FRAME;
    if (this.last && now - this.last < 250) keep(this.gaps, now - this.last);
    const began = performance.now();
    let busy = false;
    const level = ease(this.level, this.want, rateFor(this.snap ? FADE : ROOM_RATE, dt), CLEAR);
    if (level !== this.want) busy = true;
    this.level = level;
    for (const [id, l] of this.lights) {
      const next = stepLight(l.cur, l.to, dt, this.snap);
      l.cur = next.light;
      if (l.dead && !next.busy) this.lights.delete(id);
      else if (next.busy) busy = true;
    }
    this.paint();
    this.painted++;
    keep(this.paints, performance.now() - began);
    // Still changing: another frame. Settled: nothing more is painted until something moves.
    this.last = busy ? now : 0;
    if (busy) this.run();
  }

  private paint(): void {
    const g = this.g;
    if (!g) return;
    const s = this.scale, W = this.canvas.width, H = this.canvas.height;
    g.globalCompositeOperation = "source-over";
    g.clearRect(0, 0, W, H);
    if (this.level <= CLEAR) return;
    g.fillStyle = `rgba(${NIGHT}, ${this.level})`;
    g.fillRect(0, 0, W, H);
    g.globalCompositeOperation = "destination-out";
    for (const { cur: c } of this.lights.values()) {
      if (c.k <= 0.004) continue;
      if ("r" in c) {
        const x = c.x * s, y = c.y * s, r = Math.max(1, c.r * s);
        const gr = g.createRadialGradient(x, y, r * 0.2, x, y, r);
        gr.addColorStop(0, `rgba(0,0,0,${c.k})`);
        gr.addColorStop(0.55, `rgba(0,0,0,${c.k * 0.72})`);
        gr.addColorStop(1, "rgba(0,0,0,0)");
        g.fillStyle = gr;
        g.fillRect(x - r, y - r, r * 2, r * 2);
      } else {
        // A soft-edged rectangle: only its blurred shadow is drawn (the shape itself is far off canvas).
        const far = 30000;
        g.save();
        g.shadowColor = `rgba(0,0,0,${c.k})`;
        g.shadowBlur = c.f * s;
        g.shadowOffsetX = far;
        g.fillStyle = "#000";
        g.beginPath();
        g.roundRect(c.x * s - far, c.y * s, Math.max(1, c.w * s), Math.max(1, c.h * s), 14 * s);
        g.fill();
        g.restore();
      }
    }
    // The firefly's own warmth, on top of what it lights.
    g.globalCompositeOperation = "source-over";
    for (const { cur: c } of this.lights.values()) {
      if (!("r" in c) || !c.warm || c.k <= 0.004) continue;
      const x = c.x * s, y = c.y * s, r = Math.max(1, c.r * s * 1.05);
      const gr = g.createRadialGradient(x, y, 0, x, y, r);
      gr.addColorStop(0, `rgba(255, 200, 100, ${0.2 * c.k * Math.min(1, this.level * 1.6)})`);
      gr.addColorStop(1, "rgba(255, 190, 90, 0)");
      g.fillStyle = gr;
      g.fillRect(x - r, y - r, r * 2, r * 2);
    }
  }
}

function keep(list: number[], ms: number): void {
  list.push(ms);
  if (list.length > KEPT) list.shift();
}
