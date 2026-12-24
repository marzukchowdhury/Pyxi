// What travels between the things in a scene, and when. Pure functions (tested in courier.test.ts).
import type { SceneEdge, SceneStep } from "../shared/protocol";
import type { Vec3 } from "./layout";

export interface Trip {
  /** Index into the scene's edges. */
  edge: number;
  back: boolean;
}

export const TRIP_MS = 2300;
const REST_MS = 500;

/** Which edges this step lights, in the order it names them. "a->b" means that direction; it
 * stands for the edge drawn the other way only when there is no edge from a to b. */
export function tripsFor(edges: Pick<SceneEdge, "from" | "to" | "kind" | "bidirectional">[], step?: Pick<SceneStep, "edges">): { lit: Set<number>; trips: Trip[] } {
  const lit = new Set<number>();
  const trips: Trip[] = [];
  if (!step?.edges?.length) {
    edges.forEach((e, i) => {
      lit.add(i);
      if (e.kind === "flow") trips.push({ edge: i, back: false }, ...(e.bidirectional ? [{ edge: i, back: true }] : []));
    });
    return { lit, trips };
  }
  for (const named of step.edges) {
    const [key, nth] = named.split("#"); // "a->b#2": only the second road from a to b
    let hits = edges.flatMap((e, i) => (`${e.from}->${e.to}` === key ? [i] : []));
    const back = !hits.length;
    if (back) hits = edges.flatMap((e, i) => (`${e.to}->${e.from}` === key ? [i] : []));
    if (nth && hits[Number(nth) - 1] !== undefined) hits = [hits[Number(nth) - 1]];
    for (const i of hits) {
      if (lit.has(i)) continue;
      lit.add(i);
      if (edges[i].kind === "link") continue;
      trips.push({ edge: i, back });
      if (edges[i].bidirectional) trips.push({ edge: i, back: !back });
    }
  }
  return { lit, trips };
}

/** How far along its road trip `i` of `n` is, `ms` into the step (null: not on the road). A few
 * trips take turns, so you can follow the story; many run together, or it would never end. */
export function progress(i: number, n: number, ms: number): number | null {
  if (n > 4) {
    const t = (((ms - i * 180) % (TRIP_MS + REST_MS)) + TRIP_MS + REST_MS) % (TRIP_MS + REST_MS);
    return ms < i * 180 || t > TRIP_MS ? null : t / TRIP_MS;
  }
  const t = (ms % (n * TRIP_MS + REST_MS)) - i * TRIP_MS;
  return t < 0 || t >= TRIP_MS ? null : t / TRIP_MS;
}

const NOISE = "#x7%k@9&Zq3?R8*vT5=";
/** Pure: the words as someone on the road would see them. Readable at both ends when `sealed`,
 * noise in between; `tick` keeps the noise moving. */
export function overheard(says: string, sealed: boolean, t: number, tick: number): string {
  if (!sealed) return says;
  const closed = Math.min(1, Math.max(0, Math.min((t - 0.08) / 0.14, (0.92 - t) / 0.14)));
  const upTo = Math.round(says.length * closed);
  return [...says].map((c, i) => (i < upTo && c !== " " ? NOISE[(i * 7 + tick * 5 + c.charCodeAt(0)) % NOISE.length] : c)).join("");
}

export interface Spot { x: number; y: number; w: number; h: number }
/** Which of the places a label could go covers the least of the labels already there (the first
 * one on a tie: the middle of the road). */
export function clearest(places: { x: number; y: number }[], w: number, h: number, taken: Spot[]): number {
  let best = 0;
  let least = Infinity;
  places.forEach((p, i) => {
    let covered = 0;
    for (const t of taken) {
      const ox = (w + t.w) / 2 + 4 - Math.abs(p.x - t.x);
      const oy = (h + t.h) / 2 + 4 - Math.abs(p.y - t.y);
      if (ox > 0 && oy > 0) covered += ox * oy;
    }
    if (covered < least - 1) [best, least] = [i, covered];
  });
  return best;
}

/** Where a road starts, bends and ends: it stops at the things' edges, and the way back takes
 * the other side, so a question and its answer never lie on top of each other. */
export function road(a: Vec3, b: Vec3, returning: boolean, gap = 0.95, curve = 1): { start: Vec3; mid: Vec3; end: Vec3 } {
  const d: Vec3 = [b[0] - a[0], b[1] - a[1], b[2] - a[2]];
  const len = Math.hypot(...d) || 1;
  const trim = Math.min(gap, len * 0.3);
  const at = (s: number): Vec3 => [a[0] + (d[0] / len) * s, a[1] + (d[1] / len) * s, a[2] + (d[2] / len) * s];
  const start = at(trim);
  const end = at(len - trim);
  const bend = Math.min(1.1, len * 0.15) * curve; // many roads: nearly straight, or they tangle
  // Always the upper side for the way there, whichever way it runs; the way back goes under.
  const flip = d[0] < 0 ? -1 : 1;
  const side = returning ? -1 : 1;
  const nx = (-d[1] / len) * flip * side;
  const ny = (d[0] / len) * flip * side;
  const c = at(len / 2);
  return { start, end, mid: [c[0] + nx * bend * 2, c[1] + ny * bend * 2, c[2] + bend * 0.6] };
}
