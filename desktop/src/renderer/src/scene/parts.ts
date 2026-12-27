/**
 * Part geometry and materials for object scenes. Every shape fills its part's bounding box
 * (`size`), with its long axis along `axis`, so the model never has to stack rotations just to
 * lay a cylinder on its side.
 */
import * as THREE from "three";
import { RoundedBoxGeometry } from "three/examples/jsm/geometries/RoundedBoxGeometry.js";
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js";
import type { Axis, Material, Part } from "../shared/protocol";
import { hollowProfile, loftGeometry } from "./loft";
import { blobGeometry, limbGeometry } from "./organic";
import { applySurface, type Surface, SURFACES, surfaceUVs } from "./surface";

export interface Built {
  geometry: THREE.BufferGeometry;
  /** Mesh scale: unit shapes are stretched to the box; shapes built at true size use [1,1,1]. */
  scale: [number, number, number];
  /** Where a tag should point, when the middle of the part's box is not on the part (a bent limb). */
  anchor?: [number, number, number];
}

/** The middle of a spine, on the spine. */
function midway(path: number[][]): [number, number, number] {
  const pts = path.map((v) => new THREE.Vector3(v[0], v[1], v[2]));
  const m = (pts.length > 2 ? new THREE.CatmullRomCurve3(pts, false, "centripetal") : new THREE.LineCurve3(pts[0], pts[1])).getPoint(0.5);
  return [m.x, m.y, m.z];
}

const TAU = Math.PI * 2;

/** Rotate a geometry whose long axis is +y so it lies along `axis` instead. */
function alongAxis(g: THREE.BufferGeometry, axis: Axis): THREE.BufferGeometry {
  if (axis === "x") g.rotateZ(-Math.PI / 2);
  else if (axis === "z") g.rotateX(Math.PI / 2);
  return g;
}

/** Rotate a geometry whose long axis is +z (extrusions) so it lies along `axis`. */
function fromZ(g: THREE.BufferGeometry, axis: Axis): THREE.BufferGeometry {
  if (axis === "y") g.rotateX(Math.PI / 2);
  else if (axis === "x") g.rotateY(-Math.PI / 2);
  return g;
}

const idx = { x: 0, y: 1, z: 2 } as const;
const across = (size: number[], axis: Axis) => {
  const others = [0, 1, 2].filter((i) => i !== idx[axis]);
  return Math.min(size[others[0]], size[others[1]]);
};

function gearShape(teeth: number): THREE.Shape {
  const outer = 0.5;
  const root = 0.41;
  const s = new THREE.Shape();
  const n = teeth * 4;
  for (let i = 0; i <= n; i++) {
    const a = (i / n) * TAU;
    // Trapezoid teeth: root, rise, tip, fall.
    const r = i % 4 === 1 || i % 4 === 2 ? outer : root;
    const x = Math.cos(a) * r;
    const y = Math.sin(a) * r;
    if (i === 0) s.moveTo(x, y);
    else s.lineTo(x, y);
  }
  const hole = new THREE.Path();
  hole.absarc(0, 0, 0.11, 0, TAU, true);
  s.holes.push(hole);
  return s;
}

/** A 3D arrow for flows and forces: a tube along `path` (or the axis) with a cone at the end. */
export function arrowGeometry(p: Part): THREE.BufferGeometry {
  const len = Math.max(0.2, p.size[idx[p.axis]]);
  const run = p.path && p.path.length >= 2 ? p.path : [axisPoint([0, -len / 2, 0], p.axis), axisPoint([0, len / 2, 0], p.axis)];
  const pts = run.map((v) => new THREE.Vector3(...v));
  const r = p.radius ?? Math.max(0.05, Math.min(0.2, across(p.size, p.axis) / 4));
  const head = Math.max(r * 3.2, 0.12);
  const tip = pts[pts.length - 1];
  const dir = tip.clone().sub(pts[pts.length - 2]).normalize();
  // The shaft stops where the head begins.
  const shaftEnd = tip.clone().addScaledVector(dir, -head * 0.9);
  const shaftPts = [...pts.slice(0, -1), shaftEnd];
  const shaft = shaftPts.length > 2
    ? new THREE.TubeGeometry(new THREE.CatmullRomCurve3(shaftPts), 48, r, 12, false)
    : new THREE.TubeGeometry(new THREE.LineCurve3(shaftPts[0], shaftPts[1]), 4, r, 12, false);
  const cone = new THREE.ConeGeometry(r * 2.4, head, 24, 1);
  cone.translate(0, head / 2, 0);
  cone.applyQuaternion(new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 1, 0), dir));
  cone.translate(shaftEnd.x, shaftEnd.y, shaftEnd.z);
  return mergeGeometries([shaft.toNonIndexed(), cone.toNonIndexed()]) ?? shaft;
}

function axisPoint(v: number[], axis: Axis): number[] {
  // [0, d, 0] along y becomes the same distance along the chosen axis.
  const d = v[1];
  return axis === "x" ? [d, 0, 0] : axis === "z" ? [0, 0, d] : [0, d, 0];
}

/** A unit cylinder (radius 0.5 at most, height 1) whose rims are softened by a small bevel. */
function beveledCylinder(top: number, bottom: number): THREE.BufferGeometry {
  const e = 0.035;
  const pts = [
    new THREE.Vector2(0, -0.5),
    new THREE.Vector2(Math.max(0, bottom - e), -0.5),
    new THREE.Vector2(bottom, -0.5 + e),
    new THREE.Vector2(top, 0.5 - e),
    new THREE.Vector2(Math.max(0, top - e), 0.5),
    new THREE.Vector2(0, 0.5),
  ];
  return new THREE.LatheGeometry(pts, 48);
}

/** Does this part get surface detail? Light, flows and tags have no surface to draw on. */
export function surfaceOf(p: Pick<Part, "surface" | "shape" | "material">): Surface | null {
  if (!p.surface || !(SURFACES as readonly string[]).includes(p.surface)) return null;
  if (p.shape === "arrow" || p.shape === "marker" || p.shape === "asset" || p.material === "emissive") return null;
  return p.surface as Surface;
}

export function buildGeometry(p: Part): Built {
  const built = shapeGeometry(p);
  const kind = surfaceOf(p);
  if (!kind || p.shape === "kit") return built;
  const mapped = surfaceUVs(built.geometry, built.scale, p.size, kind, p.density ?? 1);
  built.geometry.dispose();
  return { ...built, geometry: mapped };
}

function shapeGeometry(p: Part): Built {
  const [sx, sy, sz] = p.size;
  const unit: [number, number, number] = [sx, sy, sz];
  switch (p.shape) {
    case "sphere":
      return { geometry: new THREE.SphereGeometry(0.5, 48, 32), scale: unit };
    case "cylinder": {
      // taper = radius at the +axis end / radius at the -axis end.
      const t = p.taper ?? 1;
      const top = 0.5 * Math.min(1, t);
      const bottom = 0.5 * Math.min(1, t > 0 ? 1 / t : 1);
      return { geometry: alongAxis(beveledCylinder(top, bottom), p.axis), scale: unit };
    }
    case "cone":
      return { geometry: alongAxis(new THREE.ConeGeometry(0.5, 1, 48, 1), p.axis), scale: unit };
    case "capsule": {
      // Built at true size so the round caps stay round.
      const len = p.size[idx[p.axis]];
      const r = across(p.size, p.axis) / 2;
      const g = alongAxis(new THREE.CapsuleGeometry(r, Math.max(0.001, len - 2 * r), 10, 32), p.axis);
      return { geometry: g, scale: [1, 1, 1] };
    }
    case "torus": {
      const thick = p.size[idx[p.axis]];
      const d = across(p.size, p.axis);
      const g = new THREE.TorusGeometry(Math.max(0.001, (d - thick) / 2), thick / 2, 20, 64);
      return { geometry: fromZ(g, p.axis), scale: [1, 1, 1] };
    }
    case "ring": {
      // A flat washer: a rectangle spun around the axis.
      const h = p.size[idx[p.axis]];
      const r = across(p.size, p.axis) / 2;
      const ri = r * 0.62;
      const pts = [new THREE.Vector2(ri, -h / 2), new THREE.Vector2(r, -h / 2), new THREE.Vector2(r, h / 2), new THREE.Vector2(ri, h / 2), new THREE.Vector2(ri, -h / 2)];
      return { geometry: alongAxis(new THREE.LatheGeometry(pts, 64), p.axis), scale: [1, 1, 1] };
    }
    case "wedge": {
      const s = new THREE.Shape([new THREE.Vector2(-0.5, -0.5), new THREE.Vector2(0.5, -0.5), new THREE.Vector2(-0.5, 0.5)]);
      const g = new THREE.ExtrudeGeometry(s, { depth: 1, bevelEnabled: false });
      g.translate(0, 0, -0.5);
      return { geometry: g, scale: unit };
    }
    case "gear": {
      const g = new THREE.ExtrudeGeometry(gearShape(p.teeth ?? 16), { depth: 1, bevelEnabled: false, curveSegments: 4 });
      g.translate(0, 0, -0.5);
      return { geometry: fromZ(g, p.axis), scale: unit };
    }
    case "spring": {
      const len = p.size[idx[p.axis]];
      const d = across(p.size, p.axis);
      const wire = Math.max(0.006, d * 0.06);
      const R = Math.max(0.001, d / 2 - wire);
      const turns = p.turns ?? 8;
      const pts: THREE.Vector3[] = [];
      const steps = Math.ceil(turns * 28);
      for (let i = 0; i <= steps; i++) {
        const u = i / steps;
        const a = u * turns * TAU;
        pts.push(new THREE.Vector3(Math.cos(a) * R, -len / 2 + u * len, Math.sin(a) * R));
      }
      const g = new THREE.TubeGeometry(new THREE.CatmullRomCurve3(pts), steps, wire, 10, false);
      return { geometry: alongAxis(g, p.axis), scale: [1, 1, 1] };
    }
    case "tube": {
      const pts = (p.path ?? [[0, -0.5, 0], [0, 0.5, 0]]).map((v) => new THREE.Vector3(...v));
      const curve = new THREE.CatmullRomCurve3(pts, false, "centripetal");
      const r = p.radius ?? Math.max(0.01, across(p.size, p.axis) / 2);
      return { geometry: new THREE.TubeGeometry(curve, Math.max(16, pts.length * 24), r, 14, false), scale: [1, 1, 1], anchor: p.path ? midway(p.path) : undefined };
    }
    case "limb": {
      // A living thing's body, limb or tail: thick where its radii say, round at both ends.
      const len = p.size[idx[p.axis]];
      const path = p.path ?? [axisPoint([0, -len / 2, 0], p.axis), axisPoint([0, len / 2, 0], p.axis)];
      const radii = p.radii?.length ? p.radii : [p.radius ?? Math.max(0.01, across(p.size, p.axis) / 2)];
      return { geometry: limbGeometry(path, radii, p.squash ?? 1), scale: [1, 1, 1], anchor: midway(path) };
    }
    case "blob": {
      const lumps = p.lumps?.length || p.path ? (p.lumps ?? []) : [[0, 0, 0, sx / 2, sy / 2, sz / 2]];
      // Its tag points at its biggest lump: the middle of the whole can be a hollow between two.
      const big = lumps.reduce<number[] | null>((a, l) => (!a || l[3] * (l[4] ?? l[3]) * (l[5] ?? l[3]) > a[3] * (a[4] ?? a[3]) * (a[5] ?? a[3]) ? l : a), null);
      const anchor: [number, number, number] | undefined = big ? [big[0], big[1], big[2]] : p.path ? midway(p.path) : undefined;
      return { geometry: blobGeometry(lumps, p.path, p.radii ?? (p.radius ? [p.radius] : null), p.blend ?? 0.5), scale: [1, 1, 1], anchor };
    }
    case "extrude": {
      const prof = p.profile ?? [[-0.5, -0.5], [0.5, -0.5], [0.5, 0.5], [-0.5, 0.5]];
      const depth = p.size[idx[p.axis === "y" ? "y" : p.axis]];
      const shape = new THREE.Shape(prof.map(([x, y]) => new THREE.Vector2(x, y)));
      // `bevel` rounds the edges over (a car body, a phone): a share of the thickness, and
      // never more of the outline than a third of its smaller side, so a thin fin keeps its shape.
      const xs = prof.map((q) => q[0]), ys = prof.map((q) => q[1]);
      const small = Math.min(Math.max(...xs) - Math.min(...xs), Math.max(...ys) - Math.min(...ys));
      const soft = p.bevel != null && p.bevel > 0;
      const bevel = soft ? Math.min(depth * p.bevel!, depth * 0.49, small * 0.33) : Math.min(0.04, depth * 0.25);
      // A soft edge is cut into the outline (the part keeps its written size); the hairline one sits on it, as before.
      const g = new THREE.ExtrudeGeometry(shape, { depth: Math.max(0.001, depth - bevel * 2), bevelEnabled: true, bevelSize: bevel, bevelThickness: bevel, bevelOffset: soft ? -bevel : 0, bevelSegments: soft ? 6 : 2 });
      g.translate(0, 0, -depth / 2 + bevel);
      return { geometry: fromZ(g, p.axis), scale: [1, 1, 1] };
    }
    case "lathe": {
      // [[along, radius], ...] turned round the axis, closed at both ends, at true size.
      const prof = (p.profile ?? [[-0.5, 0.5], [0.5, 0.5]]).map(([a, r]) => new THREE.Vector2(Math.max(0, r), a));
      if (p.wall != null && p.wall > 0) {
        // A hollow vessel, open at its +axis end: the outside as written (smoothed), then over
        // the rim and down the inside to a floor as thick as the wall.
        if (prof[0].y > prof[prof.length - 1].y) prof.reverse();
        const outer = prof.length >= 4 ? new THREE.SplineCurve(prof).getSpacedPoints(Math.min(72, prof.length * 8)) : prof;
        const walls = hollowProfile(outer.map((q) => [q.x, q.y]), p.wall).map(([r, a]) => new THREE.Vector2(r, a));
        if (walls[0].x > 0) walls.unshift(new THREE.Vector2(0, walls[0].y));
        return { geometry: alongAxis(new THREE.LatheGeometry(walls, 64), p.axis), scale: [1, 1, 1] };
      }
      if (prof[0].x > 0) prof.unshift(new THREE.Vector2(0, prof[0].y));
      if (prof[prof.length - 1].x > 0) prof.push(new THREE.Vector2(0, prof[prof.length - 1].y));
      // A turned profile needs a smooth outline: resample it as a curve unless it's very short.
      const pts = prof.length >= 4 ? new THREE.SplineCurve(prof).getSpacedPoints(Math.min(96, prof.length * 8)) : prof;
      pts[0].x = 0;
      pts[pts.length - 1].x = 0;
      const g = new THREE.LatheGeometry(pts, 64);
      return { geometry: alongAxis(g, p.axis), scale: [1, 1, 1] };
    }
    case "loft": {
      const sections = p.sections?.length ? p.sections : [[-sx / 2, sz, sy, 0, 1], [sx / 2, sz, sy, 0, 1]];
      return { geometry: loftGeometry(sections, p.axis), scale: [1, 1, 1] };
    }
    case "arrow":
      return { geometry: arrowGeometry(p), scale: [1, 1, 1] };
    case "marker":
      return { geometry: new THREE.SphereGeometry(0.01, 4, 2), scale: [1, 1, 1] };
    case "plane":
      return { geometry: new THREE.BoxGeometry(1, 1, 1), scale: [sx, Math.max(0.004, sy), sz] };
    case "rounded_box":
      return { geometry: new RoundedBoxGeometry(sx, sy, sz, 3, Math.min(sx, sy, sz) * 0.2), scale: [1, 1, 1] };
    case "box":
    default: {
      // Real parts are never razor-edged: a hairline bevel (built at true size, so it stays
      // even) catches a highlight along every edge.
      const r = Math.min(sx, sy, sz) * 0.06;
      return { geometry: new RoundedBoxGeometry(sx, sy, sz, 2, r), scale: [1, 1, 1] };
    }
  }
}

interface Preset {
  color: string;
  metalness: number;
  roughness: number;
  clearcoat?: number;
  sheen?: number;
  opacity?: number;
  emissive?: boolean;
}

export const MATERIALS: Record<Material, Preset> = {
  metal: { color: "#c9ced6", metalness: 1, roughness: 0.22 },
  brushed_metal: { color: "#b4b9c1", metalness: 0.92, roughness: 0.4 },
  dark_metal: { color: "#474c56", metalness: 0.85, roughness: 0.34, clearcoat: 0.2 },
  gold: { color: "#e0b25a", metalness: 1, roughness: 0.2 },
  plastic: { color: "#dde1e7", metalness: 0, roughness: 0.38, clearcoat: 0.35 },
  rubber: { color: "#2a2d33", metalness: 0, roughness: 0.88, sheen: 0.4 },
  glass: { color: "#d3e8ff", metalness: 0.1, roughness: 0.04, clearcoat: 1, opacity: 0.42 },
  painted: { color: "#9aa5b2", metalness: 0.35, roughness: 0.36, clearcoat: 1 },
  fabric: { color: "#8b8f7a", metalness: 0, roughness: 0.95, sheen: 1 },
  wood: { color: "#a4743f", metalness: 0, roughness: 0.64, clearcoat: 0.15 },
  ceramic: { color: "#f2f0ea", metalness: 0, roughness: 0.18, clearcoat: 0.7 },
  skin: { color: "#e2b08e", metalness: 0, roughness: 0.55, sheen: 0.5 },
  emissive: { color: "#ffb347", metalness: 0, roughness: 1, emissive: true },
  // Electronics, as they are: a die is a dark mirror, a board is dull lacquer over glass
  // fibre, solder is soft grey, copper is warm, anodized aluminium is satin and dark.
  silicon: { color: "#2b303c", metalness: 0.8, roughness: 0.16, clearcoat: 0.5 },
  pcb: { color: "#1f5a36", metalness: 0, roughness: 0.52, clearcoat: 0.4 },
  solder: { color: "#b9bcc0", metalness: 1, roughness: 0.42 },
  copper: { color: "#c47a4a", metalness: 1, roughness: 0.3 },
  anodized: { color: "#3a3d44", metalness: 0.8, roughness: 0.52 },
};

const rgb = (c: THREE.Color): [number, number, number] => {
  const hex = c.getHex(THREE.SRGBColorSpace);
  return [((hex >> 16) & 255) / 255, ((hex >> 8) & 255) / 255, (hex & 255) / 255];
};

/**
 * Edge light: a thin cool fresnel rim on every surface, so silhouettes and curvature read on any
 * wallpaper, light or dark, the way a product shot's rim light does. Done in the material (one
 * shared program, no extra pass), so it costs next to nothing.
 */
const RIM = new THREE.Color("#9ecbff");
function addRim(m: THREE.MeshStandardMaterial, strength: number, tint: THREE.Color = RIM) {
  const rim = { value: strength };
  m.userData.rim = rim;
  m.onBeforeCompile = (shader) => {
    shader.uniforms.rimStrength = rim;
    shader.uniforms.rimColor = { value: tint };
    shader.fragmentShader = shader.fragmentShader
      .replace("#include <common>", "#include <common>\nuniform float rimStrength;\nuniform vec3 rimColor;")
      .replace(
        "#include <emissivemap_fragment>",
        `#include <emissivemap_fragment>
        {
          float facing = clamp(abs(dot(normal, normalize(vViewPosition))), 0.0, 1.0);
          float rim = pow(1.0 - facing, 3.2);
          totalEmissiveRadiance += rimColor * rim * rimStrength;
        }`,
      );
  };
  m.customProgramCacheKey = () => "pyxi-rim";
}

/** Car paint, by the name its maker gave it ("Paint 1 Carmine"). */
export const isPaint = (m: THREE.Material): boolean => /\bpaint\b/i.test(m.name);

/** Does this real model wear paint (a car)? Then its windows are car windows. */
export function wearsPaint(scene: THREE.Object3D): boolean {
  let found = false;
  scene.traverse((o) => {
    const mat = (o as THREE.Mesh).material;
    if (mat) found ||= (Array.isArray(mat) ? mat : [mat]).some(isPaint);
  });
  return found;
}

/** Lacquer over colour, as on a new car: a smooth clear coat that mirrors the lights sharply,
 * and under it only a whisper of the metal flake. At full strength the flake, seen from a few
 * metres, was sandpaper. */
function lacquer(m: THREE.MeshStandardMaterial): THREE.MeshPhysicalMaterial {
  const p = (m as THREE.MeshPhysicalMaterial).isMeshPhysicalMaterial
    ? (m as THREE.MeshPhysicalMaterial)
    : new THREE.MeshPhysicalMaterial().copy(m as THREE.MeshPhysicalMaterial);
  p.clearcoat = 1;
  p.clearcoatRoughness = 0.03;
  p.metalness = Math.min(p.metalness, 0.72);
  p.roughness = Math.max(p.roughness, 0.34);
  p.normalScale.multiplyScalar(0.16);
  return p;
}

/**
 * A real model's own material, made ready for the stage: its own copy (so this part can fade,
 * ghost and glow by itself), the same edge light as everything else, and a note of what it was
 * (see-through glass stays see-through; its own glow is kept).
 */
export function prepareAssetMaterial(src: THREE.Material, style: string, painted = false, colour?: string | null): THREE.MeshStandardMaterial {
  let base = (src as THREE.MeshStandardMaterial).isMeshStandardMaterial
    ? (src as THREE.MeshStandardMaterial).clone()
    : new THREE.MeshStandardMaterial({ color: (src as THREE.MeshBasicMaterial).color ?? new THREE.Color("#c9ced6"), map: (src as THREE.MeshBasicMaterial).map ?? null });
  // Transmission glass (a bulb, a clock face, a visor) needs a render pass of what's behind it,
  // and on a transparent stage that comes out black: make it plain see-through glass instead.
  const phys = base as THREE.MeshPhysicalMaterial;
  if (phys.isMeshPhysicalMaterial && phys.transmission > 0) {
    phys.transmission = 0;
    phys.transparent = true;
    phys.opacity = Math.min(phys.opacity, 0.32);
    phys.roughness = Math.min(phys.roughness, 0.15);
    phys.depthWrite = false;
    if (painted) {
      // A car's windows are tinted: dark, with the lights on them. White glass over a dark
      // cabin was a milky veil.
      phys.color.set("#0a0f14");
      phys.opacity = 0.5;
      phys.roughness = 0.02;
      phys.clearcoat = 1;
      phys.clearcoatRoughness = 0.02;
    }
  }
  const paint = isPaint(src) && style !== "blueprint" && style !== "xray";
  if (paint) base = lacquer(base);
  // The body colour they asked for. "Paint 2" is the trim (a dark bonnet panel): it stays.
  if (isPaint(src) && style !== "blueprint" && colour && !/\b2\b/.test(src.name)) base.color.set(colour);
  base.userData = {
    factor: base.transparent ? base.opacity : 1,
    baseTransparent: base.transparent,
    baseEmissive: base.emissiveIntensity,
  };
  if (style === "blueprint") {
    base.color.set("#1d3557");
    base.map = null;
    base.metalness = 0;
    base.roughness = 1;
  }
  base.envMapIntensity = paint ? 1.25 : 1;
  // The cool edge light turns red paint purple: on paint the edge is the paint's own colour.
  if (paint) addRim(base, 0.1, base.color.clone().lerp(new THREE.Color("#ffffff"), 0.25));
  else addRim(base, style === "blueprint" ? 0.9 : style === "xray" ? 0.7 : 0.16);
  if (style === "xray") base.userData.factor *= 0.28;
  return base;
}

export function makeMaterial(p: Part, style: string): THREE.MeshPhysicalMaterial {
  const preset = MATERIALS[p.material] ?? MATERIALS.plastic;
  const color = new THREE.Color(p.color ?? preset.color);
  const m = new THREE.MeshPhysicalMaterial({
    color,
    metalness: preset.metalness,
    roughness: preset.roughness,
    clearcoat: preset.clearcoat ?? 0,
    clearcoatRoughness: p.material === "painted" ? 0.04 : 0.12,
    sheen: preset.sheen ?? 0,
    sheenRoughness: 0.6,
    sheenColor: color.clone().lerp(new THREE.Color("#ffffff"), 0.4),
    envMapIntensity: p.material === "glass" ? 2.2 : preset.metalness > 0.5 ? 1.25 : 1,
    specularIntensity: p.material === "glass" ? 1 : 0.8,
    side: p.shape === "plane" || p.shape === "extrude" ? THREE.DoubleSide : THREE.FrontSide,
  });
  if (preset.emissive) {
    // Glow without clipping to yellow-white: a hot colour stays that colour.
    m.color.multiplyScalar(0.35);
    m.emissive = color.clone();
    m.emissiveIntensity = 1.15;
  }
  if (style === "blueprint") {
    m.color.set("#1d3557");
    m.metalness = 0;
    m.roughness = 1;
    m.clearcoat = 0;
    m.sheen = 0;
  } else {
    // Fine detail the builder asked for: pins, traces, a die's cells, fins... (scene/surface.ts).
    const kind = surfaceOf(p);
    if (kind) {
      applySurface(m, kind, { color: rgb(color), rough: preset.roughness, metal: preset.metalness });
      m.clearcoat *= 0.5; // a coat of lacquer would smooth the detail away
    }
  }
  // Flows and glowing parts are light already; everything else gets the edge light.
  if (!preset.emissive && p.shape !== "arrow") {
    if (p.material === "painted" && style !== "blueprint" && style !== "xray") addRim(m, 0.14, color.clone().lerp(new THREE.Color("#ffffff"), 0.3));
    else addRim(m, style === "blueprint" ? 0.9 : style === "xray" ? 0.7 : preset.metalness > 0.5 ? 0.28 : 0.2);
  }
  // The part's own opacity (and its motions) multiply this: glass stays glassy when it fades.
  m.userData.factor = (preset.opacity ?? 1) * (style === "xray" ? 0.28 : style === "blueprint" ? 0.55 : 1);
  m.userData.baseEmissive = m.emissiveIntensity;
  return m;
}
