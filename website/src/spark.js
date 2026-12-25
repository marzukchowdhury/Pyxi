/**
 * "Be the spark": the engine scene from Pyxi's film, driven by the scroll bar. The section is
 * several screens tall and its picture stays put while you scroll through it: scrolling carries the
 * firefly from the page, round the engine and in at the plug. From the spark on, the engine runs by
 * itself and can be turned. Scrolling back up runs the whole thing backwards.
 *
 * This is the light part. It fetches three.js and the scene (spark/scene.js) when the section is
 * about two screens away, and draws only while the section is on screen. No WebGL 2, animations
 * off, or the scene fails to load: the section is one still picture with its lines beside it.
 */
const clamp = (x, a = 0, b = 1) => Math.max(a, Math.min(b, x));

export function initSpark(el, { reduced = false } = {}) {
  const pin = el.querySelector(".spark-pin");
  const canvas = el.querySelector("canvas");
  const flash = el.querySelector(".spark-flash");
  const lines = [...el.querySelectorAll("[data-at]")];
  const gl = !reduced && document.createElement("canvas").getContext("webgl2");
  if (!gl) return;
  gl.getExtension("WEBGL_lose_context")?.loseContext(); // that one was only to ask
  el.classList.add("is-tall");

  let scene = null;
  let keys = []; // [how far through the section, the scene's second]
  let t = 0;
  let free = false; // past the spark: time runs by itself
  let near = false;
  let raf = 0;
  let last = 0;
  let shown = null;
  let yaw = 0, pitch = 0, vy = 0;
  let mx = 0, my = 0, tx = 0, ty = 0;

  // ---- how sharp the picture is: it starts at what the screen can show, and steps down if the PC is slow
  const phone = matchMedia("(max-width: 760px)");
  let sharp = Math.min(devicePixelRatio || 1, phone.matches ? 1.5 : 1.25);
  let slow = 0, fast = 0;
  const fit = () => {
    const w = pin.clientWidth, h = pin.clientHeight;
    if (!scene || !w || !h) return;
    const most = Math.sqrt(2.6e6 / (w * h)); // never more than about 2.6 million pixels
    // room for the words: beside the engine on a wide screen, above it on a narrow one
    const wide = w > 900 && w > h;
    scene.fit(w, h, { sharp: Math.min(sharp, most), x: wide ? 0.17 : 0, y: wide ? 0 : 0.13 });
    flash.style.setProperty("--x", wide ? "67%" : "50%");
    flash.style.setProperty("--y", wide ? "46%" : "59%");
  };
  const pace = (ms) => {
    if (ms > 200) return; // the tab was away
    slow = ms > 27 ? slow + 1 : Math.max(0, slow - 0.5);
    if (slow > 24 && sharp > 0.5) {
      sharp = Math.max(0.5, sharp * 0.78);
      slow = 0;
      fit();
    }
  };

  const progress = () => {
    const r = el.getBoundingClientRect();
    return -r.top / Math.max(1, r.height - pin.clientHeight); // below 0 while it is still arriving
  };
  const wanted = (p) => {
    if (p <= 0) return Math.max(0.2, keys[0][1] + p * 6);
    let i = 0;
    while (i < keys.length - 2 && p > keys[i + 1][0]) i++;
    const [a, ta] = keys[i], [b, tb] = keys[i + 1];
    return ta + (tb - ta) * clamp((p - a) / (b - a));
  };

  const say = () => {
    const { T } = scene;
    const from = { ask: 0, say0: T.say0, say1: T.say1 - 0.2, say2: T.say2 - 0.1, say3: T.say3 - 0.1, dark: T.bang - 0.75, end: T.bang + 1.5 };
    const now = Object.keys(from).filter((k) => t >= from[k]).pop();
    if (now === shown) return;
    shown = now;
    lines.forEach((l) => l.classList.toggle("on", l.dataset.at === now));
    el.classList.toggle("is-running", now === "end");
  };

  const tick = (ms) => {
    raf = 0;
    if (!near || document.hidden) return;
    const step = last ? ms - last : 16;
    const dt = Math.min(0.05, step / 1000);
    last = ms;
    pace(step);
    const p = progress(), B = scene.T.bang, edge = keys[keys.length - 1][0];
    // a jump straight to the end catches up first, so the spark is a second away, not the whole story
    if (!free && p >= edge && t > keys[keys.length - 1][1] - 0.3) free = true;
    else if (free && p < edge - 0.04) {
      free = false;
      t = Math.min(t, B + 2.6); // back to where the fire was, then on down
    }
    if (free) t += dt;
    else {
      const gap = wanted(p) - t; // follow the scroll smoothly, however it arrives
      t += gap * (1 - Math.exp(-dt * 9));
    }
    mx += (tx - mx) * (1 - Math.exp(-dt * 5));
    my += (ty - my) * (1 - Math.exp(-dt * 5));
    if (!held) {
      yaw += vy * dt;
      vy *= Math.exp(-dt * 2.6);
      const home = t < B ? 1 - Math.exp(-dt * 3) : 0; // it faces front again for the way back
      yaw -= yaw * home;
      pitch -= pitch * (home || 1 - Math.exp(-dt * 0.8));
    }
    const seen = scene.draw(t, { now: ms / 1000, yaw, pitch, mx, my });
    flash.style.opacity = seen.flash.toFixed(3);
    say();
    raf = requestAnimationFrame(tick);
  };
  const wake = () => {
    if (!scene || !near || raf || document.hidden) return;
    last = 0;
    raf = requestAnimationFrame(tick);
  };

  // ---- the mouse leads the light, and a drag turns the engine (a finger still scrolls the page)
  let held = null;
  pin.addEventListener("pointermove", (e) => {
    const r = pin.getBoundingClientRect();
    if (e.pointerType === "mouse") {
      tx = ((e.clientX - r.left) / r.width) * 2 - 1;
      ty = ((e.clientY - r.top) / r.height) * 2 - 1;
    }
    if (!held) return;
    const dx = e.clientX - held.x, dy = e.clientY - held.y, dt = Math.max(8, e.timeStamp - held.at);
    yaw -= dx * 0.006;
    pitch = clamp(pitch + dy * 0.003, -0.15, 0.8);
    vy = (-dx * 0.006 * 1000) / dt;
    held = { x: e.clientX, y: e.clientY, at: e.timeStamp };
    el.classList.add("is-turned");
  });
  canvas.addEventListener("pointerdown", (e) => {
    if (e.button || !free) return;
    held = { x: e.clientX, y: e.clientY, at: e.timeStamp };
    vy = 0;
    canvas.setPointerCapture(e.pointerId);
  });
  const drop = () => (held = null);
  canvas.addEventListener("pointerup", drop);
  canvas.addEventListener("pointercancel", drop);
  pin.addEventListener("pointerleave", () => (tx = ty = 0));
  canvas.addEventListener("webglcontextlost", () => still(new Error("the graphics context was lost")));

  /** Give up on the live scene: the still picture and the lines, at their ordinary height. */
  function still(err) {
    near = false;
    scene = null;
    el.classList.remove("is-tall", "is-live", "is-running");
    console.warn("The engine scene is unavailable:", err);
  }

  async function boot() {
    try {
      const { createSpark } = await import("./spark/scene.js");
      scene = await createSpark(canvas, { small: phone.matches });
      const { T } = scene;
      keys = [[0, 1.6], [0.2, T.heard], [0.44, T.up], [0.58, T.say2 + 0.1], [0.7, T.say3 + 0.05], [0.82, T.bang - 0.85]];
      t = wanted(Math.min(progress(), 0.82));
      fit();
      new ResizeObserver(fit).observe(pin);
      say();
      el.classList.add("is-live");
      wake();
    } catch (err) {
      still(err);
    }
  }
  new IntersectionObserver((seen, o) => {
    if (!seen.some((e) => e.isIntersecting)) return;
    o.disconnect();
    const idle = () => (window.requestIdleCallback ?? setTimeout)(boot, { timeout: 1200 });
    if (document.readyState === "complete") idle();
    else addEventListener("load", idle, { once: true });
  }, { rootMargin: "1800px 0px" }).observe(el);
  new IntersectionObserver((seen) => {
    near = seen[seen.length - 1].isIntersecting;
    wake();
  }).observe(pin);
  document.addEventListener("visibilitychange", wake);
}
