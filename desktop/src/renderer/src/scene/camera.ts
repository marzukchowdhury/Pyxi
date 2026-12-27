/**
 * Camera moves between beats. The camera orbits its subject rather than gliding in a straight
 * line (a straight chord from a side view to a top view cuts through the model and swings the
 * horizon); each coordinate follows a critically damped spring, so a move starts gently, never
 * overshoots and settles without the last-moment creep of a plain lerp.
 */

/** One critically damped spring step (Game Programming Gems 4, "smooth damp"). */
export function smoothDamp(current: number, target: number, velocity: { v: number }, smoothTime: number, dt: number): number {
  const st = Math.max(1e-4, smoothTime);
  const omega = 2 / st;
  const x = omega * dt;
  const exp = 1 / (1 + x + 0.48 * x * x + 0.235 * x * x * x);
  const change = current - target;
  const temp = (velocity.v + omega * change) * dt;
  velocity.v = (velocity.v - omega * temp) * exp;
  let out = target + (change + temp) * exp;
  // Never overshoot the target.
  if (target - current > 0 === out > target) {
    out = target;
    velocity.v = (out - target) / Math.max(dt, 1e-6);
  }
  return out;
}

/** The same angle as `to`, unwrapped to be the shortest turn away from `from`. */
export function nearestAngle(from: number, to: number): number {
  const TAU = Math.PI * 2;
  let d = (to - from) % TAU;
  if (d > Math.PI) d -= TAU;
  if (d < -Math.PI) d += TAU;
  return from + d;
}

/** Much wider and deeper than it is tall: a chip, a circuit board, a phone lying down. */
export function isFlat(span: [number, number, number]): boolean {
  return span[1] > 0 && span[1] < 0.3 * Math.min(span[0], span[2]);
}

export type Extent = { min: [number, number, number]; max: [number, number, number] };

/**
 * How wide and deep the subject is, for a view from its side: a thin slab under everything (grass,
 * a floor, a road) is not the subject. A horse on a long strip of grass was seen end-on, because
 * the strip was longer than the horse and lay the other way (live, 25 December).
 */
export function subjectSpan(parts: Extent[]): [number, number, number] {
  const spanOf = (of: Extent[]): [number, number, number] =>
    [0, 1, 2].map((i) => Math.max(...of.map((p) => p.max[i])) - Math.min(...of.map((p) => p.min[i]))) as [number, number, number];
  if (!parts.length) return [1, 1, 1];
  const whole = spanOf(parts);
  const bottom = Math.min(...parts.map((p) => p.min[1]));
  const rest = parts.filter((p) => {
    const [w, h, d] = spanOf([p]);
    const under = p.max[1] - bottom < 0.15 * whole[1];
    return !(under && h < 0.15 * Math.min(w, d) && Math.max(w / whole[0], d / whole[2]) > 0.6);
  });
  return rest.length ? spanOf(rest) : whole;
}

/** From in front, to one side, and well above: the top face and two edges all show. */
export const THREE_QUARTER: [number, number, number] = [0.7, 0.85, 1.1];

/**
 * The direction to look at a flat thing from, or null to keep the beat's own view. From the
 * usual low angle a flat thing is a sliver, and straight from above it is a diagram with no
 * depth (live: an AI chip that opened as flat coloured tiles). So its three-quarter views are
 * lifted, and it never opens seen from straight above; a later beat may still look down on it.
 */
export function flatView(camera: string, span: [number, number, number], firstBeat: boolean): [number, number, number] | null {
  if (!isFlat(span)) return null;
  if (camera === "iso" || camera === "wide" || camera === "close") return THREE_QUARTER;
  return camera === "top" && firstBeat ? THREE_QUARTER : null;
}

/**
 * Where to look from to see a model the way its photo was taken: `azimuth` degrees round from
 * straight in front (+z; 90 is from the model's +x side), `elevation` degrees above level. The
 * same sum as view_axes in scenes/raster.py, which is what the model was checked from.
 */
export function photoDirection(azimuth: number, elevation: number): [number, number, number] {
  const az = (azimuth * Math.PI) / 180;
  const el = (Math.max(-89, Math.min(89, elevation)) * Math.PI) / 180;
  return [Math.sin(az) * Math.cos(el), Math.sin(el), Math.cos(az) * Math.cos(el)];
}

/** The angle a photo was taken from, if it is one the camera can go to (null for anything else). */
export function photoAngle(view: unknown): [number, number] | null {
  if (!Array.isArray(view) || view.length < 2) return null;
  const [az, el] = view;
  if (typeof az !== "number" || typeof el !== "number" || !Number.isFinite(az) || !Number.isFinite(el)) return null;
  return [az, Math.max(-89, Math.min(89, el))];
}

export interface Orbit {
  radius: number;
  /** Around the vertical axis, radians (0 = looking down -z from +z). */
  theta: number;
  /** From straight up, radians (0 = top, PI = below). */
  phi: number;
}

/** Offset from the target (camera minus target) to orbit coordinates. */
export function toOrbit(x: number, y: number, z: number): Orbit {
  const radius = Math.max(1e-6, Math.hypot(x, y, z));
  return { radius, theta: Math.atan2(x, z), phi: Math.acos(Math.min(1, Math.max(-1, y / radius))) };
}

export function fromOrbit(o: Orbit): [number, number, number] {
  const s = Math.sin(o.phi) * o.radius;
  return [s * Math.sin(o.theta), Math.cos(o.phi) * o.radius, s * Math.cos(o.theta)];
}

const POLE = 0.06; // keep clear of straight up/down, where the heading flips

export interface OrbitSpring {
  orbit: Orbit;
  vr: { v: number };
  vt: { v: number };
  vp: { v: number };
}

export function orbitSpring(o: Orbit): OrbitSpring {
  return { orbit: { ...o }, vr: { v: 0 }, vt: { v: 0 }, vp: { v: 0 } };
}

/** Moves the spring one frame toward `goal`. Distance eases on a slightly slower spring than
 * the angle, so a move reads as "swing round, then settle in" rather than a zoom. */
export function stepOrbit(s: OrbitSpring, goal: Orbit, smoothTime: number, dt: number): Orbit {
  const o = s.orbit;
  o.theta = smoothDamp(o.theta, nearestAngle(o.theta, goal.theta), s.vt, smoothTime, dt);
  o.phi = smoothDamp(o.phi, Math.min(Math.PI - POLE, Math.max(POLE, goal.phi)), s.vp, smoothTime, dt);
  // Distance in log space: going from 4 to 40 units feels as even as 40 to 4.
  const lr = { v: s.vr.v };
  const r = Math.exp(smoothDamp(Math.log(o.radius), Math.log(Math.max(1e-4, goal.radius)), lr, smoothTime * 1.15, dt));
  s.vr.v = lr.v;
  o.radius = r;
  return o;
}
