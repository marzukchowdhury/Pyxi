// The drawing kit a picture is written with (pyxi/studio/__init__.py). It runs in a page with no
// network, on this PC. Short calls that look good by default: soft light, real shadows, rounded
// edges, honest materials. `THREE` and the 2D canvas `c` are there for everything else.
(() => {
  const W = 1600, H = 900;
  const flat = document.createElement("canvas"); // everything painted in 2D
  flat.width = W; flat.height = H;
  const c = flat.getContext("2d");
  c.lineCap = c.lineJoin = "round";
  const out = document.createElement("canvas");
  out.width = W; out.height = H;
  const o = out.getContext("2d");
  document.body.appendChild(out);

  let R = null, scene = null, camera = null, into = null, sun = null, view = null;
  const num = (v, d) => (typeof v === "number" && isFinite(v) ? v : d);
  const outline2 = (v, d) => { const q = (Array.isArray(v) ? v : []).filter((p) => Array.isArray(p) && isFinite(p[0]) && isFinite(p[1])); return q.length > 1 ? q : d; };
  const at = (p) => (Array.isArray(p) ? [num(p[0], 0), num(p[1], 0), num(p[2], 0)] : [0, 0, 0]);

  // A small seeded random, so the same picture comes out the same when one part is changed.
  let seed = 7;
  const rnd = (a = 1, b) => {
    seed = (seed * 1664525 + 1013904223) % 4294967296;
    const t = seed / 4294967296;
    return b === undefined ? t * a : a + t * (b - a);
  };

  const MOODS = {
    day: { bg: ["#8ec5f2", "#eaf4fb"], sun: "#fff4e0", power: 3.4, fill: 0.75, sky: "#bfdcff", ground: "#9c927f", from: [6, 10, 7] },
    studio: { bg: ["#7d8aa5", "#39414f"], sun: "#fff3e2", power: 3.6, fill: 0.6, sky: "#dfe8ff", ground: "#3a342e", from: [5, 9, 6] },
    warm: { bg: ["#f3c58b", "#7a3f2c"], sun: "#ffd9a0", power: 3.8, fill: 0.55, sky: "#ffe2bd", ground: "#5b3a28", from: [-7, 7, 5] },
    sunset: { bg: ["#2b2350", "#ff9a5a"], sun: "#ffb070", power: 3.6, fill: 0.55, sky: "#8f7bd0", ground: "#6b3b32", from: [-9, 4, 3] },
    night: { bg: ["#070b1d", "#1d2b52"], sun: "#a9c4ff", power: 1.9, fill: 0.4, sky: "#43598f", ground: "#101526", from: [-5, 9, 5] },
    white: { bg: ["#ffffff", "#e6e9ee"], sun: "#ffffff", power: 2.7, fill: 0.95, sky: "#ffffff", ground: "#c9c9c9", from: [5, 9, 6] },
  };

  function backdrop(colors) {
    const k = document.createElement("canvas"); k.width = W; k.height = H;
    const x = k.getContext("2d");
    const g = x.createLinearGradient(0, 0, 0, H);
    colors.forEach((v, i) => g.addColorStop(colors.length < 2 ? 0 : i / (colors.length - 1), v));
    x.fillStyle = g; x.fillRect(0, 0, W, H);
    const t = new THREE.CanvasTexture(k); t.colorSpace = THREE.SRGBColorSpace;
    return t;
  }

  // Soft boxes around the scene: what shiny things reflect.
  function reflections(m) {
    const room = new THREE.Scene();
    room.background = new THREE.Color(m.ground).lerp(new THREE.Color(m.sky), 0.35).multiplyScalar(0.55);
    const panel = (w, h, p, v, color) => {
      const q = new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshBasicMaterial({ color: new THREE.Color(color).multiplyScalar(v), side: THREE.DoubleSide }));
      q.position.set(...p); q.lookAt(0, 0, 0); room.add(q);
    };
    panel(9, 9, [0, 9, 0], 5, m.sky); panel(4, 9, [9, 4, 4], 7, m.sun); panel(3, 8, [-9, 3, 5], 3.5, m.sky); panel(10, 2, [0, 3, -10], 3, m.sun);
    const pm = new THREE.PMREMGenerator(R);
    const env = pm.fromScene(room, 0.03).texture;
    pm.dispose();
    return env;
  }

  /** Begin a 3D picture. camera/look in scene units (y is up); size: how wide the scene is. */
  function stage(opt = {}) {
    const m = { ...(MOODS[opt.mood] || MOODS.studio) };
    if (!R) {
      R = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true, powerPreference: "high-performance" });
      R.setPixelRatio(1.5); R.setSize(W, H, false);
      R.shadowMap.enabled = true; R.shadowMap.type = THREE.PCFSoftShadowMap;
      R.toneMapping = THREE.ACESFilmicToneMapping;
    }
    R.toneMappingExposure = num(opt.exposure, 1.05);
    scene = new THREE.Scene(); into = scene;
    const bg = opt.bg ? [].concat(opt.bg) : m.bg;
    scene.background = backdrop(bg.length > 1 ? bg : [bg[0], bg[0]]);
    scene.environment = reflections(m); scene.environmentIntensity = m.fill;
    const size = num(opt.size, 10), cam = at(opt.camera || [size * 0.62, size * 0.62, size * 0.95]);
    camera = new THREE.PerspectiveCamera(num(opt.fov, 32), W / H, size / 200, size * 40);
    camera.position.set(...cam); camera.lookAt(...at(opt.look));
    view = { size, look: at(opt.look), fit: opt.fit !== false };
    scene.add(new THREE.HemisphereLight(m.sky, m.ground, m.fill * 0.9));
    sun = new THREE.DirectionalLight(opt.sunColor || m.sun, num(opt.power, m.power));
    const f = at(opt.sun || m.from), l = Math.hypot(...f) || 1;
    sun.position.set(...f.map((v) => (v / l) * size * 1.8));
    sun.target.position.set(...at(opt.look)); scene.add(sun.target);
    sun.position.add(sun.target.position);
    sun.castShadow = true; sun.shadow.mapSize.set(4096, 4096);
    const s = size * 1.1, sc = sun.shadow.camera;
    sc.left = sc.bottom = -s; sc.right = sc.top = s; sc.near = size * 0.05; sc.far = size * 5;
    sun.shadow.radius = 5; sun.shadow.normalBias = size / 260; sun.shadow.bias = -0.0002;
    scene.add(sun);
    if (opt.floor !== false && opt.floor !== undefined) {
      const mt = opt.floor && opt.floor.isMaterial ? opt.floor : mat(opt.floor === true ? bg[bg.length - 1] : opt.floor, { rough: 0.85 });
      const p = new THREE.Mesh(new THREE.CircleGeometry(size * 12, 96), mt);
      p.rotation.x = -Math.PI / 2; p.position.y = num(opt.floorY, 0) - size / 2000; p.receiveShadow = true; p.userData.backdrop = true; scene.add(p);
      scene.fog = new THREE.Fog(bg[bg.length - 1], size * 2.6, size * 9);
    }
    return scene;
  }

  /** A material: a colour or a texture; rough 0..1, metal 0..1, clear (varnish) 0..1, glass, glow. */
  function mat(color = "#cccccc", k = {}) {
    if (color && color.isMaterial) return color;
    const tex = color && color.isTexture;
    const p = { color: tex ? "#ffffff" : color, roughness: num(k.rough, 0.45), metalness: num(k.metal, 0), side: k.double ? THREE.DoubleSide : THREE.FrontSide };
    if (tex) p.map = color;
    if (k.clear) { p.clearcoat = num(+k.clear, 1); p.clearcoatRoughness = 0.12; }
    if (k.glass) { p.transparent = true; p.opacity = num(k.opacity, 0.32); p.roughness = num(k.rough, 0.04); p.clearcoat = 1; p.depthWrite = false; }
    else if (k.opacity !== undefined && k.opacity < 1) { p.transparent = true; p.opacity = k.opacity; }
    if (k.glow) { p.emissive = tex ? "#ffffff" : color; p.emissiveIntensity = num(+k.glow, 1); if (tex) p.emissiveMap = color; }
    if (k.flat) p.flatShading = true;
    return new THREE.MeshPhysicalMaterial(p);
  }

  function put(geometry, material, pos, k = {}) {
    const m = geometry.isObject3D ? geometry : new THREE.Mesh(geometry, mat(material));
    if (geometry.isObject3D && material && k.repaint !== false) m.traverse((q) => { if (q.isMesh) q.material = mat(material); });
    m.position.set(...at(pos));
    if (k.rot) m.rotation.set(...at(k.rot));
    if (k.scale) Array.isArray(k.scale) ? m.scale.set(...k.scale) : m.scale.setScalar(k.scale);
    m.traverse((q) => { if (q.isMesh) { q.castShadow = k.shadow !== false && !(q.material.transparent && q.material.opacity < 0.6); q.receiveShadow = true; } });
    if (!scene) stage();
    m.userData.loose = !pos; // not placed: perhaps only made to be copied
    into.add(m);
    return m;
  }

  /** A box standing on pos (its bottom centre), with softened edges. */
  function box(w, h, d, material, pos, k = {}) {
    const r = Math.min(num(k.round, Math.min(w, h, d) * 0.06), Math.min(w, h, d) * 0.49);
    let g;
    if (r <= 0) { g = new THREE.BoxGeometry(w, h, d); g.translate(0, h / 2, 0); }
    else {
      const s = new THREE.Shape(), x = w / 2 - r, y = d / 2 - r, q = Math.min(r, x, y) * 0.999;
      s.moveTo(-x + q, -y); s.lineTo(x - q, -y); s.quadraticCurveTo(x, -y, x, -y + q); s.lineTo(x, y - q); s.quadraticCurveTo(x, y, x - q, y);
      s.lineTo(-x + q, y); s.quadraticCurveTo(-x, y, -x, y - q); s.lineTo(-x, -y + q); s.quadraticCurveTo(-x, -y, -x + q, -y);
      g = new THREE.ExtrudeGeometry(s, { depth: Math.max(h - 2 * r, 1e-4), bevelEnabled: true, bevelSize: r, bevelThickness: r, bevelSegments: 4, curveSegments: 6 });
      g.rotateX(-Math.PI / 2); g.translate(0, r, 0);
      const p = g.attributes.position, uv = g.attributes.uv; // one picture across the top
      for (let i = 0; i < p.count; i++) uv.setXY(i, p.getX(i) / w + 0.5, 0.5 - p.getZ(i) / d);
    }
    return put(g, material, pos, k);
  }
  let ball = (r, material, pos, k) => put(new THREE.SphereGeometry(r, 64, 40), material, pos, k);
  /** Standing on pos. r2: the top radius, when it narrows (0 for a cone). */
  let cyl = (r, h, material, pos, k = {}) => { const g = new THREE.CylinderGeometry(num(k.r2, r), r, h, num(k.sides, 64)); g.translate(0, h / 2, 0); return put(g, material, pos, k); };
  let cone = (r, h, material, pos, k = {}) => cyl(r, h, material, pos, { ...k, r2: 0 });
  let ring = (r, thick, material, pos, k) => put(new THREE.TorusGeometry(r, thick, 24, 96), material, pos, k);
  /** Turned on a lathe: [[radius, height], ...] from the bottom up. smooth: false keeps corners. */
  function lathe(profile, material, pos, k = {}) {
    let p = outline2(profile, [[0.3, 0], [0.3, 1]]).map(([x, y]) => new THREE.Vector2(Math.max(0, x), y));
    if (k.smooth !== false && p.length > 2) p = new THREE.SplineCurve(p).getPoints(Math.min(160, p.length * 9)).map((v) => new THREE.Vector2(Math.max(0, v.x), v.y));
    return put(new THREE.LatheGeometry(p, num(k.sides, 72)), mat(material), pos, k);
  }
  const V = (p) => new THREE.Vector3(...at(p));
  let tube = (points, r, material, pos, k = {}) => put(new THREE.TubeGeometry(new THREE.CatmullRomCurve3((Array.isArray(points) && points.length > 1 ? points : [[0, 0, 0], [0, 1, 0]]).map(V), !!k.closed), Math.min(400, Math.max(2, (points || []).length) * 24), r, 16, !!k.closed), material, pos, k);
  /** A road wheel standing on pos, its face to +z and -z: tyre, rim, spokes, hub. */
  function wheel(r, width, pos, k = {}) {
    const rim = k.rim && k.rim.isMaterial ? k.rim : mat(k.rim || "#cfd4db", { metal: 0.9, rough: 0.22 }), tyre = k.tyre && k.tyre.isMaterial ? k.tyre : mat(k.tyre || "#17181b", { rough: 0.85 });
    const w = width / 2, t = num(k.thin, 0.3) * r, i = r - t, n = num(k.spokes, 5), e = Math.min(w, t) * 0.4;
    return group((g) => {
      const p = [[i, -w], [r - e, -w], [r, -w + e], [r, w - e], [r - e, w], [i, w], [i, -w]].map(([x, y]) => new THREE.Vector2(x, y));
      put(new THREE.LatheGeometry(p, 72), tyre, [0, r, 0], { rot: [Math.PI / 2, 0, 0] });
      put(new THREE.CylinderGeometry(i, i, width * 0.5, 64), mat("#24262b", { rough: 0.7, metal: 0.4 }), [0, r, 0], { rot: [Math.PI / 2, 0, 0] });
      for (const z of [-1, 1]) {
        put(new THREE.TorusGeometry(i * 0.97, t * 0.16, 16, 72), rim, [0, r, z * w * 0.96]);
        put(new THREE.CylinderGeometry(i * 0.2, i * 0.24, width * 0.12, 32), rim, [0, r, z * w * 0.86], { rot: [Math.PI / 2, 0, 0] });
        for (let q = 0; q < n; q++) { const a = (q / n) * 2 * Math.PI, h = i * 0.86; put(new THREE.BoxGeometry(i * (n > 9 ? 0.05 : 0.2), h, width * 0.1), rim, [-Math.sin(a) * (h / 2 + i * 0.1), r + Math.cos(a) * (h / 2 + i * 0.1), z * w * 0.8], { rot: [0, 0, a] }); }
      }
    }, pos, k);
  }
  /** A flat outline [[x, y], ...] (or an SVG-like function drawing on a THREE.Shape) given thickness. */
  function extrude(outline, depth, material, pos, k = {}) {
    let s;
    if (typeof outline === "function") { s = new THREE.Shape(); outline(s); }
    else { s = new THREE.Shape(); const v = outline2(outline, [[0, 0], [1, 0], [0.5, 1]]).map(([x, y]) => new THREE.Vector2(x, y)); k.smooth ? (s.moveTo(v[0].x, v[0].y), s.splineThru([...v.slice(1), v[0]])) : s.setFromPoints(v); }
    const b = num(k.bevel, depth * 0.12);
    const g = new THREE.ExtrudeGeometry(s, { depth, bevelEnabled: b > 0, bevelSize: b, bevelThickness: b, bevelSegments: 4, curveSegments: 32 });
    g.translate(0, 0, -depth / 2);
    return put(g, material, pos, k);
  }
  /** Everything made inside fn, as one thing at pos. */
  function group(fn, pos, k = {}) {
    if (!scene) stage();
    const g = new THREE.Group(), was = into;
    into = g; try { fn(g); } finally { into = was; }
    g.userData.loose = !pos; g.position.set(...at(pos)); if (k.rot) g.rotation.set(...at(k.rot)); if (k.scale) Array.isArray(k.scale) ? g.scale.set(...k.scale) : g.scale.setScalar(k.scale);
    into.add(g); return g;
  }
  /** The same thing again somewhere else: cheap, for forests, crowds and rows. */
  function copy(thing, pos, k = {}) { if (thing.userData.loose && thing.parent) thing.parent.remove(thing); const n = thing.clone(); n.userData = {}; n.position.set(...at(pos)); if (k.rot) n.rotation.set(...at(k.rot)); if (k.scale) Array.isArray(k.scale) ? n.scale.set(...k.scale) : n.scale.setScalar(k.scale); into.add(n); return n; }
  function lamp(color, power, pos, reach = 0) { if (!scene) stage(); const s = view ? view.size : 10; const l = new THREE.PointLight(color, (Math.min(num(power, 60), 300) / 100) * s * s * 0.07, reach, 2); l.position.set(...at(pos)); into.add(l); return l; }

  /** A picture painted in 2D, for a surface: texture(512, 512, (x, w, h) => {...}). */
  function texture(w, h, paint, k = {}) {
    const q = document.createElement("canvas"); q.width = w; q.height = h; paint(q.getContext("2d"), w, h);
    const t = new THREE.CanvasTexture(q); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 16;
    if (k.repeat) { t.wrapS = t.wrapT = THREE.MirroredRepeatWrapping; t.repeat.set(...[].concat(k.repeat, k.repeat).slice(0, 2)); }
    return t;
  }
  const shade = (hex, by) => { const q = new THREE.Color(hex), h = {}; q.getHSL(h); return "#" + q.setHSL(h.h, h.s, Math.max(0, Math.min(1, h.l + by))).getHexString(); };
  const wood = (color = "#8a5a33", k = {}) => texture(1024, 1024, (x, w, h) => {
    x.fillStyle = color; x.fillRect(0, 0, w, h);
    for (let i = 0; i < 230; i++) {
      const y = rnd(h), a = rnd(3, 16), f = rnd(0.002, 0.006), p = rnd(7);
      x.strokeStyle = shade(color, rnd(-0.08, 0.05)); x.globalAlpha = rnd(0.05, 0.26); x.lineWidth = rnd(0.6, 5); x.beginPath();
      for (let u = 0; u <= w; u += 16) x.lineTo(u, y + Math.sin(u * f + p) * a + Math.sin(u * f * 3.1 + p) * a * 0.25);
      x.stroke();
    }
    x.globalAlpha = 1;
  }, k);
  const marble = (color = "#f1efe9", vein = "#9aa0a8", k = {}) => texture(1024, 1024, (x, w, h) => {
    x.fillStyle = color; x.fillRect(0, 0, w, h);
    for (let i = 0; i < 34; i++) {
      let u = rnd(w), v = rnd(h), d = rnd(6.3); x.strokeStyle = vein; x.globalAlpha = rnd(0.05, 0.4); x.lineWidth = rnd(0.5, 5); x.beginPath(); x.moveTo(u, v);
      for (let j = 0; j < 46; j++) { d += rnd(-0.5, 0.5); u += Math.cos(d) * 22; v += Math.sin(d) * 22; x.lineTo(u, v); }
      x.stroke();
    }
    x.globalAlpha = 1;
  }, k);

  // ---- for pictures painted in 2D (also drawn over a 3D one)
  const sky = (...colors) => { const g = c.createLinearGradient(0, 0, 0, H); colors.forEach((v, i) => g.addColorStop(colors.length < 2 ? 0 : i / (colors.length - 1), v)); c.fillStyle = g; c.fillRect(0, 0, W, H); };
  const glow = (x, y, r, color, a = 1) => { const g = c.createRadialGradient(x, y, 0, x, y, r), q = new THREE.Color(color), s = `${Math.round(q.clone().convertLinearToSRGB().r * 255)},${Math.round(q.clone().convertLinearToSRGB().g * 255)},${Math.round(q.clone().convertLinearToSRGB().b * 255)}`; g.addColorStop(0, `rgba(${s},${a})`); g.addColorStop(0.35, `rgba(${s},${a * 0.45})`); g.addColorStop(1, `rgba(${s},0)`); c.fillStyle = g; c.fillRect(x - r, y - r, 2 * r, 2 * r); };
  /** A smooth closed blob or line through points. */
  const curve = (pts, k = {}) => {
    const n = pts.length, P = (i) => (k.open ? pts[Math.max(0, Math.min(n - 1, i))] : pts[((i % n) + n) % n]);
    c.beginPath(); c.moveTo(...pts[0]);
    for (let i = 0; i < (k.open ? n - 1 : n); i++) { const a = P(i - 1), b = P(i), d = P(i + 1), e = P(i + 2); c.bezierCurveTo(b[0] + (d[0] - a[0]) / 6, b[1] + (d[1] - a[1]) / 6, d[0] - (e[0] - b[0]) / 6, d[1] - (e[1] - b[1]) / 6, d[0], d[1]); }
    if (!k.open) c.closePath();
    if (k.fill) { c.fillStyle = k.fill; c.fill(); }
    if (k.stroke) { c.strokeStyle = k.stroke; c.lineWidth = num(k.width, 4); c.stroke(); }
  };
  const grad = (x0, y0, x1, y1, ...colors) => { const g = c.createLinearGradient(x0, y0, x1, y1); colors.forEach((v, i) => g.addColorStop(colors.length < 2 ? 0 : i / (colors.length - 1), v)); return g; };

  // The words after the sizes in any order, or some left out: a material is a colour, a texture or a
  // material; a place is a list; the rest are options. A slip in the order must not lose a part.
  const sorted = (rest) => {
    let m, p, k = {};
    for (const v of rest) {
      if (v === undefined || v === null) continue;
      if (Array.isArray(v) || v.isVector3) p = p || (v.isVector3 ? [v.x, v.y, v.z] : v);
      else if (typeof v === "string" || v.isMaterial || v.isTexture) m = m || v;
      else if (typeof v === "object") k = { ...k, ...v };
    }
    if (!m && k.material) m = k.material;
    if (!m && k.color) m = k.color;
    return [m, p || k.pos || k.position, k];
  };
  const loosely = (fn, sizes) => (...a) => fn(...a.slice(0, sizes), ...sorted(a.slice(sizes)));
  const placed = (fn) => (a, b, ...rest) => { const [, p, k] = sorted(rest); return fn(a, b, p, k); };
  [box, ball, cyl, cone, ring, lathe, tube, extrude, put] = [loosely(box, 3), loosely(ball, 1), loosely(cyl, 2), loosely(cone, 2), loosely(ring, 2), loosely(lathe, 1), loosely(tube, 2), loosely(extrude, 2), loosely(put, 1)];
  wheel = placed(wheel);

  // ---- things people ask for all the time, made well once

  const KINDS = { // roofline and cabin, 4.5 long, nose to +x
    sports: { top: [[2.3, 0.5], [2.16, 0.7], [1.75, 0.86], [1.3, 0.93], [0.75, 0.93], [-0.6, 0.94], [-1.5, 0.98], [-2.1, 0.95], [-2.28, 0.72]], cab: [[1.0, 0.88], [0.12, 1.2], [-0.55, 1.22], [-1.75, 0.92]], r: 0.33, low: 0.2, wide: 1.92, at: [1.38, -1.36] },
    sedan: { top: [[2.3, 0.58], [2.2, 0.78], [1.4, 0.92], [0.9, 0.96], [-1.2, 0.99], [-2.1, 1.0], [-2.28, 0.76]], cab: [[1.05, 0.9], [0.3, 1.42], [-0.85, 1.43], [-1.65, 0.95]], r: 0.34, low: 0.24, wide: 1.84, at: [1.4, -1.36] },
    suv: { top: [[2.25, 0.7], [2.18, 0.98], [1.3, 1.1], [0.9, 1.12], [-1.5, 1.14], [-2.2, 1.14], [-2.27, 0.8]], cab: [[1.05, 1.05], [0.5, 1.72], [-1.85, 1.72], [-2.15, 1.1]], r: 0.4, low: 0.34, wide: 1.92, at: [1.38, -1.34] },
  };
  /** A whole car standing on pos, nose to +x. {kind: sports|sedan|suv, paint, rim, wing} */
  function car(pos, k = {}) {
    const q = KINDS[k.kind] || KINDS.sports, half = q.wide / 2, b = 0.09;
    const paint = k.paint && k.paint.isMaterial ? k.paint : mat(k.paint || "#c8101a", { rough: 0.28, metal: 0.35, clear: 1 });
    const dark = mat("#101216", { rough: 0.6 }), pane = mat("#0f1620", { rough: 0.06, metal: 0.4, clear: 1 }), chrome = mat("#d5dae0", { metal: 0.95, rough: 0.18 });
    const bend = (g, fn) => { const a = g.attributes.position; for (let i = 0; i < a.count; i++) a.setXYZ(i, ...fn(a.getX(i), a.getY(i), a.getZ(i))); g.computeVertexNormals(); return g; };
    const slab = (shape, wide, bev, steps) => { const g = new THREE.ExtrudeGeometry(shape, { depth: wide - 2 * bev, steps, bevelEnabled: true, bevelSize: bev, bevelThickness: bev, bevelSegments: 6, curveSegments: 40 }); g.translate(0, 0, -(wide - 2 * bev) / 2); return g; };
    const plan = (x, z) => x - Math.sign(x) * 0.34 * Math.pow(Math.min(1, Math.abs(z) / half), 3) * Math.pow(Math.min(1, Math.abs(x) / 2.3), 6);
    return group(() => {
      const s = new THREE.Shape(), R = q.r + 0.03 + b;
      s.moveTo(-2.18, q.low + 0.12); s.lineTo(-2.0, q.low + b);
      for (const x of [q.at[1], q.at[0]]) { const y = q.low + b, a = Math.asin(Math.max(-1, (y - q.r) / R)); s.lineTo(x - Math.cos(a) * R, y); s.absarc(x, q.r, R, Math.PI - a, a, true); }
      s.lineTo(2.1, q.low + b); s.lineTo(2.22, q.low + 0.14);
      s.splineThru(q.top.map(([x, y]) => new THREE.Vector2(x - Math.sign(x) * b * 0.6, y - b)));
      s.closePath();
      put(bend(slab(s, q.wide, b, 14), (x, y, z) => [plan(x, z), y, z * (1 - 0.07 * Math.max(0, (y - 0.55) / 0.5))]), paint, [0, 0, 0]);
      put(new THREE.BoxGeometry(3.6, 0.42, q.wide * 0.72), dark, [0, q.low + 0.27, 0]); // what shows in the arches
      const y0 = q.cab[0][1], y1 = q.cab[1][1], lean = (y) => 1 - 0.27 * Math.max(0, Math.min(1.1, (y - y0) / (y1 - y0))), cw = q.wide * 0.86;
      const cs = new THREE.Shape(); cs.moveTo(q.cab[0][0], y0 - 0.12); q.cab.forEach(([x, y]) => cs.lineTo(x, y)); cs.lineTo(q.cab[3][0], y0 - 0.12); cs.closePath();
      put(bend(slab(cs, cw, 0.03, 6), (x, y, z) => [x - 0.1 * Math.sign(x - q.cab[2][0]) * Math.pow(Math.abs(z) / half, 2), y, z * lean(y)]), pane, [0, 0, 0]);
      const [A, B, C, D] = q.cab, top = cw * 0.5 * 0.73;
      const roof = new THREE.Shape(); roof.moveTo(B[0] + 0.05, B[1] - 0.005); roof.quadraticCurveTo((B[0] + C[0]) / 2, Math.max(B[1], C[1]) + 0.05, C[0] - 0.05, C[1] - 0.005); roof.lineTo(C[0] - 0.05, C[1] + 0.025); roof.quadraticCurveTo((B[0] + C[0]) / 2, Math.max(B[1], C[1]) + 0.09, B[0] + 0.05, B[1] + 0.025); roof.closePath();
      put(slab(roof, top * 2 + 0.06, 0.02, 1), paint, [0, 0, 0]);
      for (const z of [-1, 1]) {
        const e = (p, t) => [p[0], p[1] + 0.015, z * cw * 0.5 * (t ? 0.73 : 1.0)];
        tube([e(A), [(A[0] + B[0]) / 2, (A[1] + B[1]) / 2 + 0.02, z * cw * 0.5 * 0.87], e(B, 1), [(B[0] + C[0]) / 2, B[1] + 0.05, z * top], e(C, 1), [(C[0] + D[0]) / 2, (C[1] + D[1]) / 2 + 0.03, z * cw * 0.5 * 0.88], e(D)], 0.032, paint, [0, 0, 0]);
        const mx = (B[0] + C[0]) / 2 - 0.1; tube([[mx, y0, z * cw * 0.503], [mx + 0.03, y1, z * top * 1.01]], 0.03, paint, [0, 0, 0]);
        put(new THREE.SphereGeometry(0.1, 24, 16), paint, [A[0] - 0.22, y0 + 0.13, z * (half + 0.02)], { scale: [0.8, 0.62, 1.1] });
        put(new THREE.BoxGeometry(0.2, 0.02, 0.02), chrome, [mx - 0.25, q.top[q.top.length - 4][1] - 0.13, z * half * 0.995]);
        for (const x of [A[0] - 0.12, mx - 0.38]) tube([[x, q.low + 0.14, z * (half + 0.001)], [x + 0.02, 0.55, z * (half + 0.002)], [x - 0.02, q.top[q.top.length - 4][1] - 0.1, z * half * 0.985]], 0.006, dark, [0, 0, 0]);
        put(new THREE.BoxGeometry((q.at[0] - q.at[1]) - 2 * R, 0.07, 0.05), dark, [0, q.low + 0.05, z * (half - 0.03)]);
        const nose = q.top[1];
        put(new THREE.SphereGeometry(0.17, 32, 20), mat("#fffbe9", { glow: 0.9, rough: 0.1 }), [nose[0] - 0.21, nose[1] + 0.02, z * half * 0.66], { scale: [1.25, 0.42, 0.95], rot: [0, z * 0.35, -0.35], shadow: false });
        put(new THREE.BoxGeometry(0.06, 0.07, 0.42), mat("#ff1f2d", { glow: 0.9, rough: 0.2 }), [-2.235, q.top[q.top.length - 1][1] + 0.05, z * half * 0.55], { rot: [0, z * 0.12, 0], shadow: false });
        put(new THREE.CylinderGeometry(0.045, 0.045, 0.12, 24), chrome, [-2.2, q.low + 0.12, z * 0.42], { rot: [0, 0, Math.PI / 2] });
        for (const x of q.at) wheel(q.r, 0.27, [x, 0, z * (half - 0.15)], { spokes: k.spokes || (k.kind === "sedan" ? 10 : 5), rim: k.rim, thin: k.kind === "suv" ? 0.33 : 0.24 });
      }
      put(new THREE.BoxGeometry(0.08, 0.13, q.wide * 0.5), dark, [2.2, q.low + 0.19, 0]);
      put(new THREE.BoxGeometry(0.03, 0.1, 0.42), mat("#eef0f2"), [-2.27, q.low + 0.34, 0]);
      if (k.wing || (k.wing === undefined && k.kind !== "sedan" && k.kind !== "suv")) { const y = 1.16; box(0.3, 0.03, q.wide * 0.86, paint, [-2.02, y, 0], { rot: [0, 0, 0.08] }); for (const z of [-0.5, 0.5]) box(0.12, y - 0.9, 0.04, dark, [-2.0, 0.9, z]); }
    }, pos, k);
  }

  const PIECES = {
    pawn: [[0.36, 0], [0.37, 0.07], [0.31, 0.12], [0.31, 0.16], [0.2, 0.24], [0.13, 0.42], [0.115, 0.55], [0.21, 0.58], [0.21, 0.62], [0.11, 0.65]],
    rook: [[0.39, 0], [0.4, 0.08], [0.34, 0.14], [0.34, 0.18], [0.24, 0.28], [0.2, 0.6], [0.21, 0.72], [0.29, 0.77], [0.3, 0.97], [0.23, 0.97], [0.23, 0.88], [0, 0.88]],
    knight: [[0.39, 0], [0.4, 0.08], [0.34, 0.14], [0.34, 0.18], [0.29, 0.25], [0.27, 0.29], [0, 0.3]],
    bishop: [[0.39, 0], [0.4, 0.08], [0.34, 0.14], [0.34, 0.18], [0.22, 0.28], [0.14, 0.6], [0.13, 0.78], [0.24, 0.82], [0.24, 0.86], [0.13, 0.9], [0.2, 1.03], [0.18, 1.14], [0.07, 1.27], [0, 1.28]],
    queen: [[0.42, 0], [0.43, 0.09], [0.37, 0.15], [0.37, 0.2], [0.24, 0.32], [0.15, 0.7], [0.14, 0.95], [0.26, 1.0], [0.26, 1.05], [0.15, 1.09], [0.19, 1.25], [0.28, 1.4], [0.22, 1.37], [0, 1.42]],
    king: [[0.42, 0], [0.43, 0.09], [0.37, 0.15], [0.37, 0.2], [0.24, 0.32], [0.16, 0.75], [0.15, 1.02], [0.27, 1.07], [0.27, 1.12], [0.16, 1.16], [0.19, 1.3], [0.27, 1.47], [0.2, 1.5], [0, 1.55]],
  };
  /** One chess piece for a 1 x 1 square, standing on pos; a knight looks to +x. */
  function chessman(piece, material, pos, k = {}) {
    const m = mat(material, { rough: 0.25, clear: 0.6 }), name = PIECES[piece] ? piece : "pawn";
    return group(() => {
      const p = []; const v = PIECES[name].map(([x, y]) => new THREE.Vector2(x, y));
      for (let i = 0; i < v.length; i++) { const a = v[Math.max(0, i - 1)], b = v[i], d = v[Math.min(v.length - 1, i + 1)]; for (const t of [0.72, 0.86, 1]) if (i) p.push(a.clone().lerp(b, t)); if (!i) p.push(b.clone()); for (const t of [0.14, 0.28]) if (i < v.length - 1) p.push(b.clone().lerp(d, t)); }
      put(new THREE.LatheGeometry([new THREE.Vector2(0, 0), ...p], 56), m, [0, 0, 0]);
      if (name === "pawn") ball(0.19, m, [0, 0.8, 0]);
      if (name === "rook") for (let i = 0; i < 6; i++) { const a = (i / 6) * 2 * Math.PI; const s = new THREE.Shape(); s.absarc(0, 0, 0.3, -0.33, 0.33, false); s.absarc(0, 0, 0.21, 0.33, -0.33, true); const g = new THREE.ExtrudeGeometry(s, { depth: 0.11, bevelEnabled: false, curveSegments: 8 }); g.rotateX(-Math.PI / 2); put(g, m, [0, 0.96, 0], { rot: [0, a, 0] }); }
      if (name === "bishop") { ball(0.06, m, [0, 1.32, 0]); }
      if (name === "queen") { for (let i = 0; i < 9; i++) { const a = (i / 9) * 2 * Math.PI; ball(0.05, m, [Math.cos(a) * 0.255, 1.42, Math.sin(a) * 0.255]); } ball(0.08, m, [0, 1.48, 0]); }
      if (name === "king") { put(new THREE.BoxGeometry(0.08, 0.3, 0.07), m, [0, 1.7, 0]); put(new THREE.BoxGeometry(0.24, 0.08, 0.07), m, [0, 1.73, 0]); }
      if (name === "knight") {
        const s = new THREE.Shape(); s.moveTo(-0.24, 0.27);
        s.bezierCurveTo(-0.36, 0.6, -0.28, 0.98, 0.0, 1.13); s.lineTo(0.02, 1.25); s.lineTo(0.1, 1.12); // back of the neck, ear
        s.bezierCurveTo(0.22, 1.06, 0.3, 0.94, 0.42, 0.78); s.bezierCurveTo(0.46, 0.7, 0.42, 0.62, 0.34, 0.62); // brow, muzzle
        s.bezierCurveTo(0.27, 0.62, 0.25, 0.7, 0.13, 0.69); s.bezierCurveTo(0.04, 0.66, 0.1, 0.55, 0.18, 0.46); s.bezierCurveTo(0.24, 0.38, 0.25, 0.32, 0.24, 0.27); s.closePath(); // jaw, chest
        const g = new THREE.ExtrudeGeometry(s, { depth: 0.12, bevelEnabled: true, bevelSize: 0.035, bevelThickness: 0.09, bevelSegments: 8, curveSegments: 24 }); g.translate(0, 0, -0.06); put(g, m, [0, 0, 0]);
        for (const z of [-1, 1]) { ball(0.032, mat("#000000", { rough: 0.2 }), [0.17, 0.95, z * 0.135]); ball(0.018, mat("#000000", { rough: 0.6 }), [0.37, 0.72, z * 0.13]); }
        for (let i = 0; i < 6; i++) { const t = i / 5; put(new THREE.SphereGeometry(0.075, 20, 14), m, [-0.29 + t * t * 0.24, 0.45 + t * 0.62, 0], { scale: [0.7, 1, 0.75] }); }
      }
    }, pos, k);
  }

  /** A chess board standing on pos, squares 1 x 1, its top 0.45 up, with the pieces of a position
   * (the first field of a FEN) or none. White is at +z. */
  function chessboard(pos, k = {}) {
    const light = mat(k.light || wood("#e8d3a8"), { rough: 0.22, clear: 0.8 }), dark = mat(k.dark || wood("#6b3a1e"), { rough: 0.22, clear: 0.8 });
    const START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR", N = { k: "king", q: "queen", r: "rook", b: "bishop", n: "knight", p: "pawn" };
    return group(() => {
      box(9.5, 0.4, 9.5, mat(k.frame || wood("#4a2614"), { rough: 0.3, clear: 0.7 }), [0, 0, 0], { round: 0.12 });
      box(8.24, 0.03, 8.24, mat("#c9a24b", { metal: 0.9, rough: 0.28 }), [0, 0.39, 0], { round: 0 });
      for (let x = 0; x < 8; x++) for (let z = 0; z < 8; z++) box(1, 0.05, 1, (x + z) % 2 ? dark : light, [x - 3.5, 0.4, z - 3.5], { round: 0.008 });
      const fen = k.pieces === false ? "" : typeof k.pieces === "string" && k.pieces.split("/").length === 8 ? k.pieces : START;
      const W1 = mat(k.white || "#f3e8cf", { rough: 0.24, clear: 0.7 }), B1 = mat(k.black || "#2a1c17", { rough: 0.22, clear: 0.7 });
      fen.split(" ")[0].split("/").forEach((row, z) => { let x = 0; for (const h of row) { if (/\d/.test(h)) { x += +h; continue; } const n = N[h.toLowerCase()]; if (n && x < 8) { const white = h !== h.toLowerCase(); chessman(n, white ? W1 : B1, [x - 3.5, 0.45, z - 3.5], { rot: [0, white ? 1.15 : -1.15, 0] }); } x++; } });
    }, pos, k);
  }

  /** A tree standing on pos. {kind: round|pine|palm, leaf, bark} */
  function tree(height, pos, k = {}) {
    const h = num(height, 4), bark = mat(k.bark || "#6b4a30", { rough: 0.95 }), green = typeof k.leaf === "string" ? k.leaf : k.kind === "pine" ? "#2f6b45" : "#4f9a45";
    const greens = [-0.07, 0, 0.06].map((v) => mat(shade(green, v), { rough: 0.9, flat: true }));
    return group(() => {
      if (k.kind === "pine") { cyl(h * 0.035, h * 0.3, bark, [0, 0, 0]); for (let i = 0; i < 6; i++) { const t = i / 6; put(new THREE.ConeGeometry(h * 0.24 * (1 - t * 0.78), h * 0.27, 11), greens[i % 3], [0, h * (0.27 + t * 0.66), 0], { rot: [0, i * 1.3, 0] }); } return; }
      if (k.kind === "palm") {
        tube([[0, 0, 0], [h * 0.04, h * 0.35, 0], [h * 0.12, h * 0.7, 0], [h * 0.22, h * 0.95, 0]], h * 0.028, bark, [0, 0, 0]);
        for (let i = 0; i < 11; i++) { const a = (i / 11) * 6.283, s = new THREE.Shape(); s.moveTo(0, 0); s.quadraticCurveTo(h * 0.2, h * 0.07, h * 0.42, 0); s.quadraticCurveTo(h * 0.2, -h * 0.07, 0, 0); const g = new THREE.ShapeGeometry(s, 16), p = g.attributes.position; for (let j = 0; j < p.count; j++) { const x = p.getX(j), y = p.getY(j); p.setXYZ(j, x, h * 0.1 * Math.sin((x / h) * 5) - (x * x) / h * 1.3 - Math.abs(y) * 0.5, y); } g.computeVertexNormals(); put(g, mat(shade(green, rnd(-0.06, 0.06)), { rough: 0.7, double: true }), [h * 0.22, h * 0.95, 0], { rot: [0, a, 0] }); }
        return;
      }
      cyl(h * 0.05, h * 0.55, bark, [0, 0, 0], { r2: h * 0.028 });
      for (const a of [0.4, 2.5, 4.6]) tube([[0, h * 0.36, 0], [Math.cos(a) * h * 0.09, h * 0.48, Math.sin(a) * h * 0.09], [Math.cos(a) * h * 0.17, h * 0.6, Math.sin(a) * h * 0.17]], h * 0.017, bark, [0, 0, 0]);
      for (let i = 0; i < 26; i++) { const a = i * 2.4, y = 1 - (i / 25) * 1.7, q = Math.sqrt(Math.max(0, 1 - y * y)), w = h * 0.2; put(new THREE.IcosahedronGeometry(h * rnd(0.12, 0.17), 1), greens[y > 0.35 ? 2 : y > -0.3 ? 1 : 0], [Math.cos(a) * q * w * 1.15, h * 0.7 + y * w * 0.85, Math.sin(a) * q * w * 1.15], { rot: [i, i * 2, 0] }); }
    }, pos, k);
  }
  [car, chessboard, chessman, tree] = [((fn) => (...a) => { const [, p, k] = sorted(a); return fn(p, k); })(car), ((fn) => (...a) => { const [, p, k] = sorted(a); return fn(p, k); })(chessboard), loosely(chessman, 1), ((fn) => (v, ...a) => { const [, p, k] = sorted(a); return fn(v, p, k); })(tree)];

  /** Names for the parts of a picture: labels([["Aorta", [x, y]], ...]), or [x, y, z] in 3D. Each
   * name stands in a column at the side its part is on, and its line ends on the very point given. */
  let turning = false, named = null; // the names written on a 3D picture, and what was under them
  function labels(list, k = {}) {
    if (scene && !turning) named = { list: Array.isArray(list) ? list : [], k, under: still() };
    const size = num(k.size, Math.round(H / 32)), pad = size * 0.55, tall = size * 1.75, edge = size * 0.9;
    c.save();
    c.globalAlpha = 1; c.globalCompositeOperation = "source-over"; c.shadowBlur = 0; c.shadowColor = "transparent"; c.setTransform(1, 0, 0, 1, 0, 0);
    c.font = `600 ${size}px "Segoe UI", sans-serif`; c.textBaseline = "middle"; c.textAlign = "left";
    if (camera) camera.updateMatrixWorld(true);
    const all = (Array.isArray(list) ? list : []).flatMap((it) => {
      const [text, p] = Array.isArray(it) ? it : [it && (it.text || it.label), it && (it.at || it.point)];
      if (!text || !Array.isArray(p) || !p.slice(0, 3).every((v) => isFinite(v))) return [];
      let [x, y] = p;
      if (p.length > 2 && camera) { const q = new THREE.Vector3(...p).project(camera); x = ((q.x + 1) / 2) * W; y = ((1 - q.y) / 2) * H; }
      return [{ text: String(text), x: Math.min(W - 6, Math.max(6, x)), y: Math.min(H - 6, Math.max(6, y)), w: c.measureText(String(text)).width + pad * 2 }];
    }).sort((a, b) => a.x - b.x);
    // Half the names a side at most one apart, and a part well over to one side keeps that side.
    const most = Math.max(Math.ceil(all.length / 2), Math.floor((H - edge * 2) / (tall * 1.25)));
    const left = all.filter((q, i) => q.x < W / 2 && i < most), right = all.filter((q) => !left.includes(q));
    while (left.length - right.length > 2) right.push(left.pop());
    while (right.length - left.length > 2) left.push(right.shift());
    for (const [side, column] of [[0, left], [1, right]]) {
      column.sort((a, b) => a.y - b.y);
      const gap = Math.min(tall * 1.3, (H - edge * 2 - tall) / Math.max(1, column.length - 1));
      column.forEach((q, i) => { q.at = Math.max(q.y, i ? column[i - 1].at + gap : edge + tall / 2); });
      for (let i = column.length - 1, low = H - edge - tall / 2; i >= 0; i--, low -= gap) column[i].at = Math.min(column[i].at, low);
      for (const q of column) q.left = side ? W - edge - q.w : edge;
    }
    for (const q of all) {
      const from = q.x > q.left + q.w ? q.left + q.w : q.x < q.left ? q.left : q.x;
      for (const [ink, wide] of [["rgba(255,255,255,0.9)", size * 0.24], ["#1d2230", size * 0.09]]) {
        c.strokeStyle = ink; c.lineWidth = wide; c.beginPath(); c.moveTo(from, q.at); c.lineTo(q.x, q.y); c.stroke();
      }
      c.fillStyle = "#1d2230"; c.strokeStyle = "#ffffff"; c.lineWidth = size * 0.11; c.beginPath(); c.arc(q.x, q.y, size * 0.24, 0, 7); c.fill(); c.stroke();
    }
    for (const q of all) {
      c.fillStyle = "rgba(255,253,246,0.96)"; c.strokeStyle = "#1d2230"; c.lineWidth = size * 0.07;
      c.beginPath(); c.roundRect(q.left, q.at - tall / 2, q.w, tall, size * 0.4); c.fill(); c.stroke();
      c.fillStyle = "#1d2230"; c.fillText(q.text, q.left + pad, q.at + size * 0.04);
    }
    c.restore();
    return all.map((q) => ({ text: q.text, x: q.x, y: q.y, box: [q.left, q.at - tall / 2, q.w, tall] }));
  }

  Object.assign(window, { labels, car, chessboard, chessman, tree, W, H, c, stage, mat, put, box, ball, cyl, cone, ring, lathe, tube, extrude, wheel, group, copy, lamp, texture, wood, marble, shade, rnd, sky, glow, curve, grad });

  for (const [name, get] of [["scene", () => scene], ["camera", () => camera], ["sun", () => sun]]) Object.defineProperty(window, name, { get, set() {}, configurable: true });

  /** What the picture is of: its box and corners, without the scenery (a floor, a wall, hills). */
  function subject() {
    const pts = [], b = new THREE.Box3(), all = new THREE.Box3(), scenery = [];
    const near = view.size * 1.3, mid = new THREE.Vector3(...view.look);
    scene.traverse((q) => {
      if (!q.isMesh || q.userData.backdrop || !q.visible) return;
      b.setFromObject(q);
      const s = b.getSize(new THREE.Vector3());
      if (Math.max(s.x, s.y, s.z) > view.size * 1.6 || b.getCenter(new THREE.Vector3()).distanceTo(mid) > near) { scenery.push(q); return; }
      all.union(b);
      // Its own points, not its box's corners: a round rug's box has four that are not there,
      // and the subject came out small and off the middle.
      const at = q.geometry.attributes.position, step = Math.max(1, Math.floor(at.count / 60));
      for (let i = 0; i < at.count; i += step) pts.push(new THREE.Vector3().fromBufferAttribute(at, i).applyMatrix4(q.matrixWorld));
    });
    return { pts, all, scenery };
  }

  // The whole subject in the picture and filling it, wherever the camera was put: moved along its
  // own line of sight and aimed at the middle. Not when it stands inside the scene (a room).
  function fit() {
    if (!view || !view.fit) return;
    scene.updateMatrixWorld(true);
    const { pts, all } = subject();
    if (pts.length < 8 || all.containsPoint(camera.position)) return;
    const dir = camera.getWorldDirection(new THREE.Vector3()), home = camera.position.clone();
    for (let i = 0; i < 12; i++) {
      camera.updateMatrixWorld(true);
      let l = 9, r = -9, t = -9, d = 9;
      for (const p of pts) { const q = p.clone().applyMatrix4(camera.matrixWorldInverse), z = Math.max(-q.z, view.size * 0.05), e = camera.projectionMatrix.elements; const x = (q.x * e[0]) / z, y = (q.y * e[5]) / z; l = Math.min(l, x); r = Math.max(r, x); t = Math.max(t, y); d = Math.min(d, y); }
      const far = camera.position.distanceTo(all.getCenter(new THREE.Vector3())), fill = Math.max(r - l, t - d) / 2, half = Math.tan((camera.fov * Math.PI) / 360) * far;
      camera.translateX(((l + r) / 2) * half * camera.aspect); camera.translateY(((t + d) / 2) * half);
      const want = fill > 0.86 ? 0.86 : fill < 0.7 ? 0.7 : fill;
      camera.position.addScaledVector(dir, far * (1 - fill / want) * 0.9);
      if (Math.abs(fill - want) < 0.01 && Math.abs(l + r) + Math.abs(t + d) < 0.03) break;
    }
    if (!isFinite(camera.position.length())) camera.position.copy(home);
    camera.updateMatrixWorld(true);
  }

  // ---- what Pyxi calls
  let failed = "";
  addEventListener("error", (e) => { failed = String(e.message || e).slice(0, 300); });
  // `const x` at the top of one part and again in the next must not lose the second part, nor may a
  // name the page owns (top, name, status...): top-level names become plain, reusable ones.
  const OWNED = new Set(["top", "name", "status", "location", "parent", "self", "length", "closed", "origin", "history", "frames", "event", "screen", "window", "document", "scene", "camera", "sun", "W", "H", "c", "THREE"]);
  const renamed = new Set();
  function plain(code) {
    let out = "", depth = 0, i = 0, before = "";
    const n = code.length;
    while (i < n) {
      const ch = code[i], two = code.slice(i, i + 2);
      let end = 0;
      if (two === "//") { end = code.indexOf("\n", i); end = end < 0 ? n : end; }
      else if (two === "/*") { end = code.indexOf("*/", i); end = end < 0 ? n : end + 2; }
      else if (ch === '"' || ch === "'" || ch === "`") { end = i + 1; while (end < n && code[end] !== ch) end += code[end] === "\\" ? 2 : 1; end++; }
      if (end) { out += code.slice(i, end); i = end; before = "x"; continue; }
      if ("([{".includes(ch)) depth++; else if (")]}".includes(ch)) depth--;
      const word = !/[\w$.]/.test(before) && /^(const|let)\s/.exec(code.slice(i, i + 6));
      if (word && depth === 0) {
        out += "var"; i += word[1].length; before = "r";
        const own = /^\s+([\w$]+)\s*[=;,]/.exec(code.slice(i, i + 80));
        if (own && OWNED.has(own[1])) renamed.add(own[1]);
        continue;
      }
      out += ch; before = ch; i++;
    }
    for (const name of renamed) out = out.replace(new RegExp("(?<![\\w$.'\"])" + name + "(?![\\w$'\"]|\\s*:)", "g"), name + "_");
    return out;
  }
  // ---- the picture on its way: what a part added, a little at a time, so it can be watched
  const MOST = 5; // moments kept of one part
  let shots = [], ops = 0, every = 1, shown = null, parted = null;
  const still = () => { const k = document.createElement("canvas"); k.width = W; k.height = H; k.getContext("2d").drawImage(flat, 0, 0); return k; };
  for (const name of ["fill", "stroke", "fillRect", "strokeRect", "fillText", "strokeText", "drawImage"]) {
    const real = c[name].bind(c);
    c[name] = (...a) => {
      real(...a);
      if (!parted || ++ops % every) return;
      shots.push(still());
      if (shots.length > MOST * 2) { shots = shots.filter((_, i) => i % 2); every *= 2; }
    };
  }
  const eye = () => ({ p: camera.position.clone(), q: camera.quaternion.clone() });
  /** Renders what is there, with this layer of 2D over it. */
  function compose(layer) {
    o.globalCompositeOperation = "source-over"; o.fillStyle = "#ffffff"; o.fillRect(0, 0, W, H);
    if (scene && camera) { R.render(scene, camera); o.imageSmoothingQuality = "high"; o.drawImage(R.domElement, 0, 0, W, H); }
    if (layer) o.drawImage(layer, 0, 0);
    return out;
  }
  const quick = (layer) => compose(layer).toDataURL("image/jpeg", 0.95).slice(23);
  /** The moments between the picture before the last part and the one after it: [moved, jpeg]. */
  window.__steps = () => {
    const was = parted, got = [];
    parted = null;
    if (!was) return got;
    const layers = shots; shots = [];
    if (scene && camera) {
      const solid = (q) => q.isMesh || q.isLine || q.isPoints || q.isSprite;
      const count = (q) => { let n = 0; q.traverse((x) => { if (solid(x)) n++; }); return n; };
      let units = [];
      const find = (q) => { for (const k of q.children) { if (!was.had.has(k)) { if (!k.userData.backdrop && k.visible && count(k)) units.push(k); } else find(k); } };
      find(scene);
      // One big thing is made from its pieces, not brought in whole.
      for (let i = 0; i < 6 && units.length < MOST; i++) {
        const big = units.filter((q) => !solid(q) && q.children.length > 1).sort((a, b) => count(b) - count(a))[0];
        if (!big) break;
        units.splice(units.indexOf(big), 1, ...big.children.filter((k) => k.visible && count(k)));
      }
      const same = shown && shown.scene === scene;
      const to = eye(), far = same ? Math.max(shown.p.distanceTo(to.p) / view.size, shown.q.angleTo(to.q)) : 0;
      if (units.length || far > 1e-5) {
        for (const q of units) q.visible = false;
        if (far > 1e-5) {
          for (const t of far > 0.01 ? [0.3, 0.72, 1] : [1]) { camera.position.lerpVectors(shown.p, to.p, t); camera.quaternion.slerpQuaternions(shown.q, to.q, t); got.push([true, quick(was.flat)]); }
          camera.position.copy(to.p); camera.quaternion.copy(to.q); camera.updateMatrixWorld(true);
        } else if (!same) got.push([false, quick(was.flat)]);
        const n = Math.min(MOST, units.length) || 1, sizes = units.map(count), total = sizes.reduce((a, b) => a + b, 0);
        let sum = 0, step = 1;
        units.forEach((q, i) => {
          q.visible = true; sum += sizes[i];
          if (sum >= (total * step) / n && i + 1 < units.length) { got.push([false, quick(was.flat)]); while (sum >= (total * step) / n) step++; }
        });
      }
      shown = { scene, ...eye() };
    }
    if (layers.length > 1) {
      const n = Math.min(MOST, layers.length);
      for (let i = 1; i < n; i++) got.push([false, quick(layers[Math.floor((i * layers.length) / n) - 1])]);
    }
    return got;
  };
  /** One part of the picture. Runs at the top level, so later parts see its names. '' or the error. */
  window.__part = (code) => {
    failed = "";
    const had = new Set();
    if (scene) scene.traverse((q) => had.add(q));
    const stood = scene, eyed = camera && eye();
    shots = []; ops = 0; every = 1; parted = { had, flat: still() };
    const s = document.createElement("script"); s.textContent = plain(code); document.head.appendChild(s); s.remove();
    if (into !== scene) into = scene;
    let more = scene !== stood || (camera && !(eyed && camera.position.equals(eyed.p) && camera.quaternion.equals(eyed.q)));
    if (scene && !more) scene.traverse((q) => { if (!had.has(q)) more = true; });
    if (scene && camera && more) fit(); // here, so a picture drawn again is framed the same way
    return failed;
  };
  /** The same scene seen from elsewhere: walked round by `turn` degrees (to the right), from
   * `height` degrees above level (0 level, 88 straight down), `closer` times as near. Gives the
   * moments of the walk, or null when there is no 3D scene to walk round. */
  window.__turn = ({ turn = 0, height = null, closer = 1 }) => {
    if (!scene || !camera || !view) return null;
    scene.updateMatrixWorld(true);
    const { pts, all, scenery } = subject(), inside = view.fit === false || pts.length < 8 || all.containsPoint(camera.position);
    const mid = inside ? new THREE.Vector3(...view.look) : all.getCenter(new THREE.Vector3());
    const from = eye(), off = camera.position.clone().sub(mid), far = off.length() || view.size * 2;
    const az = Math.atan2(off.x, off.z), up = Math.asin(Math.min(1, Math.max(-1, off.y / far)));
    const want = height === null ? up : (Math.min(88, Math.max(-20, height)) * Math.PI) / 180;
    const stand = (t) => {
      const a = az + (turn * Math.PI * t) / 180, e = up + (want - up) * t;
      camera.position.set(mid.x + far * Math.cos(e) * Math.sin(a), mid.y + far * Math.sin(e), mid.z + far * Math.cos(e) * Math.cos(a));
      camera.lookAt(mid); camera.updateMatrixWorld(true);
      if (!inside) fit();
    };
    stand(1);
    if (closer !== 1) { const d = camera.getWorldDirection(new THREE.Vector3()), gone = camera.position.distanceTo(mid); camera.position.addScaledVector(d, gone * (1 - 1 / closer)); camera.updateMatrixWorld(true); }
    // A wall that stood behind the subject may now stand in front of it.
    const ray = new THREE.Raycaster(), b = new THREE.Box3();
    if (!inside) for (const q of scenery) {
      b.setFromObject(q);
      const hit = [mid, ...pts.filter((_, i) => i % Math.max(1, Math.floor(pts.length / 40)) === 0)].some((p) => {
        const d = p.clone().sub(camera.position), l = d.length();
        ray.set(camera.position, d.normalize()); ray.near = 0; ray.far = l * 0.98;
        return ray.intersectObject(q, false).length > 0;
      });
      if (hit && !b.isEmpty() && q.geometry && !flatUnder(b, all)) q.visible = false;
    }
    // A name whose part is now behind something is left out: its line would end on the wrong thing.
    const solids = []; scene.traverse((q) => { if (q.isMesh && q.visible && q.geometry) solids.push(q); });
    const seen = (it) => {
      const p = Array.isArray(it) ? it[1] : it && (it.at || it.point);
      if (!Array.isArray(p) || p.length < 3) return true;
      const d = new THREE.Vector3(...p).sub(camera.position), l = d.length();
      ray.set(camera.position, d.normalize()); ray.near = 0; ray.far = Math.max(0.01, l - view.size * 0.08);
      return !ray.intersectObjects(solids, false).some((h) => h.object.visible && !h.object.material.transparent);
    };
    // The names were placed for the old view: the same names, at the same parts, for this one.
    if (named) { c.save(); c.setTransform(1, 0, 0, 1, 0, 0); c.globalAlpha = 1; c.globalCompositeOperation = "source-over"; c.shadowBlur = 0; c.clearRect(0, 0, W, H); c.drawImage(named.under, 0, 0); c.restore(); turning = true; labels(named.list.filter(seen), named.k); turning = false; }
    const to = eye(), got = [];
    // The walk itself, a few moments of it, without the names.
    if (from.p.distanceTo(to.p) > 1e-4) {
      for (const t of [0.25, 0.5, 0.75]) { stand(t); got.push(quick(named ? named.under : flat)); }
      camera.position.copy(to.p); camera.quaternion.copy(to.q); camera.updateMatrixWorld(true);
    }
    shown = { scene, ...eye() };
    return got;
  };
  /** A floor, a rug, a table top under the subject: seen through from below only. */
  const flatUnder = (b, all) => b.max.y <= all.min.y + (all.max.y - all.min.y) * 0.1;
  window.__frame = () => compose(flat).toDataURL("image/png").slice(22);
})();
