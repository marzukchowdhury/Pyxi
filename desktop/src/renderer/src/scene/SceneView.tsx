/**
 * The 3D explanation renderer: a SceneSpec becomes an animated, explorable React Three Fiber
 * scene. Nodes fly in to their layout positions (exploded pieces lift straight off the real
 * screen), Pyxi's firefly carries each message along its road, one at a time and in the order
 * the step tells it, and each narrated step turns the lights off on whatever it isn't about.
 */
import { Edges, Environment, Lightformer, OrbitControls, QuadraticBezierLine, RoundedBox } from "@react-three/drei";
import { Canvas, type ThreeEvent, useFrame, useLoader, useThree } from "@react-three/fiber";
import { createContext, Suspense, useContext, useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import type { OrbitControls as OrbitControlsImpl } from "three-stdlib";
import type { SceneNode, SceneSpec } from "../shared/protocol";
import { brainUrl } from "../shared/bridge";
import { clearest, overheard, progress, road, type Spot, type Trip, tripsFor } from "./courier";
import { computeLayout, fitDistance, focusBounds, type Layout, type Placed, type Vec3 } from "./layout";
import { PaceContext, usePace, useWake } from "./pace";
import { nodeColor, type Theme, THEMES } from "./themes";
import { CourierContext, DocumentShape, KeyShape, LockShape, makeGlass, Thing, thingFor } from "./things";

export interface Viewport {
  width: number;
  height: number;
  scale: number;
  origin: { x: number; y: number };
}

interface Props {
  scene: SceneSpec;
  step: number;
  hologram: boolean;
  viewport: Viewport;
  cropsBase: string;
  onHover?: (node: SceneNode | null) => void;
  /** Narrating (flows run, nodes bob). Paused or done, the canvas stops drawing until something changes. */
  playing?: boolean;
}

const FOV = 34; // a longer lens: calmer perspective, objects read larger
const FIREFLY = "#ffc76b";

/** The names are ordinary page elements laid over the drawing and moved by its frame loop. One
 * React tree each (drei's Html) lost a label now and then when a step changed as it appeared. */
type Labels = Map<string, HTMLDivElement>;
const LabelContext = createContext<{ current: Labels }>({ current: new Map() });

const seats = new WeakMap<HTMLDivElement, Spot>(); // where each label was last put

/** Keeps the label `id` on a point of the group it sits in. With `others` to choose from (a road
 * has many places for its label), it takes the one that covers no name. */
function LabelAt({ id, position, others }: { id: string; position: Vec3; others?: Vec3[] }) {
  const looked = useRef(0);
  const g = useRef<THREE.Group>(null);
  const labels = useContext(LabelContext);
  const { camera, size } = useThree();
  const at = useMemo(() => new THREE.Vector3(), []);
  useFrame(() => {
    const el = labels.current.get(id);
    if (!el || !g.current) return;
    const px = (v: THREE.Vector3) => ({ x: ((v.x + 1) / 2) * size.width, y: ((1 - v.y) / 2) * size.height });
    if (others && performance.now() - looked.current > 250) {
      looked.current = performance.now();
      const all = [position, ...others];
      const taken = [...labels.current].flatMap(([k, e]) => (k !== id && seats.has(e) ? [seats.get(e)!] : []));
      const places = all.map((p) => px(g.current!.parent!.localToWorld(at.set(...p)).project(camera)));
      g.current.position.set(...all[clearest(places, el.offsetWidth, el.offsetHeight, taken)]);
      g.current.updateMatrixWorld();
    }
    g.current.getWorldPosition(at);
    const away = at.distanceTo(camera.position);
    at.project(camera);
    const { x, y } = px(at);
    el.style.transform = `translate(${x}px, ${y}px) translate(-50%, -50%)`;
    seats.set(el, { x, y, w: el.offsetWidth, h: el.offsetHeight });
    el.style.zIndex = String(Math.max(1, 2000 - Math.round(away * 20))); // the nearer one on top
    el.style.visibility = at.z < 1 ? "visible" : "hidden";
  });
  return <group ref={g} position={position} />;
}
const ease = (t: number) => 1 - Math.pow(1 - Math.min(1, Math.max(0, t)), 3);

export function SceneView({ scene, step, hologram, viewport, cropsBase, onHover, playing = true }: Props) {
  const layout = useMemo(() => computeLayout(scene, viewport), [scene, viewport]);
  const theme = THEMES[scene.theme] ?? THEMES.aurora;
  const current = scene.steps[Math.min(step, scene.steps.length - 1)];
  const revealed = useMemo(() => {
    // Progressive disclosure: a node with a "reveal" step stays hidden until that step.
    const firstReveal = new Map<string, number>();
    scene.steps.forEach((s, i) => s.reveal?.forEach((id) => !firstReveal.has(id) && firstReveal.set(id, i)));
    return (id: string) => (firstReveal.get(id) ?? -1) <= step;
  }, [scene, step]);
  const { lit, trips } = useMemo(() => tripsFor(scene.edges, current), [scene, current]);
  const courier = useRef<THREE.Vector3 | null>(null);
  // A road back beside a road there bends the other way.
  const returning = (i: number) => {
    const { from, to } = scene.edges[i];
    return scene.edges.find((e) => (e.from === from && e.to === to) || (e.from === to && e.to === from))?.from !== from;
  };
  const labels = useRef<Labels>(new Map());
  const label = (id: string) => (el: HTMLDivElement | null) => void (el ? labels.current.set(id, el) : labels.current.delete(id));
  const exploded = scene.layout === "exploded";
  const lifted = !exploded || step > 0 || !hologram; // hologram exploded views start flat on the screen

  return (
    <div className="scene-view">
    <Canvas
      frameloop="demand"
      // Measured without CSS transforms: a panel that grows in (scale .86 to 1) was measured
      // mid-animation, and the drawing stayed that small and off-centre.
      resize={{ offsetSize: true }}
      gl={{ alpha: true, antialias: true }} // premultiplied (the default): without it every soft edge and glow gets a dark rim
      dpr={[1, 2]}
      camera={{ fov: FOV, near: 0.05, far: 400, position: [0, 0, 14] }}
      onCreated={({ gl }) => gl.setClearColor(0x000000, 0)}
      style={{ background: "transparent" }}
    >
      <Pace playing={playing} deps={[scene, step, hologram, viewport, playing]}>
      <ambientLight intensity={0.35} />
      <directionalLight position={[4, 9, 8]} intensity={1.1} />
      <pointLight position={[0, 2, -9]} intensity={60} color={theme.rim} distance={40} />
      {/* Drawn once from these panels, nothing to download: what the glass reflects. */}
      <Environment resolution={128} frames={1} environmentIntensity={0.8}>
        <Lightformer form="rect" intensity={2.2} position={[0, 7, 1]} rotation-x={Math.PI / 2} scale={[12, 6, 1]} />
        <Lightformer form="rect" intensity={1.8} position={[-7, 1.5, 2]} rotation-y={Math.PI / 2.4} scale={[1.4, 9, 1]} />
        <Lightformer form="rect" intensity={1.2} color="#ffe2b8" position={[6, 0.5, 4]} rotation-y={-Math.PI / 2.8} scale={[1.4, 6, 1]} />
      </Environment>
      {theme.grid && hologram && !exploded && (
        <gridHelper args={[60, 40, theme.grid, theme.grid]} position={[0, -layout.extent[1] / 2 - 0.45, 0]}>
          <lineBasicMaterial attach="material" color={theme.grid} transparent opacity={0.35} />
        </gridHelper>
      )}
      <LabelContext.Provider value={labels}>
      <CourierContext.Provider value={courier}>
      <Sway still={exploded}>
      <Suspense fallback={null}>
        {scene.edges.map((e, i) => {
          const a = layout.nodes.get(e.from);
          const b = layout.nodes.get(e.to);
          if (!a || !b || !revealed(e.from) || !revealed(e.to)) return null;
          // Two roads over the same ground (there and back, or sent openly and then sealed): only the one in use shows.
          const twin = scene.edges.some((o, j) => j !== i && ((o.from === e.from && o.to === e.to) || (o.from === e.to && o.to === e.from)) && (lit.has(j) || (!lit.has(i) && j < i)));
          if (twin && !lit.has(i)) return null;
          return (
            <Edge3D key={i} id={`edge ${i}`} from={a} to={b} edge={e} theme={theme} active={lit.has(i)} returning={returning(i)} crowded={scene.edges.length > 10} exploded={exploded}
              trips={trips.flatMap((t, n) => (t.edge === i ? [{ ...t, turn: n }] : []))} total={trips.length} step={step} playing={playing} />
          );
        })}
        {scene.nodes.map((n, i) =>
          revealed(n.id) ? (
            <Node3D
              key={n.id}
              node={n}
              index={i}
              placed={layout.nodes.get(n.id)!}
              theme={theme}
              lifted={lifted}
              dimmed={!!current?.focus.length && !current.focus.includes(n.id)}
              focused={!!current?.focus.includes(n.id)}
              cropsBase={cropsBase}
              onHover={onHover}
            />
          ) : null,
        )}
      </Suspense>
      </Sway>
      </CourierContext.Provider>
      </LabelContext.Provider>
      <CameraRig layout={layout} scene={scene} step={step} hologram={hologram} viewport={viewport} />
      <OrbitControls makeDefault enableDamping dampingFactor={0.08} rotateSpeed={0.7} zoomSpeed={0.8} />
      </Pace>
    </Canvas>
    <div className="scene-labels">
      {scene.nodes.map((n, i) => {
        const placed = layout.nodes.get(n.id);
        if (!placed || !revealed(n.id) || (placed.start && !lifted)) return null;
        const dim = !!current?.focus.length && !current.focus.includes(n.id);
        return (
          <div key={n.id} ref={label(n.id)} className="scene-label">
            <div className={`node-label ${placed.start ? "small" : badge(n) ? "badge" : ""} ${dim ? "dim" : ""} ${current?.focus.includes(n.id) ? "focus" : ""}`} style={{ ["--accent" as string]: nodeColor(theme, i, n.color) }}>
              <b>{n.label}</b>
              {n.detail && !placed.start && <span>{n.detail}</span>}
            </div>
          </div>
        );
      })}
      {scene.edges.map((e, i) => e.label && lit.has(i) && revealed(e.from) && revealed(e.to) && (
        <div key={`edge ${i}`} ref={label(`edge ${i}`)} className="scene-label"><div className="edge-label">{e.label}</div></div>
      ))}
    </div>
    </div>
  );
}

/** The whole scene turns a few degrees and back, so it reads as solid even while nothing moves. */
function Sway({ still, children }: { still: boolean; children: React.ReactNode }) {
  const g = useRef<THREE.Group>(null);
  useFrame(() => {
    if (g.current && !still) g.current.rotation.y = Math.sin(performance.now() / 3400) * 0.055;
  });
  return <group ref={g}>{children}</group>;
}

/** Frames on demand: all the time while it plays (flows travel, nodes bob), a few seconds after
 * anything changes (fly-ins, fades, the camera move), and none once it's paused or done. */
function Pace({ playing, deps, children }: { playing: boolean; deps: unknown[]; children: React.ReactNode }) {
  const live = useRef(playing);
  live.current = playing;
  const wake = usePace(() => live.current, deps);
  return <PaceContext.Provider value={wake}>{children}</PaceContext.Provider>;
}

// ---------------------------------------------------------------------------- camera
function CameraRig({ layout, scene, step, hologram, viewport }: { layout: Layout; scene: SceneSpec; step: number; hologram: boolean; viewport: Viewport }) {
  const { camera, controls } = useThree() as unknown as { camera: THREE.PerspectiveCamera; controls: OrbitControlsImpl | null };
  const anim = useRef<{ from: THREE.Vector3; to: THREE.Vector3; tFrom: THREE.Vector3; tTo: THREE.Vector3; t: number } | null>(null);

  const screenDistance = viewport.height / 100 / 2 / Math.tan(((FOV / 2) * Math.PI) / 180);

  useEffect(() => {
    const s = scene.steps[Math.min(step, scene.steps.length - 1)];
    const exploded = scene.layout === "exploded";
    const focusing = !!(s && s.focus.length && s.camera !== "overview");
    const box = focusing ? focusBounds(layout, s!.focus) : layout;
    let target: Vec3 = box.center;
    if (focusing && scene.nodes.length <= 7) {
      // Leans towards what the step is about, without pushing the others off the edge.
      target = box.center.map((v, k) => layout.center[k] + (v - layout.center[k]) * 0.25) as Vec3;
    }
    // Focus shots keep some context: a small scene hardly moves (a lurch between five things is
    // dizzying), a big one never goes tighter than ~45% of the whole.
    const keep = scene.nodes.length <= 7 ? 0.8 : 0.45;
    const extent: Vec3 = focusing
      ? [Math.max(box.extent[0] * 1.4, layout.extent[0] * keep), Math.max(box.extent[1] * 1.4, layout.extent[1] * keep), box.extent[2]]
      : [...layout.extent];
    if (!exploded) {
      extent[1] += 0.7; // names hang under things: room for the lowest one
      target = [target[0], target[1] - 0.35, target[2]];
    }
    const dist = Math.max(4.5, fitDistance(extent, FOV, Math.max(0.5, camera.aspect || 1.6)));
    const dir = new THREE.Vector3(0.18, 0.2, 1);
    const preset = s?.camera ?? "overview";
    if (preset === "top") dir.set(0.05, 1, 0.35);
    else if (preset === "side") dir.set(1, 0.25, 0.55);
    else if (preset === "front") dir.set(0, 0.04, 1);
    if (exploded && hologram && step === 0) {
      // Frame the real screen exactly: z = 0 maps 1:1 onto the window's pixels.
      target = [0, 0, 0];
      dir.set(0, 0, 1);
    } else if (exploded) dir.set(0.75, 0.32, 1);
    const distance = exploded && hologram && step === 0 ? screenDistance : exploded ? Math.max(dist, layout.radius * 1.3) : dist;
    const to = new THREE.Vector3(...target).add(dir.normalize().multiplyScalar(distance));
    const tTo = new THREE.Vector3(...target);
    const tFrom = controls ? controls.target.clone() : new THREE.Vector3();
    if (!anim.current && exploded && hologram) {
      camera.position.set(0, 0, screenDistance);
      tFrom.set(0, 0, 0);
    }
    anim.current = { from: camera.position.clone(), to, tFrom, tTo, t: 0 };
  }, [scene, step, layout, hologram, camera, controls, screenDistance]);

  useFrame((_, dt) => {
    const a = anim.current;
    if (!a || a.t >= 1) return;
    a.t = Math.min(1, a.t + dt / 1.4);
    const k = ease(a.t);
    camera.position.lerpVectors(a.from, a.to, k);
    const target = new THREE.Vector3().lerpVectors(a.tFrom, a.tTo, k);
    if (controls) {
      controls.target.copy(target);
      controls.update();
    } else camera.lookAt(target);
  });
  return null;
}

// ---------------------------------------------------------------------------- nodes
function Node3D(props: {
  node: SceneNode;
  index: number;
  placed: Placed;
  theme: Theme;
  lifted: boolean;
  dimmed: boolean;
  focused: boolean;
  cropsBase: string;
  onHover?: (node: SceneNode | null) => void;
}) {
  const { node, index, placed, theme, lifted, dimmed, focused, cropsBase, onHover } = props;
  const group = useRef<THREE.Group>(null);
  const born = useRef(performance.now() + index * 45);
  const [hover, setHover] = useState(false);
  const color = nodeColor(theme, index, node.color);
  const start = placed.start ?? [0, 0, 0];
  const target = lifted ? placed.pos : start;

  useFrame((_, dt) => {
    const g = group.current;
    if (!g) return;
    // By time, not by frame: on a slow start (first shaders) a thing that moved a little per
    // frame was still on its way, sitting on top of another one.
    const near = (rate: number) => 1 - Math.exp(-rate * Math.min(dt, 0.25));
    const t = ease((performance.now() - born.current) / 900);
    const goal = new THREE.Vector3(...target);
    if (t < 1 && !placed.start) {
      g.position.lerpVectors(new THREE.Vector3(0, 0, 0), goal, t);
      g.scale.setScalar(Math.max(0.001, t));
    } else {
      g.position.lerp(goal, near(7));
      const s = (focused ? 1.08 : 1) * (hover ? 1.05 : 1);
      g.scale.lerp(new THREE.Vector3(s, s, s), near(10));
    }
    if (!placed.start) g.position.y += Math.sin(performance.now() / 900 + index) * 0.0025;
    g.traverse((o) => {
      const m = (o as THREE.Mesh).material as THREE.MeshStandardMaterial | undefined;
      // Glass things dim by their own light (things.tsx); only flat panels fade.
      if (m && !Array.isArray(m) && m.userData.baseOpacity !== undefined) {
        const base = m.userData.baseOpacity as number;
        m.opacity += ((dimmed ? base * 0.4 : base) - m.opacity) * near(7);
      }
    });
  });

  const wake = useWake();
  const enter = (e: ThreeEvent<PointerEvent>) => {
    e.stopPropagation();
    wake(800); // the hover grow/shrink
    setHover(true);
    onHover?.(node);
  };
  const leave = () => {
    wake(800);
    setHover(false);
    onHover?.(null);
  };

  const [w, h] = placed.size;
  const isFlat = node.shape === "screen" || node.shape === "card";
  return (
    <group ref={group} position={placed.start ?? [0, 0, 0]} onPointerOver={enter} onPointerOut={leave}>
      <Shape node={node} color={color} theme={theme} w={w} h={h} cropsBase={cropsBase} glow={node.glow || focused} light={dimmed ? 0.16 : focused ? 1.5 : node.glow ? 1.2 : 0.8} />
      {(node.glow || focused) && !isFlat && (
        <Halo color={color} size={2.9 * (node.size ?? 1)} on={!dimmed} />
      )}
      <LabelAt id={node.id} position={isFlat ? [0, h / 2 + 0.1, 0] : badge(node) ? [0, 0, 0.62 * (node.size ?? 1)] : [0, -(0.72 * (node.size ?? 1) + 0.38), 0]} />
    </group>
  );
}

let haloMap: THREE.CanvasTexture | null = null;
/** A soft round light, drawn once and shared. */
function softLight(): THREE.CanvasTexture {
  if (haloMap) return haloMap;
  const c = document.createElement("canvas");
  c.width = c.height = 128;
  const g = c.getContext("2d")!;
  const r = g.createRadialGradient(64, 64, 0, 64, 64, 64);
  r.addColorStop(0, "rgba(255,255,255,1)");
  r.addColorStop(0.25, "rgba(255,255,255,.42)");
  r.addColorStop(0.6, "rgba(255,255,255,.1)");
  r.addColorStop(1, "rgba(255,255,255,0)");
  g.fillStyle = r;
  g.fillRect(0, 0, 128, 128);
  haloMap = new THREE.CanvasTexture(c);
  return haloMap;
}

function Halo({ color, size, on }: { color: string; size: number; on: boolean }) {
  return (
    <sprite scale={[size, size, 1]} position={[0, 0, -0.5]}>
      <spriteMaterial map={softLight()} color={color} transparent opacity={on ? 0.26 : 0} blending={THREE.AdditiveBlending} depthWrite={false} />
    </sprite>
  );
}

/** A name as short as "x1" is written on the thing itself: under it, it sat on the next one. */
const badge = (n: SceneNode) => n.label.length <= 3 && !n.detail && n.shape !== "card" && n.shape !== "screen";

function Shape({ node, color, theme, w, h, cropsBase, glow, light }: { node: SceneNode; color: string; theme: Theme; w: number; h: number; cropsBase: string; glow: boolean; light: number }) {
  switch (node.shape) {
    case "card":
      return (
        <RoundedBox args={[w, h, 0.12]} radius={0.08} smoothness={4}>
          <meshPhysicalMaterial color={theme.panel} emissive={color} emissiveIntensity={glow ? 0.22 : 0.04} roughness={0.3} clearcoat={1}
            transparent opacity={0.9} userData={{ baseOpacity: 0.9 }} />
          <Edges color={color} threshold={20} />
        </RoundedBox>
      );
    case "screen":
      return <ScreenPiece node={node} color={color} w={w} h={h} cropsBase={cropsBase} glow={glow} />;
    default:
      return <group scale={node.size ?? 1}><Thing shape={thingFor(node)} color={color} light={light} /></group>;
  }
}

function ScreenPiece({ node, color, w, h, cropsBase, glow }: { node: SceneNode; color: string; w: number; h: number; cropsBase: string; glow: boolean }) {
  if (node.image) {
    return (
      <Suspense fallback={<GlassPanel color={color} w={w} h={h} glow={glow} />}>
        <TexturedPanel url={brainUrl(`/crops/${node.image}`, cropsBase)} color={color} w={w} h={h} glow={glow} />
      </Suspense>
    );
  }
  return <GlassPanel color={color} w={w} h={h} glow={glow} />;
}

function TexturedPanel({ url, color, w, h, glow }: { url: string; color: string; w: number; h: number; glow: boolean }) {
  const texture = useLoader(THREE.TextureLoader, url);
  texture.colorSpace = THREE.SRGBColorSpace;
  return (
    <group>
      <mesh>
        <planeGeometry args={[w, h]} />
        <meshBasicMaterial map={texture} transparent opacity={1} side={THREE.DoubleSide} userData={{ baseOpacity: 1 }} toneMapped={false} />
      </mesh>
      <lineSegments>
        <edgesGeometry args={[new THREE.PlaneGeometry(w, h)]} />
        <lineBasicMaterial color={color} transparent opacity={glow ? 1 : 0.7} />
      </lineSegments>
    </group>
  );
}

function GlassPanel({ color, w, h, glow }: { color: string; w: number; h: number; glow: boolean }) {
  return (
    <group>
      <mesh>
        <planeGeometry args={[w, h]} />
        <meshBasicMaterial color={color} transparent opacity={glow ? 0.32 : 0.16} side={THREE.DoubleSide} userData={{ baseOpacity: glow ? 0.32 : 0.16 }} depthWrite={false} />
      </mesh>
      <lineSegments>
        <edgesGeometry args={[new THREE.PlaneGeometry(w, h)]} />
        <lineBasicMaterial color={color} transparent opacity={0.85} />
      </lineSegments>
    </group>
  );
}

// ---------------------------------------------------------------------------- edges
function Edge3D({ id, from, to, edge, theme, active, returning, crowded, exploded, trips, total, step, playing }: {
  id: string; from: Placed; to: Placed; edge: SceneSpec["edges"][number]; theme: Theme; active: boolean; returning: boolean; crowded: boolean; exploded: boolean;
  trips: (Trip & { turn: number })[]; total: number; step: number; playing: boolean;
}) {
  const color = edge.color ?? theme.edge;
  const { start, end, mid, curve } = useMemo(() => {
    const r = road(from.pos, to.pos, returning, exploded ? 0 : 0.3 + 0.65 * Math.min(1.5, Math.max(from.size[0], to.size[0]) / 1.2), crowded ? 0.2 : 1);
    const [a, m, b] = [r.start, r.mid, r.end].map((v) => new THREE.Vector3(...v));
    return { start: a, end: b, mid: m, curve: new THREE.QuadraticBezierCurve3(a, m, b) };
  }, [from, to, returning, exploded, crowded]);
  const born = useRef(performance.now());
  const line = useRef<THREE.Object3D>(null);
  const opacity = active ? 0.62 : 0.12;

  useFrame(() => {
    const t = ease((performance.now() - born.current - 500) / 700);
    const mat = (line.current as unknown as { material?: THREE.Material & { opacity: number } })?.material;
    if (mat) mat.opacity += (t * opacity - mat.opacity) * 0.15;
  });

  const { arrowAt, arrowQuat, label, beside } = useMemo(() => ({
    arrowAt: curve.getPoint(0.97),
    arrowQuat: new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 1, 0), curve.getTangent(0.97).normalize()),
    label: curve.getPoint(0.5).toArray() as Vec3,
    beside: [0.62, 0.38, 0.74, 0.26, 0.86, 0.14].map((t) => curve.getPoint(t).toArray() as Vec3),
  }), [curve]);
  return (
    <group>
      <QuadraticBezierLine ref={line as never} start={start} end={end} mid={mid} color={color} lineWidth={active ? 1.8 : 1.1}
        dashed={edge.kind === "dashed"} dashSize={0.16} gapSize={0.14} transparent opacity={0} />
      {edge.kind !== "link" && (
        <mesh position={arrowAt} quaternion={arrowQuat}>
          <coneGeometry args={[0.075, 0.22, 20]} />
          <meshBasicMaterial color={color} transparent opacity={active ? 0.9 : 0.14} />
        </mesh>
      )}
      {active && trips.map((t) => <Courier key={`${step}-${t.turn}`} curve={curve} edge={edge} trip={t} total={total} playing={playing} />)}
      {edge.label && active && <LabelAt id={id} position={label} others={beside} />}
    </group>
  );
}

const TAIL = 14;
/** The firefly on its way: the thing it holds, a tail of light, and the words it was given. */
function Courier({ curve, edge, trip, total, playing }: { curve: THREE.QuadraticBezierCurve3; edge: SceneSpec["edges"][number]; trip: Trip & { turn: number }; total: number; playing: boolean }) {
  const head = useRef<THREE.Group>(null);
  const tail = useRef<(THREE.Sprite | null)[]>([]);
  const tag = useRef<HTMLDivElement | null>(null);
  const shown = useRef(false);
  const since = useRef(performance.now() + 650); // the lights change first
  const courier = useContext(CourierContext);
  const wake = useWake();
  const { gl, camera, size } = useThree();
  // The words are plain DOM moved by the frame loop: they change many times a second.
  useEffect(() => {
    const host = gl.domElement.parentElement;
    if (!edge.says || !host) return;
    const el = document.createElement("div");
    el.className = "courier-says";
    el.style.opacity = "0";
    host.appendChild(el);
    tag.current = el;
    return () => {
      tag.current = null;
      el.remove();
    };
  }, [gl, edge.says]);
  const spot = useMemo(() => new THREE.Vector3(), []);
  const glass = useMemo(() => {
    const g = makeGlass(FIREFLY, "#2a2218");
    g.userData.light.value = 1.6;
    return g;
  }, []);
  useEffect(() => () => glass.dispose(), [glass]);
  useEffect(() => wake(playing ? undefined : 3200), [playing, wake]);
  useEffect(() => () => { courier.current = null; }, [courier]);

  useFrame(() => {
    const g = head.current;
    if (!g) return;
    const ms = performance.now() - since.current;
    const raw = ms < 0 ? null : progress(trip.turn, total, ms);
    g.visible = raw !== null;
    tail.current.forEach((s) => s && (s.visible = raw !== null));
    if (tag.current) tag.current.style.opacity = raw === null ? "0" : String(Math.min(1, raw / 0.08, (1 - raw) / 0.06));
    if (raw === null) {
      if (shown.current) courier.current = null;
      shown.current = false;
      return;
    }
    shown.current = true;
    const t = raw * raw * (3 - 2 * raw); // sets off and lands gently
    const at = (v: number) => curve.getPoint(trip.back ? 1 - v : v);
    g.position.copy(at(t));
    g.position.y += Math.sin(ms / 130) * 0.03;
    g.scale.setScalar(Math.min(1, raw / 0.08, (1 - raw) / 0.06));
    g.rotation.y = Math.sin(ms / 420) * 0.35;
    courier.current = g.getWorldPosition(courier.current ?? new THREE.Vector3());
    tail.current.forEach((s, i) => {
      if (!s) return;
      const v = t - (i + 1) * 0.016;
      s.visible = v > 0;
      if (v > 0) s.position.copy(at(v));
      const k = 1 - i / TAIL;
      s.scale.setScalar(0.09 + 0.2 * k);
      s.material.opacity = 0.5 * k * k;
    });
    if (tag.current && edge.says) {
      const words = overheard(edge.says, !!edge.sealed, raw, Math.floor(ms / 90));
      if (tag.current.textContent !== words) tag.current.textContent = words;
      tag.current.classList.toggle("noise", words !== edge.says);
      spot.copy(courier.current).project(camera);
      const half = tag.current.offsetWidth / 2 + 6; // never cut off by the edge of the plate
      const x = Math.min(size.width - half, Math.max(half, ((spot.x + 1) / 2) * size.width));
      tag.current.style.transform = `translate(${x}px, ${((1 - spot.y) / 2) * size.height - 24}px) translate(-50%, -100%)`;
    }
  });

  return (
    <>
      <group ref={head} visible={false}>
        <sprite scale={[1.5, 1.5, 1]}><spriteMaterial map={softLight()} color={FIREFLY} transparent opacity={0.55} blending={THREE.AdditiveBlending} depthWrite={false} /></sprite>
        {edge.carries ? (
          <group scale={0.42}>
            {edge.carries === "key" ? <KeyShape glass={glass} /> : edge.carries === "lock" ? <LockShape glass={glass} color={FIREFLY} /> : <DocumentShape glass={glass} color={FIREFLY} />}
          </group>
        ) : (
          <mesh><sphereGeometry args={[0.07, 20, 20]} /><meshBasicMaterial color="#fff3d6" toneMapped={false} /></mesh>
        )}
      </group>
      {Array.from({ length: TAIL }, (_, i) => (
        <sprite key={i} ref={(m) => { tail.current[i] = m; }} visible={false}>
          <spriteMaterial map={softLight()} color={FIREFLY} transparent opacity={0} blending={THREE.AdditiveBlending} depthWrite={false} />
        </sprite>
      ))}
    </>
  );
}
