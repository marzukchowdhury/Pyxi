/**
 * An engine drawn flat on a page stands up, runs, and the firefly flies inside and is the spark.
 * The same scene as in Pyxi's film, drawn live. Everything is worked out from the time alone, so
 * the page can hand it a time from the scroll bar (see ../spark.js) and it can run backwards.
 *
 * createSpark(canvas) resolves to { T, draw, fit }:
 *   T            when things happen, in the scene's own seconds (T.bang is the spark)
 *   draw(t, o)   draw the moment t; o is what the visitor is doing (see draw)
 *   fit(..)      the size, the sharpness, and where in the picture the engine stands
 */
import * as THREE from "three";
import { EffectComposer } from "three/examples/jsm/postprocessing/EffectComposer.js";
import { RenderPass } from "three/examples/jsm/postprocessing/RenderPass.js";
import { UnrealBloomPass } from "three/examples/jsm/postprocessing/UnrealBloomPass.js";
import { OutputPass } from "three/examples/jsm/postprocessing/OutputPass.js";
import { evaluate, normalise } from "../build3d/motion.js";
import { buildGeometry, makeMaterial } from "../build3d/parts.js";
import model from "../build3d/models/engine.json";

const V3 = THREE.Vector3;
const clamp = (x, a = 0, b = 1) => Math.max(a, Math.min(b, x));
const seg = (t, a, b) => clamp((t - a) / (b - a));
const smooth = (u) => u * u * u * (u * (6 * u - 15) + 10);
const io = (t, a, b) => smooth(seg(t, a, b));
const mix = (a, b, u) => a + (b - a) * u;
const back = (u) => 1 + 2.4 * Math.pow(u - 1, 3) + 1.4 * Math.pow(u - 1, 2);
const hash = (n) => { const x = Math.sin(n * 127.1 + 311.7) * 43758.5453; return x - Math.floor(x); };

/** A smooth curve through keys [[t, v or [..]], ...] that never overshoots a key. */
function curve(keys) {
  const T = keys.map((k) => k[0]), dims = [].concat(keys[0][1]).length;
  const cols = [...Array(dims)].map((_, d) => {
    const y = keys.map((k) => [].concat(k[1])[d]), n = y.length;
    const s = y.slice(1).map((v, i) => (v - y[i]) / (T[i + 1] - T[i]));
    const m = y.map((_, i) => (i === 0 || i === n - 1 ? 0 : s[i - 1] * s[i] <= 0 ? 0 : (2 * s[i - 1] * s[i]) / (s[i - 1] + s[i])));
    return { y, m };
  });
  const f = (t) => cols.map(({ y, m }) => {
    if (t <= T[0]) return y[0];
    const n = T.length - 1;
    if (t >= T[n]) return y[n];
    let i = 0; while (t > T[i + 1]) i++;
    const h = T[i + 1] - T[i], u = (t - T[i]) / h, a = u * u * u, b = u * u;
    return (2 * a - 3 * b + 1) * y[i] + (a - 2 * b + u) * h * m[i] + (3 * b - 2 * a) * y[i + 1] + (a - b) * h * m[i + 1];
  });
  return dims === 1 ? (t) => f(t)[0] : f;
}

export async function createSpark(canvas, { small = false } = {}) {
const image = (name) => new Promise((ok, no) => { const i = new Image(); i.onload = () => ok(i); i.onerror = () => no(new Error(`${name} did not load`)); i.src = `/img/spark/${name}.webp`; });
const [right, left, lines] = await Promise.all(["page-right", "page-left", "lines"].map(image));
// the page gets a turn between the heavy steps, so loading never holds up a scroll
const breath = () => new Promise((ok) => setTimeout(ok, 12));
const renderer = new THREE.WebGLRenderer({ canvas, powerPreference: "high-performance" });
let W = 16, H = 9;
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFShadowMap;
renderer.toneMapping = THREE.ACESFilmicToneMapping;
const scene = new THREE.Scene();
scene.background = new THREE.Color("#020203");
scene.fog = new THREE.Fog("#020203", 22, 46);
const camera = new THREE.PerspectiveCamera(30, 16 / 9, 0.1, 120);

// ---- a dark studio for the metal to reflect: thin strips, so the edges shine and the rest stays black
{
  const env = new THREE.Scene();
  const strip = (c, k, p, s) => { const m = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), new THREE.MeshBasicMaterial({ color: new THREE.Color(c).multiplyScalar(k), side: THREE.DoubleSide })); m.position.set(...p); m.scale.set(...s, 1); m.lookAt(0, 0, 0); env.add(m); };
  strip("#ffffff", 5, [-6, 3, 3], [0.8, 9]);
  strip("#ffd9a0", 6, [6, 2, 2], [0.7, 8]);
  strip("#8fb4ff", 4, [3, 3, -7], [5, 1]);
  strip("#ffffff", 2.4, [0, 8, 0], [7, 1.4]);
  strip("#ffb85c", 0.7, [0, -6, 2], [10, 6]);
  const pm = new THREE.PMREMGenerator(renderer);
  scene.environment = pm.fromScene(env, 0.03).texture;
}

// ---- the engine, from the model Pyxi itself built for the website
const spec = normalise(model);
const ORDER = []; { const done = new Set(); while (ORDER.length < spec.parts.length) for (const p of spec.parts) if (!done.has(p.id) && (!p.parent || done.has(p.parent))) { done.add(p.id); ORDER.push(p); } }
const isCase = (p) => !!p.casing;
const shapes = new Map(); // the four cylinders share their shapes
function makeEngine(skip = []) {
  const root = new THREE.Group(), parts = new Map();
  for (const p of ORDER) {
    if (skip.includes(p.id) || p.id === "spark") continue;
    const g = new THREE.Group(), geo = shapes.get(p.id) ?? shapes.set(p.id, buildGeometry(p)).get(p.id);
    const mat = makeMaterial(p, "studio");
    mat.transparent = true;
    if (isCase(p)) { mat.color.set("#a9c4ea"); mat.metalness = 0.1; mat.roughness = 0.12; mat.depthWrite = false; mat.userData.rim.value = 0.85; }
    const mesh = new THREE.Mesh(geo.geometry, mat);
    mesh.scale.set(...geo.scale); mesh.castShadow = !isCase(p); mesh.receiveShadow = !isCase(p); mesh.renderOrder = isCase(p) ? 5 : 1;
    g.add(mesh); (p.parent && parts.get(p.parent) ? parts.get(p.parent).g : root).add(g);
    parts.set(p.id, { p, g, mesh, mat });
  }
  return { root, parts };
}
function poseEngine(e, clock, show, ghost) {
  const st = evaluate(spec, 0, clock);
  for (const [id, r] of e.parts) {
    const s = st.get(id);
    r.g.position.set(...s.position); r.g.rotation.set(...s.rotation); r.g.scale.set(...s.scale);
    r.mat.opacity = show * (isCase(r.p) ? ghost : 1);
    r.mesh.visible = r.mat.opacity > 0.004;
    r.mat.depthWrite = !isCase(r.p) && show > 0.6;
  }
}

// The page's drawing is taken from the same model, seen square on, so it matches when it stands.
const VIEW = { cx: 0, cy: 1.6, half: 3.35 };
// ---- the manual, open on a dark desk (its pages are pictures, drawn by the film's scene)
const PW = 9.2, PH = 11.6;
const paper = (n) => { const tx = new THREE.Texture(n === 1 ? right : left); tx.colorSpace = THREE.SRGBColorSpace; tx.anisotropy = 8; tx.needsUpdate = true; return new THREE.MeshStandardMaterial({ map: tx, roughness: 0.92, metalness: 0, envMapIntensity: 0.035 }); };
const mkPage = (n, dx) => { const g = new THREE.PlaneGeometry(PW, PH, 48, 1), p = g.attributes.position; for (let i = 0; i < p.count; i++) { const d = (n === 1 ? p.getX(i) + PW / 2 : PW / 2 - p.getX(i)); p.setZ(i, 0.42 * Math.exp(-d * 1.7) * -1 + 0.1 * Math.sin(clamp(d / PW) * 3.1)); } g.computeVertexNormals(); const m = new THREE.Mesh(g, paper(n)); m.rotation.x = -Math.PI / 2; m.position.set(dx, 0, 0); m.receiveShadow = true; scene.add(m); return m; };
mkPage(1, 0); mkPage(0, -PW);
const desk = new THREE.Mesh(new THREE.PlaneGeometry(90, 90), new THREE.MeshStandardMaterial({ color: "#1c130c", roughness: 0.95, metalness: 0, envMapIntensity: 0.05 }));
desk.rotation.x = -Math.PI / 2; desk.position.y = -0.5; desk.receiveShadow = true; scene.add(desk);
// where the drawing's middle sits on the page
const DRAW_Z = -PH / 2 + (1.5 + VIEW.half);

// the drawing catches light: the same lines, glowing, shown where the firefly has been
const hot = new THREE.ShaderMaterial({
  transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
  uniforms: { map: { value: Object.assign(new THREE.Texture(lines), { needsUpdate: true }) }, r: { value: 0 }, k: { value: 0 }, c: { value: new THREE.Vector2(0.5, 0.95) } },
  vertexShader: "varying vec2 u;void main(){u=uv;gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}",
  fragmentShader: "uniform sampler2D map;uniform float r,k;uniform vec2 c;varying vec2 u;void main(){float d=distance(u,c);float on=smoothstep(r,r-.16,d);float edge=exp(-pow((d-r+.08)/.06,2.));gl_FragColor=vec4(vec3(1.,.62,.2)*(1.2+3.*edge),texture2D(map,u).a*on*k);}",
});
const hotPlane = new THREE.Mesh(new THREE.PlaneGeometry(VIEW.half * 2, VIEW.half * 2), hot);
hotPlane.rotation.x = -Math.PI / 2; hotPlane.position.set(0, 0.13, DRAW_Z); hotPlane.renderOrder = 3; scene.add(hotPlane);

const glowTex = (() => { const c = document.createElement("canvas"); c.width = c.height = 256; const x = c.getContext("2d"), g = x.createRadialGradient(128, 128, 0, 128, 128, 128); g.addColorStop(0, "rgba(255,244,214,1)"); g.addColorStop(0.08, "rgba(255,214,130,.85)"); g.addColorStop(0.25, "rgba(255,170,60,.28)"); g.addColorStop(0.6, "rgba(255,140,30,.06)"); g.addColorStop(1, "rgba(255,140,30,0)"); x.fillStyle = g; x.fillRect(0, 0, 256, 256); return new THREE.CanvasTexture(c); })();
const softTex = (() => { const c = document.createElement("canvas"); c.width = c.height = 256; const x = c.getContext("2d"), g = x.createRadialGradient(128, 128, 0, 128, 128, 128); g.addColorStop(0, "rgba(255,255,255,1)"); g.addColorStop(0.08, "rgba(255,255,255,.85)"); g.addColorStop(0.25, "rgba(255,255,255,.28)"); g.addColorStop(0.6, "rgba(255,255,255,.06)"); g.addColorStop(1, "rgba(255,255,255,0)"); x.fillStyle = g; x.fillRect(0, 0, 256, 256); return new THREE.CanvasTexture(c); })();

// ---- the engines: one that stands up, then its three neighbours, an inline four
const rig = new THREE.Group(); scene.add(rig);
const GAP = 1.86, SLOTS = [0, 1, 2, 3], FIRE = [0, 1.5, 0.5, 1.0]; // firing order 1-3-4-2
// Their lights hang from the rig, not from the engines: hiding an engine would hide its light, and a
// change in the number of lights makes the graphics driver rebuild every material, mid-scroll.
const engines = [];
for (const i of SLOTS) { await breath(); const e = makeEngine(i === 3 ? [] : ["flywheel"]); rig.add(e.root); e.root.position.z = -i * GAP; e.heat = new THREE.PointLight("#ff8a2a", 0, 7, 1.8); e.heat.position.set(0, 2.95, 0); rig.add(e.heat); engines.push(e); }
for (const e of engines) { e.fire = new THREE.Sprite(new THREE.SpriteMaterial({ map: glowTex, transparent: true, blending: THREE.AdditiveBlending, depthWrite: false, toneMapped: false })); e.fire.position.set(0, 2.95, 0); e.fire.renderOrder = 4; e.root.add(e.fire); }

// ---- the firefly: a small dark body with a lamp for a tail
const fly = new THREE.Group(); scene.add(fly);
const bug = new THREE.Group(); fly.add(bug);
{
  const dark = new THREE.MeshStandardMaterial({ color: "#2a1d10", roughness: 0.35, metalness: 0.3 });
  const ball = (r, s, p, m) => { const b = new THREE.Mesh(new THREE.SphereGeometry(r, 24, 16), m); b.scale.set(...s); b.position.set(...p); bug.add(b); return b; };
  ball(0.1, [1, 1.05, 1], [0, 0.15, 0], dark); ball(0.066, [1, 1, 1], [0, 0.275, 0], dark);
  ball(0.125, [1, 1.35, 1], [0, -0.03, 0], new THREE.MeshBasicMaterial({ color: new THREE.Color("#ffd27a").multiplyScalar(2.6), toneMapped: false }));
  const wing = new THREE.MeshBasicMaterial({ color: "#ffe9bd", transparent: true, opacity: 0.42, side: THREE.DoubleSide, depthWrite: false });
  bug.wings = [-1, 1].map((s) => { const g = new THREE.Group(), m = new THREE.Mesh(new THREE.CircleGeometry(0.16, 24), wing); m.scale.set(1, 0.42, 1); m.position.x = s * 0.17; g.add(m); g.position.set(0, 0.18, 0.05); g.s = s; bug.add(g); return g; });
}
const halo = new THREE.Sprite(new THREE.SpriteMaterial({ map: glowTex, blending: THREE.AdditiveBlending, depthWrite: false, transparent: true })); halo.renderOrder = 9; fly.add(halo);
const lamp = new THREE.PointLight("#ffbe6b", 0, 26, 1.7); lamp.castShadow = true; lamp.shadow.mapSize.setScalar(small ? 512 : 1024); lamp.shadow.bias = -0.002; lamp.shadow.normalBias = 0.03; lamp.shadow.radius = 5; scene.add(lamp);
const rim = new THREE.DirectionalLight("#7fa6ff", 0); rim.position.set(-7, 6, -9); scene.add(rim);

// ---- small bright things: dust in the light, the air going in, the sparks coming out
function dots(n, size, color, map = glowTex) {
  const g = new THREE.BufferGeometry(); g.setAttribute("position", new THREE.BufferAttribute(new Float32Array(n * 3), 3)); g.setAttribute("color", new THREE.BufferAttribute(new Float32Array(n * 3), 3));
  const p = new THREE.Points(g, new THREE.PointsMaterial({ map, size, color, vertexColors: true, transparent: true, blending: THREE.AdditiveBlending, depthWrite: false })); p.frustumCulled = false; p.renderOrder = 6;
  p.put = (i, x, y, z, k) => { g.attributes.position.setXYZ(i, x, y, z); g.attributes.color.setXYZ(i, k, k, k); }; p.done = () => { g.attributes.position.needsUpdate = g.attributes.color.needsUpdate = true; }; return p;
}
const dust = dots(340, 0.07, "#ffd9a0"), air = dots(150, 0.21, "#5fb2ff", softTex), sparks = dots(420, 0.26, "#ffc36a");
scene.add(dust, sparks); engines[0].root.add(air);

const composer = new EffectComposer(renderer, new THREE.WebGLRenderTarget(W, H, { type: THREE.HalfFloatType, samples: small ? 2 : 4 }));
composer.addPass(new RenderPass(scene, camera));
const bloom = new UnrealBloomPass(new THREE.Vector2(W, H), 0.5, 0.65, 0.82); composer.addPass(bloom); composer.addPass(new OutputPass());

// ================================================================= the timeline
// laid out round the lengths of the lines as they are spoken in the film
const ask = 2.35, says = [1, 1.1, 0.95, 1.33, 2];
  const T = { ask: 1.5 };
  T.heard = T.ask + ask + 0.35;
  T.rise = T.heard + 0.35; T.say0 = T.heard + 0.25;           // "Let me show you."
  T.stand = T.rise + 1.5; T.up = T.stand + 1.5;
  T.say1 = Math.max(T.up - 0.35, T.say0 + says[0] + 0.5);       // "Air and fuel go in."
  T.say2 = T.say1 + says[1] + 0.3;                              // "Squeezed tight."
  T.say3 = T.say2 + says[2] + 0.35;                             // "Then all it needs is a spark."
  T.dive = T.say3 + says[3] - 0.5;
  T.bang = Math.ceil((T.dive + 1.35) * 2) / 2;
  T.four = T.bang + 1.0;
  T.say4 = T.bang + 1.5;                                        // "And that turns your wheels."
  T.end = T.say4 + says[4] + 0.55;
  
  const B = T.bang;
const C = {
    T,
    // the engine's own clock: 0.25 piston up, 0.75 down with the air in, 1.25 up again and it fires
    clock: curve([[T.rise, 0.25], [T.say1 + 0.05, 0.25], [T.say2 + 0.05, 0.75], [T.say3, 1.17], [B - 0.02, 1.25], [B + 0.55, 1.42], [B + 1.35, 3.1], [B + 3, 7.9], [T.end + 9, 7.9 + (T.end + 9 - B - 3) * 2.9]]),
    // camera: turn round the subject, height angle, distance, and what it looks at
    cam: curve([
      [0, [0.42, 0.66, 8.6, -0.5, 0.2, DRAW_Z - 0.6]],
      [T.heard, [0.12, 1.12, 11.8, 0.1, 0.1, DRAW_Z + 0.2]],
      [T.stand, [0.55, 0.66, 13.2, 0, 1.2, DRAW_Z + 0.1]],
      [T.up, [0.66, 0.2, 14.2, 0, 3.35, 0.2]],
      [T.say2, [0.4, 0.12, 12.6, 0, 3.55, 0]],
      [T.say3, [0.2, 0.08, 10.2, 0, 4.0, 0]],
      [B - 0.95, [0.09, 0.05, 9.2, 0, 4.7, 0]],
      [B - 0.1, [0.03, 0.03, 5.4, 0, 4.85, 0]],
      [B + 0.45, [-0.1, 0.06, 8.6, 0, 4.2, -0.2]],
      [B + 2.4, [0.72, 0.2, 16.4, 0, 3.0, -2.3]],
      [T.end, [0.98, 0.17, 16.8, 0, 2.95, -2.7]],
      [T.end + 3, [1.2, 0.14, 17.2, 0, 2.8, -2.75]], [T.end + 9, [1.3, 0.14, 17.2, 0, 2.8, -2.75]],
    ]),
  };

const BASE = 1.9; // how high the crankshaft's middle floats once it stands
function flyAt(t, now) {
  const { T } = C, B = T.bang, plug = [0, BASE + 4.62, 0], z = DRAW_Z;
  const path = C.path ??= new THREE.CatmullRomCurve3([[-6.5, 4.6, -4.5], [-3.4, 1.7, z - 1.6], [-0.4, 1.15, z - 0.4], [1.5, 1.25, z + 0.7], [1.7, 1.3, z - 2.4], [-0.4, 1.5, z - 3.5], [-2.9, 1.9, z - 1.2], [-3.4, 3.0, z + 0.4], [-3.1, 4.0, 0.9], [-2.2, 5.0, 1.8], [0.2, 5.3, 2.4], [1.75, 5.7, 1.6], [1.0, 6.95, 0.7], plug].map((p) => new V3(...p)), false, "centripetal");
  C.go ??= curve([[0, 0.0], [1.3, 0.16], [T.heard, 0.27], [T.rise + 1.1, 0.52], [T.up, 0.72], [T.say3 - 0.2, 0.8], [T.dive, 0.845], [B - 0.42, 1]]);
  const p = path.getPoint(clamp(C.go(t)));
  const calm = 1 - io(t, T.dive, B - 0.5);
  p.x += 0.11 * Math.sin(now * 2.9) * calm; p.y += 0.12 * Math.sin(now * 3.7 + 1) * calm; p.z += 0.09 * Math.cos(now * 2.3) * calm;
  if (t > B - 0.42) p.y = mix(plug[1], BASE + 2.98, Math.pow(seg(t, B - 0.36, B), 2.2)); // down through the plug
  return p;
}
const out = (t) => { // after the bang it comes back out, over the running engine
  const { T } = C, u = io(t, T.bang + 0.7, T.end + 0.2);
  return new V3(mix(0, 0.9, u) + 1.1 * Math.sin(u * 3.1), BASE + 2.98 + 1.5 * Math.sin(u * 3.1) - 0.75 * u + 0.14 * Math.sin(t * 3.4) * u, mix(0, 3.3, u) + 0.1 * Math.cos(t * 2.6) * u);
};

/** Past the end of the drawn timeline the engine keeps turning at the speed it had. */
const LAST = T.end + 9, clockAt = (t) => C.clock(Math.min(t, LAST)) + Math.max(0, t - LAST) * 2.9;
/**
 * now: real seconds, for what never holds still (wings, dust). yaw, pitch: how far the visitor has
 * turned the engine. mx, my: where the mouse is, -1..1; the firefly leans that way with its light.
 */
const RIGHT = new V3(), UP = new V3();
function draw(t, { now = t, yaw = 0, pitch = 0, mx = 0, my = 0 } = {}) {
  const B = T.bang;
  const shake = Math.exp(-Math.max(0, t - B) * 3.2) * (t >= B ? 1 : 0);
  // -- the camera never stops
  const [az0, el0, dist0, x, y, z] = C.cam(t), az = az0 + yaw + 0.035 * mx, el = clamp(el0 + pitch - 0.02 * my, 0.02, 1.35), dist = dist0 * far, kick = 0.16 * shake;
  const look = new V3(x + 0.03 * Math.sin(now * 0.9), y, z);
  camera.position.set(look.x + dist * Math.sin(az) * Math.cos(el), look.y + dist * Math.sin(el), look.z + dist * Math.cos(az) * Math.cos(el));
  camera.position.x += kick * Math.sin(t * 83); camera.position.y += kick * Math.sin(t * 97 + 1);
  camera.lookAt(look); camera.fov = 30 + 7 * shake; camera.updateProjectionMatrix(); camera.updateMatrixWorld();
  // -- the engine: raised out of the paper, then stood up
  const depth = io(t, T.rise, T.stand + 0.25), up = t < T.stand ? 0 : back(io(t, T.stand - 0.05, T.up + 0.1)), show = io(t, T.rise, T.rise + 0.7);
  rig.scale.set(1, 1, Math.max(0.002, depth));
  rig.rotation.x = (-Math.PI / 2) * (1 - up);
  const lie = new V3(0, 0.15 + 1.28 * depth, DRAW_Z + VIEW.cy), stand = new V3(0, BASE, 0), mid = io(t, T.stand - 0.05, T.up + 0.1);
  rig.position.lerpVectors(lie, stand, mid); rig.position.y += 1.4 * Math.sin(mid * Math.PI);
  const run = io(t, B, B + 1.3), clock = clockAt(t);
  rig.position.x += 0.05 * shake * Math.sin(t * 95) + 0.007 * run * Math.sin(t * 71); rig.position.y += 0.012 * run * Math.sin(t * 83);
  engines.forEach((e, i) => {
    const near = i === 0 ? 1 : io(t, T.four + (i - 1) * 0.28, T.four + 0.75 + (i - 1) * 0.28);
    e.root.visible = near > 0 && show > 0;
    if (!e.root.visible) { e.heat.intensity = 0; return; }
    e.root.position.set(0, i === 0 ? 0 : (1 - back(near)) * 2.6, -i * GAP - (1 - near) * 1.4);
    const c = clock + (i ? 2 - FIRE[i] : 0);
    e.heat.position.copy(e.root.position); e.heat.position.y += 2.95;
    poseEngine(e, c, show * near, 0.2);
    const phase = (((c - 1.25) % 2) + 2) % 2, lit = t >= B ? Math.exp(-phase * (i === 0 && t < B + 0.9 ? 4.2 : 6)) * near * (phase < 1.9 ? 1 : 0) : 0;
    e.fire.visible = lit > 0.01; e.fire.scale.set(2.5 + 0.8 * Math.min(phase, 0.5), 1.9 + 2.6 * Math.min(phase, 0.42), 1); e.fire.position.y = 3.02 - 0.55 * Math.min(phase, 0.42);
    e.fire.material.color.set("#ffb060").multiplyScalar(2.4 * lit); e.heat.intensity = (i === 0 && t < B + 0.9 ? 190 : 80) * lit;
  });
  // -- the drawing lights up in the firefly's wake, then its lines leave with the engine
  hot.uniforms.r.value = 1.2 * io(t, T.ask + 0.8, T.rise + 0.35); hot.uniforms.k.value = 1 - io(t, T.rise + 0.2, T.stand + 0.4);
  // -- the firefly is the light
  const inside = t >= B - 0.04 && t < B + 0.7, p = t < B ? flyAt(t, now) : out(t), ahead = t < B ? flyAt(t + 0.05, now + 0.05) : out(t + 0.05), lean = 1 - io(t, T.dive - 0.6, T.dive + 0.1), v = ahead.clone().sub(p);
  if (t < B) p.addScaledVector(RIGHT.setFromMatrixColumn(camera.matrixWorld, 0), 1.1 * mx * lean).addScaledVector(UP.setFromMatrixColumn(camera.matrixWorld, 1), -0.7 * my * lean);
  fly.position.copy(p); bug.visible = halo.visible = !inside;
  bug.rotation.set(-0.35 + clamp(v.z * 2, -0.5, 0.5), 0, clamp(-v.x * 3.2, -0.9, 0.9) - 0.3); bug.wings.forEach((w) => { w.rotation.y = w.s * (0.5 + 0.75 * Math.sin(now * 118)); w.rotation.z = w.s * 0.45; });
  const wake = io(t, 0.05, 1.1), hush = io(t, T.dive, B - 0.1), charge = Math.pow(seg(t, B - 1.0, B - 0.05), 2);
  halo.scale.setScalar((2.1 + 0.12 * Math.sin(now * 5)) * wake * (1 + 0.5 * charge) * (t >= B ? io(t, B + 0.7, B + 1.3) : 1)); halo.material.opacity = 0.95;
  const reach = t < B ? 1 : io(t, B + 0.6, B + 1.6);
  const high = io(t, T.stand - 0.4, T.up); lamp.position.copy(p).add(new V3(0, mix(0.95, 0.15, high), mix(0.1, 0.35, high))); lamp.intensity = mix(11, 46, high) * wake * mix(1, 0.42, hush) * reach + 30 * charge * (t < B ? 1 : 0);
  rim.intensity = 0.55 * io(t, T.up - 0.2, T.up + 0.6) * mix(1, 0.3, hush) + 0.5 * run;
  scene.environmentIntensity = mix(0.07, 0.6, io(t, T.rise, T.up)) * (t < B ? mix(1, 0.3, hush) : mix(0.5, 1.15, run));
  // -- dust, air, sparks
  for (let i = 0; i < 340; i++) { const a = hash(i) * 16 - 8, b = hash(i + 0.2) * 9 + ((now * (0.06 + 0.1 * hash(i + 0.6))) % 1), c = hash(i + 0.4) * 16 - 8, x = a + 0.4 * Math.sin(now * 0.4 + i), d = Math.hypot(x - p.x, b - p.y, c - p.z); dust.put(i, x, b, c, 0.75 * Math.exp(-d * d * 0.16) * wake); } dust.done();
  const draw = io(t, T.say1 - 0.2, T.say1 + 0.2) * (1 - io(t, T.say3 - 0.2, B - 0.2)), pist = 2.1 + 0.5 * Math.sin(2 * Math.PI * clock) + 0.38;
  for (let i = 0; i < 150; i++) {
    const s = (hash(i) + seg(t, T.say1 - 0.2, T.say2 + 0.3) * 1.25 - 0.25), a = hash(i + 0.1) * 6.28, r = 0.1 * Math.sqrt(hash(i + 0.2)); let x, y, z, k = 1;
    if (s < 1) { const u = clamp(s), q = [[-2.1, 4.47], [-1.85, 3.97], [-1.4, 3.67], [-0.9, 3.62], [-0.32, 3.3]], j = Math.min(3, Math.floor(u * 4)), f = u * 4 - j; x = mix(q[j][0], q[j + 1][0], f) + r * Math.cos(a); y = mix(q[j][1], q[j + 1][1], f) + r * Math.sin(a); z = r * Math.sin(a * 2); k = seg(s, -0.05, 0.1); }
    else { const R = 0.52 * Math.sqrt(hash(i + 0.3)), a2 = a + now * (0.8 + hash(i)); x = R * Math.cos(a2); z = R * Math.sin(a2); y = mix(pist, 3.18, hash(i + 0.5)); const near = io(s, 1, 1.12); x = mix(-0.32, x, near); y = mix(3.3, y, near); }
    air.put(i, x, y, z, draw * k * (s < 0 ? 0 : 1.5));
  } air.done();
  const st = t - B;
  for (let i = 0; i < 420; i++) { const life = 0.5 + 1.5 * hash(i + 0.9), a = hash(i) * 6.28, e = hash(i + 0.3) * 1.5 - 0.35, s = 3.5 + 11 * hash(i + 0.6) ** 2, u = (1 - Math.exp(-st * 2.1)) / 2.1; const k = st < 0 || st > life ? 0 : (1 - st / life) ** 1.5 * (0.7 + 0.5 * Math.sin(t * 40 + i)); sparks.put(i, Math.cos(a) * Math.cos(e) * s * u, BASE + 3.0 + Math.sin(e) * s * u + 1.2 * u - 2.4 * st * st * 0.5, Math.sin(a) * Math.cos(e) * s * u, k); } sparks.done();
  bloom.strength = 0.42 + 0.5 * shake; renderer.toneMappingExposure = 1.05;
  composer.render();
  return { flash: t >= B ? 0.95 * Math.exp(-(t - B) * 18) : 0 };
}

let far = 1;
/** x, y: how far the engine stands from the middle of the picture, as a share of its size. */
function fit(w, h, { sharp = 1, x = 0, y = 0 } = {}) {
  W = Math.max(2, w); H = Math.max(2, h);
  renderer.setPixelRatio(sharp); renderer.setSize(W, H, false);
  composer.setPixelRatio(sharp); composer.setSize(W, H);
  camera.aspect = W / H; camera.setViewOffset(W, H, -x * W, -y * H, W, H);
  far = Math.max(1, Math.pow(1.5 / camera.aspect, 0.62)); // a narrow picture stands further back
}

// everything is made ready before it is shown, the neighbours and the fire too, so nothing stutters on the way
fit(64, 36);
engines.forEach((e) => { e.root.visible = e.fire.visible = true; });
// Built for where they are really drawn, which is the glow's buffer and not the screen: a material
// made ready for the wrong one is made all over again, at once, on the first real frame.
const quads = (mats) => { const g = new THREE.Scene(), plane = new THREE.PlaneGeometry(2, 2); for (const m of mats) g.add(new THREE.Mesh(plane, m)); return g; };
renderer.setRenderTarget(composer.renderTarget1);
const ready = [renderer.compileAsync(scene, camera)];
await breath();
ready.push(renderer.compileAsync(quads([bloom.materialHighPassFilter, ...bloom.separableBlurMaterials, bloom.compositeMaterial, bloom.blendMaterial]), camera));
renderer.setRenderTarget(null);
await Promise.all(ready);
for (const m of [right, left, lines]) await m.decode().catch(() => {});
for (const t of [3, 7, B + 0.05, T.end]) { await breath(); draw(t); }
return { T, draw, fit };
}
