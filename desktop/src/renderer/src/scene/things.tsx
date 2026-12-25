/**
 * The things a scene is made of: small models you can name at a glance (a laptop, a key, a
 * padlock, a watching eye), in dark glass lit only along their edges. Brightness is one number
 * per thing, so a step can turn the lights off on everything it isn't about without making
 * anything see-through.
 */
import { RoundedBox } from "@react-three/drei";
import { useFrame } from "@react-three/fiber";
import { createContext, type MutableRefObject, useContext, useEffect, useMemo, useRef } from "react";
import * as THREE from "three";
import type { SceneNode, Shape } from "../shared/protocol";

/** Where the messenger is right now (null when nothing travels): the eye follows it. */
export const CourierContext = createContext<MutableRefObject<THREE.Vector3 | null>>({ current: null });

// ---------------------------------------------------------------------------- which thing
/** Words that name a thing we can draw. Only plain shapes are swapped: a server stays a server. */
const NAMED: [RegExp, Shape][] = [
  [/\b(pad ?lock|lock(ed)?|encryption|encrypted)\b/i, "lock"],
  [/\b(keys?|passkey|password|passcode)\b/i, "key"],
  [/\b(hacker|snoop\w*|eavesdropper|attacker|spy|onlooker)\b/i, "eye"],
  [/\b(shield|firewall|antivirus|certificate authority|protection)\b/i, "shield"],
  [/\b(certificate|document|contract|invoice|letter|email|report|form|file)\b/i, "document"],
  [/\b(browser|laptop|computer|pc|desktop|your machine)\b/i, "laptop"],
  [/\b(phone|smartphone|mobile|iphone|android)\b/i, "phone"],
  [/\b(internet|web|world|dns|globe|earth|network)\b/i, "globe"],
  [/\b(engine|process|worker|scheduler|compiler|machinery)\b/i, "gear"],
  [/\b(idea|insight|light ?bulb)\b/i, "bulb"],
  [/\b(money|payment|coins?|cash|bank|price|cost|tax)\b/i, "coin"],
  [/\b(house|home|building|landlord|mortgage)\b/i, "house"],
];
const PLAIN = new Set<Shape>(["box", "chip", "capsule"]);

/** Pure: what to draw for a node. A plain block whose name says what it is becomes that thing. */
export function thingFor(node: Pick<SceneNode, "shape" | "label">): Shape {
  if (!PLAIN.has(node.shape) && !(node.shape === "user" && /\b(browser|laptop|computer|pc|phone)\b/i.test(node.label))) return node.shape;
  return NAMED.find(([re]) => re.test(node.label))?.[1] ?? node.shape;
}

// ---------------------------------------------------------------------------- material
export type Glass = THREE.MeshPhysicalMaterial & { userData: { light: { value: number } } };

/** Dark glass whose edges catch the thing's own colour. `userData.light` is its brightness. */
export function makeGlass(color: string, body = "#161b27"): Glass {
  const light = { value: 0.2 };
  const m = new THREE.MeshPhysicalMaterial({ color: body, roughness: 0.28, metalness: 0.35, clearcoat: 1, clearcoatRoughness: 0.12 });
  m.userData.light = light;
  m.onBeforeCompile = (shader) => {
    shader.uniforms.uRim = { value: new THREE.Color(color) };
    shader.uniforms.uLight = light;
    shader.fragmentShader = `uniform vec3 uRim;\nuniform float uLight;\n${shader.fragmentShader}`
      .replace(
        "#include <emissivemap_fragment>",
        `#include <emissivemap_fragment>
        float pyxiRim = pow(1.0 - saturate(dot(normalize(vViewPosition), normal)), 2.6);
        totalEmissiveRadiance += uRim * (0.045 + pyxiRim * 1.15) * uLight;`,
      )
      .replace("#include <opaque_fragment>", "outgoingLight *= mix(0.3, 1.0, saturate(uLight));\n#include <opaque_fragment>");
  };
  m.customProgramCacheKey = () => "pyxi-glass";
  return m as Glass;
}

function useGlass(color: string, body?: string): Glass {
  const m = useMemo(() => makeGlass(color, body), [color, body]);
  useEffect(() => () => m.dispose(), [m]);
  return m;
}

/** A flat lit part (a screen, a slot, a lamp) that dims with the thing it belongs to. */
function Lit({ color, k = 1 }: { color: string; k?: number }) {
  return <meshBasicMaterial color={color} transparent opacity={k} userData={{ lit: k }} toneMapped={false} />;
}

// ---------------------------------------------------------------------------- flat outlines
function shieldShape(): THREE.Shape {
  const s = new THREE.Shape();
  s.moveTo(0, 0.72);
  s.bezierCurveTo(0.2, 0.58, 0.42, 0.52, 0.6, 0.5);
  s.bezierCurveTo(0.62, -0.05, 0.42, -0.5, 0, -0.74);
  s.bezierCurveTo(-0.42, -0.5, -0.62, -0.05, -0.6, 0.5);
  s.bezierCurveTo(-0.42, 0.52, -0.2, 0.58, 0, 0.72);
  return s;
}
function gearShape(): THREE.Shape {
  const s = new THREE.Shape();
  const teeth = 9;
  for (let i = 0; i < teeth * 4; i++) {
    const a = (i / (teeth * 4)) * Math.PI * 2;
    const r = i % 4 < 2 ? 0.64 : 0.49;
    s[i ? "lineTo" : "moveTo"](Math.cos(a) * r, Math.sin(a) * r);
  }
  s.closePath();
  s.holes.push(new THREE.Path().absarc(0, 0, 0.2, 0, Math.PI * 2, true));
  return s;
}
function houseShape(): THREE.Shape {
  const s = new THREE.Shape();
  s.moveTo(-0.5, -0.55).lineTo(0.5, -0.55).lineTo(0.5, 0.08).lineTo(0.66, 0.08).lineTo(0, 0.68).lineTo(-0.66, 0.08).lineTo(-0.5, 0.08);
  s.closePath();
  return s;
}
const BEVEL = { bevelEnabled: true, bevelThickness: 0.05, bevelSize: 0.045, bevelSegments: 5, curveSegments: 24 };

function Extruded({ make, depth, glass }: { make: () => THREE.Shape; depth: number; glass: Glass }) {
  const geo = useMemo(() => new THREE.ExtrudeGeometry(make(), { depth, ...BEVEL }).translate(0, 0, -depth / 2), [make, depth]);
  useEffect(() => () => geo.dispose(), [geo]);
  return <mesh geometry={geo} material={glass} />;
}

// ---------------------------------------------------------------------------- the things
const Bar = ({ x = 0, y, w, z, color, h = 0.045, k = 0.8 }: { x?: number; y: number; w: number; z: number; color: string; h?: number; k?: number }) => (
  <mesh position={[x + w / 2, y, z]}><planeGeometry args={[w, h]} /><Lit color={color} k={k} /></mesh>
);

function Eye({ glass, color }: { glass: Glass; color: string }) {
  const ball = useRef<THREE.Group>(null);
  const courier = useContext(CourierContext);
  const at = useMemo(() => new THREE.Vector3(), []);
  useFrame((_, dt) => {
    const g = ball.current;
    if (!g?.parent) return;
    const k = 1 - Math.exp(-9 * Math.min(dt, 0.25));
    let yaw = Math.sin(performance.now() / 1300) * 0.25;
    let pitch = 0;
    if (courier.current) {
      g.parent.getWorldPosition(at);
      yaw = Math.max(-0.75, Math.min(0.75, Math.atan2(courier.current.x - at.x, 2.4)));
      pitch = Math.max(-0.6, Math.min(0.6, -Math.atan2(courier.current.y - at.y, 2.4)));
    }
    g.rotation.y += (yaw - g.rotation.y) * k;
    g.rotation.x += (pitch - g.rotation.x) * k;
  });
  return (
    <group ref={ball}>
      <mesh material={glass}><sphereGeometry args={[0.58, 48, 48]} /></mesh>
      <mesh position={[0, 0, 0.535]}><circleGeometry args={[0.3, 48]} /><Lit color={color} k={0.3} /></mesh>
      <mesh position={[0, 0, 0.55]}><ringGeometry args={[0.245, 0.3, 48]} /><Lit color={color} /></mesh>
      <mesh position={[0, 0, 0.56]}><circleGeometry args={[0.13, 32]} /><Lit color="#05070c" /></mesh>
      <mesh position={[0.08, 0.09, 0.57]}><circleGeometry args={[0.035, 16]} /><Lit color="#ffffff" k={0.9} /></mesh>
    </group>
  );
}

export function KeyShape({ glass }: { glass: Glass }) {
  return (
    <group rotation={[0, 0, -0.5]}>
      <mesh position={[-0.42, 0, 0]} material={glass}><torusGeometry args={[0.25, 0.085, 20, 48]} /></mesh>
      <mesh position={[0.24, 0, 0]} rotation={[0, 0, Math.PI / 2]} material={glass}><cylinderGeometry args={[0.075, 0.075, 0.86, 24]} /></mesh>
      <RoundedBox args={[0.11, 0.24, 0.1]} radius={0.025} position={[0.6, -0.13, 0]} material={glass} />
      <RoundedBox args={[0.11, 0.18, 0.1]} radius={0.025} position={[0.4, -0.1, 0]} material={glass} />
    </group>
  );
}

export function LockShape({ glass, color }: { glass: Glass; color: string }) {
  return (
    <group>
      <mesh position={[0, 0.24, 0]} material={glass}><torusGeometry args={[0.27, 0.075, 18, 40, Math.PI]} /></mesh>
      {[-0.27, 0.27].map((x) => <mesh key={x} position={[x, 0.14, 0]} material={glass}><cylinderGeometry args={[0.075, 0.075, 0.22, 18]} /></mesh>)}
      <RoundedBox args={[0.92, 0.72, 0.36]} radius={0.13} smoothness={5} position={[0, -0.26, 0]} material={glass} />
      <mesh position={[0, -0.21, 0.185]}><circleGeometry args={[0.085, 28]} /><Lit color={color} /></mesh>
      <mesh position={[0, -0.35, 0.185]}><planeGeometry args={[0.06, 0.2]} /><Lit color={color} /></mesh>
    </group>
  );
}

export function DocumentShape({ glass, color }: { glass: Glass; color: string }) {
  return (
    <group>
      <RoundedBox args={[0.94, 1.2, 0.08]} radius={0.06} smoothness={4} material={glass} />
      {[0.38, 0.22, 0.06].map((y, i) => <Bar key={y} x={-0.32} y={y} w={[0.42, 0.64, 0.54][i]} z={0.045} color={color} k={i ? 0.45 : 0.95} />)}
      <mesh position={[0.2, -0.32, 0.045]}><ringGeometry args={[0.09, 0.14, 32]} /><Lit color={color} /></mesh>
      <mesh position={[0.2, -0.32, 0.045]}><circleGeometry args={[0.055, 24]} /><Lit color={color} /></mesh>
    </group>
  );
}

/** The model for a shape, or null for the ones SceneView draws itself (cards and screens). */
export function Thing({ shape, color, light }: { shape: Shape; color: string; light: number }) {
  const glass = useGlass(color);
  const root = useRef<THREE.Group>(null);
  const goal = useRef(light);
  goal.current = light;
  useFrame((_, dt) => {
    const l = glass.userData.light;
    l.value += (goal.current - l.value) * (1 - Math.exp(-6 * Math.min(dt, 0.25)));
    const k = Math.min(1, 0.22 + l.value * 0.78);
    root.current?.traverse((o) => {
      const m = (o as THREE.Mesh).material as THREE.MeshBasicMaterial | undefined;
      if (m && !Array.isArray(m) && m.userData.lit !== undefined) m.opacity = m.userData.lit * k;
    });
  });
  return <group ref={root}>{model(shape, glass, color)}</group>;
}

function model(shape: Shape, glass: Glass, color: string) {
  switch (shape) {
    case "sphere":
      return <mesh material={glass}><sphereGeometry args={[0.6, 48, 48]} /></mesh>;
    case "cylinder":
      return <mesh material={glass}><cylinderGeometry args={[0.55, 0.55, 1.1, 48]} /></mesh>;
    case "cone":
      return <mesh material={glass}><coneGeometry args={[0.6, 1.2, 48]} /></mesh>;
    case "torus":
      return <mesh rotation={[-0.5, 0.3, 0]} material={glass}><torusGeometry args={[0.52, 0.18, 28, 72]} /></mesh>;
    case "capsule":
      return <mesh material={glass}><capsuleGeometry args={[0.38, 0.6, 12, 32]} /></mesh>;
    case "chip":
      return <mesh rotation={[0, 0, Math.PI / 2]} material={glass}><capsuleGeometry args={[0.26, 1.1, 12, 32]} /></mesh>;
    case "laptop":
      return (
        <group rotation={[0.12, 0, 0]}>
          <group position={[0, -0.38, 0]} rotation={[-0.16, 0, 0]}>
            <RoundedBox args={[1.56, 1.02, 0.07]} radius={0.05} smoothness={4} position={[0, 0.54, 0]} material={glass} />
            <mesh position={[0, 0.54, 0.038]}><planeGeometry args={[1.42, 0.88]} /><Lit color={color} k={0.13} /></mesh>
            <mesh position={[0, 0.88, 0.042]}><planeGeometry args={[0.86, 0.085]} /><Lit color={color} k={0.5} /></mesh>
            <Bar x={-0.58} y={0.68} w={0.62} z={0.042} color={color} h={0.07} k={0.9} />
            {[0.52, 0.4, 0.28].map((y, i) => <Bar key={y} x={-0.58} y={y} w={[1.1, 0.96, 0.7][i]} z={0.042} color={color} k={0.35} />)}
          </group>
          <RoundedBox args={[1.6, 0.075, 0.86]} radius={0.035} smoothness={4} position={[0, -0.41, 0.42]} material={glass} />
        </group>
      );
    case "phone":
      return (
        <group>
          <RoundedBox args={[0.68, 1.3, 0.09]} radius={0.085} smoothness={5} material={glass} />
          <mesh position={[0, 0, 0.048]}><planeGeometry args={[0.56, 1.12]} /><Lit color={color} k={0.13} /></mesh>
          <Bar x={-0.2} y={0.32} w={0.3} z={0.052} color={color} h={0.07} k={0.9} />
          {[0.14, 0.02, -0.1].map((y, i) => <Bar key={y} x={-0.2} y={y} w={[0.4, 0.34, 0.24][i]} z={0.052} color={color} k={0.35} />)}
        </group>
      );
    case "server":
      return (
        <group>
          {[0.42, 0, -0.42].map((y, i) => (
            <group key={y} position={[0, y, 0]}>
              <RoundedBox args={[1.24, 0.35, 0.8]} radius={0.06} smoothness={4} material={glass} />
              {[-0.48, -0.36].map((x, j) => <mesh key={x} position={[x, 0, 0.405]}><circleGeometry args={[0.035, 16]} /><Lit color={(i + j) % 3 ? "#ffd38a" : "#86efac"} /></mesh>)}
              {[0.07, 0, -0.07].map((v) => <Bar key={v} x={0} y={v} w={0.48} z={0.405} color={color} h={0.022} k={0.4} />)}
            </group>
          ))}
        </group>
      );
    case "user":
      return (
        <group>
          <mesh position={[0, 0.36, 0]} material={glass}><sphereGeometry args={[0.32, 40, 40]} /></mesh>
          <mesh position={[0, -0.6, 0]} scale={[1, 1.05, 0.62]} material={glass}><sphereGeometry args={[0.62, 48, 32, 0, Math.PI * 2, 0, Math.PI / 2]} /></mesh>
        </group>
      );
    case "database":
      return (
        <group rotation={[0.22, 0, 0]}>
          {[0.4, 0, -0.4].map((y) => <mesh key={y} position={[0, y, 0]} material={glass}><cylinderGeometry args={[0.58, 0.58, 0.33, 56]} /></mesh>)}
          {[0.4, 0, -0.4].map((y) => <mesh key={y} position={[0.3, y, 0.505]}><circleGeometry args={[0.035, 16]} /><Lit color={color} /></mesh>)}
        </group>
      );
    case "cloud":
      return (
        <group>
          {([[0, 0.02, 0, 0.46], [0.46, -0.12, 0, 0.32], [-0.46, -0.12, 0, 0.32], [0.24, 0.2, 0.02, 0.34], [-0.24, 0.16, 0.04, 0.32]] as const).map(([x, y, z, r], i) => (
            <mesh key={i} position={[x, y, z]} material={glass}><sphereGeometry args={[r, 36, 36]} /></mesh>
          ))}
        </group>
      );
    case "key":
      return <KeyShape glass={glass} />;
    case "lock":
      return <LockShape glass={glass} color={color} />;
    case "shield":
      return (
        <group>
          <Extruded make={shieldShape} depth={0.16} glass={glass} />
          <mesh position={[-0.12, -0.08, 0.145]} rotation={[0, 0, Math.PI / 4]}><planeGeometry args={[0.075, 0.26]} /><Lit color={color} /></mesh>
          <mesh position={[0.1, 0.02, 0.145]} rotation={[0, 0, -Math.PI / 4.6]}><planeGeometry args={[0.075, 0.5]} /><Lit color={color} /></mesh>
        </group>
      );
    case "document":
      return <DocumentShape glass={glass} color={color} />;
    case "eye":
      return <Eye glass={glass} color={color} />;
    case "globe":
      return (
        <group rotation={[0.3, 0, -0.2]}>
          <mesh material={glass}><sphereGeometry args={[0.6, 48, 48]} /></mesh>
          {[0, Math.PI / 3, (2 * Math.PI) / 3].map((a) => <mesh key={a} rotation={[0, a, 0]}><torusGeometry args={[0.606, 0.008, 8, 72]} /><Lit color={color} k={0.6} /></mesh>)}
          {[-0.3, 0, 0.3].map((y) => <mesh key={y} position={[0, y, 0]} rotation={[Math.PI / 2, 0, 0]}><torusGeometry args={[Math.sqrt(0.36 - y * y) + 0.006, 0.008, 8, 72]} /><Lit color={color} k={0.6} /></mesh>)}
        </group>
      );
    case "gear":
      return <Extruded make={gearShape} depth={0.2} glass={glass} />;
    case "house":
      return (
        <group>
          <Extruded make={houseShape} depth={0.6} glass={glass} />
          <mesh position={[0, -0.33, 0.36]}><planeGeometry args={[0.24, 0.42]} /><Lit color={color} k={0.8} /></mesh>
        </group>
      );
    case "coin":
      return (
        <group rotation={[0, 0.5, 0]}>
          <mesh rotation={[Math.PI / 2, 0, 0]} material={glass}><cylinderGeometry args={[0.6, 0.6, 0.13, 64]} /></mesh>
          <mesh position={[0, 0, 0.07]}><ringGeometry args={[0.44, 0.475, 56]} /><Lit color={color} /></mesh>
          <mesh position={[0, 0, 0.07]} rotation={[0, 0, Math.PI / 4]}><planeGeometry args={[0.26, 0.26]} /><Lit color={color} /></mesh>
        </group>
      );
    case "bulb":
      return (
        <group>
          <mesh position={[0, 0.16, 0]} material={glass}><sphereGeometry args={[0.46, 48, 48]} /></mesh>
          <mesh position={[0, 0.16, 0]} scale={1.02}><sphereGeometry args={[0.46, 32, 32]} /><Lit color="#ffd38a" k={0.22} /></mesh>
          {[-0.36, -0.48, -0.6].map((y, i) => <mesh key={y} position={[0, y, 0]} material={glass}><cylinderGeometry args={[0.22 - i * 0.03, 0.2 - i * 0.03, 0.1, 32]} /></mesh>)}
        </group>
      );
    default:
      return <RoundedBox args={[1.1, 0.9, 0.9]} radius={0.16} smoothness={5} material={glass} />;
  }
}
