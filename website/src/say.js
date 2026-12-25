// Pyxi's website: "Say it". One small script for every page. It brings the stylesheet and the
// font with it, so each page needs only this one line and Vite bundles the three together.
// Nothing here runs every frame: the typing is timers, and the clips are watched by an
// IntersectionObserver with one look per scroll frame, only while two clips share the screen.

import "@fontsource-variable/inter";
import "./say.css";
import "./spark.css";
import { savePick } from "./pick.js";
import { initRace, initSee } from "./alive.js";

// Animations play for every visitor by default: the site is its demos, and a still page shows
// none of them. A PC with animations turned off (Windows: Settings, Accessibility, Visual
// effects) gets a pill at the bottom of the page to turn them off here too; that choice is
// remembered on this device, and ?motion=0 does the same for one visit.
let off = false;
try {
  off = localStorage.getItem("pyxi-motion") === "0";
} catch {
  /* storage blocked: the choice just won't be remembered */
}
const prefersReduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
const asked = new URLSearchParams(location.search).get("motion");
const reduced = prefersReduced && (asked === "0" || (off && asked !== "1"));
const forceMotion = !reduced;
if (forceMotion) document.documentElement.classList.add("force-motion");
if (prefersReduced) {
  const pill = document.createElement("button");
  pill.type = "button";
  pill.className = "motion-pill";
  pill.innerHTML = reduced ? "Animations are off <b>Play them</b>" : "Animations on <b>Turn off</b>";
  pill.addEventListener("click", () => {
    let kept = true;
    try {
      if (reduced) localStorage.removeItem("pyxi-motion");
      else localStorage.setItem("pyxi-motion", "0");
    } catch {
      kept = false; // nothing to remember with: the address carries it for this visit
    }
    const url = new URL(location.href);
    url.searchParams.delete("motion");
    if (!kept || (reduced && asked === "0")) url.searchParams.set("motion", reduced ? "1" : "0");
    location.replace(url);
  });
  addEventListener("DOMContentLoaded", () => document.body.append(pill));
  if (document.readyState !== "loading") document.body.append(pill);
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// ---------------------------------------------------------------- the latest version
// Downloads always go to GitHub's latest release (a link that never changes), so the version and
// size shown are read from it too. The values baked in at build time (site.config.json) stay if
// it can't answer.
if (document.querySelector("[data-version], [data-size]")) {
  fetch("https://api.github.com/repos/marzukchowdhury/Pyxi/releases/latest")
    .then((r) => (r.ok ? r.json() : null))
    .then((rel) => {
      const asset = rel?.assets?.find((a) => a.name === "Pyxi-Setup.exe");
      if (!rel || !asset) return;
      const version = String(rel.tag_name || "").replace(/^v/, "");
      const size = `${Math.round(asset.size / 2 ** 20)} MB`;
      document.querySelectorAll("[data-version]").forEach((el) => (el.textContent = version));
      document.querySelectorAll("[data-size]").forEach((el) => (el.textContent = size));
    })
    .catch(() => {});
}

// ---------------------------------------------------------------- the menu, on a phone
const toggle = document.querySelector(".nav-toggle");
const menu = document.getElementById("menu");
if (toggle && menu) {
  const set = (open) => {
    menu.classList.toggle("open", open);
    toggle.setAttribute("aria-expanded", String(open));
  };
  toggle.addEventListener("click", () => set(!menu.classList.contains("open")));
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && menu.classList.contains("open")) {
      set(false);
      toggle.focus();
    }
  });
}

// ---------------------------------------------------------------- the voice bar types what is said
// data-asks holds the lines, split by "|". One line is typed once and stays. Several take turns.
// A .reply beside the bar (data-replies, "mode: text|mode: text") shows how Pyxi answers each.
for (const mic of document.querySelectorAll(".mic[data-asks]")) {
  const out = mic.querySelector(".typed");
  const asks = mic.dataset.asks.split("|");
  const reply = document.querySelector(mic.dataset.reply || "#none");
  const replies = reply ? reply.dataset.replies.split("|") : [];
  const showReply = (i) => {
    if (!reply) return;
    const [mode, text] = replies[i].split(": ");
    const tag = reply.querySelector(".mode");
    tag.textContent = mode;
    tag.className = "mode " + mode.toLowerCase();
    reply.querySelector("span:last-child").textContent = text;
    reply.classList.remove("off");
  };
  if (reduced) {
    out.textContent = asks[0];
    showReply(0);
    continue;
  }
  let visible = true;
  new IntersectionObserver(([e]) => (visible = e.isIntersecting)).observe(mic);
  (async () => {
    out.textContent = "";
    if (reply) reply.classList.add("off");
    await sleep(450);
    for (let i = 0; ; i = (i + 1) % asks.length) {
      while (!visible || document.hidden) await sleep(400);
      mic.classList.add("speaking");
      for (let n = 1; n <= asks[i].length; n++) {
        out.textContent = asks[i].slice(0, n);
        await sleep(28 + Math.random() * 26);
      }
      mic.classList.remove("speaking");
      showReply(i);
      if (asks.length === 1) return;
      await sleep(3400);
      if (reply) reply.classList.add("off");
      const keep = asks[i].startsWith("Hey Pyxi, ") && asks[(i + 1) % asks.length].startsWith("Hey Pyxi, ") ? 10 : 0;
      for (let n = asks[i].length; n >= keep; n -= 2) {
        out.textContent = asks[i].slice(0, n);
        await sleep(14);
      }
      await sleep(260);
    }
  })();
}

// ---------------------------------------------------------------- a section's line is said as you reach it
// The whole line is already in the page, so nothing moves: the unsaid part is only see-through.
if (!reduced && "IntersectionObserver" in window) {
  const say = async (el) => {
    const q = el.querySelector(".q");
    const text = q.textContent;
    const done = document.createElement("span");
    const rest = document.createElement("span");
    rest.className = "rest";
    rest.textContent = text;
    q.textContent = "";
    q.append(done, rest);
    q.setAttribute("aria-label", text);
    el.classList.add("speaking");
    for (let n = 1; n <= text.length; n++) {
      done.textContent = text.slice(0, n);
      rest.textContent = text.slice(n);
      await sleep(24);
    }
    el.classList.remove("speaking");
    q.textContent = text;
  };
  const seen = new IntersectionObserver(
    (entries) => {
      for (const e of entries) {
        if (!e.isIntersecting) continue;
        seen.unobserve(e.target);
        say(e.target);
      }
    },
    { threshold: 1, rootMargin: "0px 0px -12% 0px" },
  );
  document.querySelectorAll(".said[data-say]").forEach((el) => {
    // one already on screen when the page opens is just there
    if (el.getBoundingClientRect().top > innerHeight) seen.observe(el);
  });
}

// ---------------------------------------------------------------- clips: one plays at a time
// The one nearest the middle of the window plays and the rest hold their frame.
const loops = [...document.querySelectorAll("video[data-loop]")];
if (loops.length && "IntersectionObserver" in window) {
  const state = new WeakMap();
  let chosen = null;
  const play = (v) => v.paused && v.play().catch(() => {});
  const nearest = () => {
    const can = loops.filter((v) => state.get(v).seen && !state.get(v).stopped);
    if (chosen && can.includes(chosen)) return chosen;
    chosen = null;
    const mid = innerHeight / 2;
    let best = null;
    let gap = Infinity;
    for (const v of can) {
      const r = v.getBoundingClientRect();
      const d = Math.abs((r.top + r.bottom) / 2 - mid) + Math.abs((r.left + r.right) / 2 - innerWidth / 2) / 4;
      if (d < gap) [best, gap] = [v, d];
    }
    return best;
  };
  const settle = () => {
    const one = document.hidden ? null : nearest();
    for (const v of loops) {
      if (v === one) play(v);
      else if (!v.paused) v.pause();
    }
  };
  for (const video of loops) {
    const s = { seen: false, stopped: reduced };
    state.set(video, s);
    const button = video.parentElement.querySelector(".clip-toggle");
    if (!button) continue;
    const label = () => {
      button.setAttribute("aria-pressed", String(video.paused));
      button.setAttribute("aria-label", (video.paused ? "Play" : "Pause") + " this demo");
    };
    button.addEventListener("click", () => {
      s.stopped = !video.paused;
      chosen = video.paused ? video : null;
      if (video.paused) play(video);
      else video.pause();
      settle();
    });
    video.addEventListener("play", label);
    video.addEventListener("pause", label);
    label();
  }
  const watch = new IntersectionObserver(
    (entries) => {
      for (const e of entries) state.get(e.target).seen = e.isIntersecting;
      settle();
    },
    { threshold: 0.35 },
  );
  loops.forEach((v) => watch.observe(v));
  document.addEventListener("visibilitychange", settle);
  let looking = 0;
  addEventListener(
    "scroll",
    () => {
      looking ||= requestAnimationFrame(() => {
        looking = 0;
        if (loops.filter((v) => state.get(v).seen).length > 1) settle();
      });
    },
    { passive: true },
  );
}

// ---------------------------------------------------------------- the film, with sound, when they press play
const film = document.getElementById("film");
if (film) {
  const video = film.querySelector("video");
  const start = film.querySelector(".clip-play");
  start.addEventListener("click", () => {
    for (const v of loops) v.pause();
    start.hidden = true;
    video.controls = true;
    video.play().catch(() => {});
    video.focus({ preventScroll: true });
  });
  video.addEventListener("play", () => loops.forEach((v) => v.pause()));
}

// ---------------------------------------------------------------- the launch film, on the home page
// Its poster is grey, like the film's first minute, and the colour comes back around the firefly: where
// the pointer is, or over the cursor when there is none. Press play and the colour drains into the
// film's own first shot. Nothing of the film is fetched before that.
const stage = document.querySelector(".launch-stage");
if (stage) {
  const video = stage.querySelector("video");
  const end = stage.querySelector(".launch-end");
  const colour = stage.querySelector(".launch-colour");
  new IntersectionObserver(([e]) => stage.classList.toggle("seen", e.isIntersecting), { threshold: 0.5 }).observe(stage);
  stage.addEventListener("pointermove", (e) => {
    if (e.pointerType === "touch" || stage.classList.contains("playing")) return;
    const r = stage.getBoundingClientRect();
    stage.classList.add("near");
    colour.style.setProperty("--x", `${((e.clientX - r.left) / r.width) * 100}%`);
    colour.style.setProperty("--y", `${((e.clientY - r.top) / r.height) * 100}%`);
  });
  stage.addEventListener("pointerleave", () => {
    stage.classList.remove("near");
    colour.style.removeProperty("--x");
    colour.style.removeProperty("--y");
  });
  const rest = () => {
    video.controls = false;
    stage.classList.remove("starting", "playing");
  };
  stage.addEventListener("click", (e) => {
    if (e.target.closest("a") || stage.matches(".starting, .playing")) return;
    // once it has ended, only its buttons do anything
    if (stage.classList.contains("ended") && !e.target.closest(".launch-play")) return;
    stage.classList.remove("ended");
    stage.classList.add("starting");
    video.currentTime = 0;
    video.play().catch(rest); // it would not start: the button comes back
  });
  video.addEventListener("play", () => loops.forEach((v) => v.pause()));
  video.addEventListener("playing", () => {
    if (!stage.classList.contains("starting")) return;
    stage.classList.replace("starting", "playing");
    video.focus({ preventScroll: true });
  });
  // the player's own controls wait for a hand, so they don't cover the film's first line
  const hand = (e) => {
    if (e.type === "pointermove" && !e.movementX && !e.movementY) return;
    if (stage.classList.contains("playing")) video.controls = true;
  };
  for (const type of ["pointermove", "pointerdown", "keydown"]) stage.addEventListener(type, hand);
  // it ends where it began, in colour now
  video.addEventListener("ended", () => {
    if (document.fullscreenElement === video) document.exitFullscreen();
    else if (video.webkitDisplayingFullscreen) video.webkitExitFullscreen();
    rest();
    stage.classList.add("ended");
    stage.querySelector(".launch-go").hidden = true;
    end.hidden = false;
  });
}

// ---------------------------------------------------------------- a recording with Pyxi's voice
// It waits on its poster and plays, with sound and its own controls, only when they press play.
// While it plays the silent loops hold still, and when it ends the button comes back.
for (const box of document.querySelectorAll(".sound-clip")) {
  const video = box.querySelector("video");
  const start = box.querySelector(".clip-play");
  if (!video || !start) continue;
  start.addEventListener("click", () => {
    for (const v of loops) v.pause();
    start.hidden = true;
    video.controls = true;
    video.currentTime = 0;
    video.play().catch(() => {
      start.hidden = false; // it would not start: the button stays
    });
    video.focus({ preventScroll: true });
  });
  video.addEventListener("play", () => loops.forEach((v) => v.pause()));
  video.addEventListener("ended", () => {
    video.controls = false;
    video.load(); // back to the poster
    start.hidden = false;
  });
}

// ---------------------------------------------------------------- pricing: by the month or by the year
const sw = document.querySelector(".switch");
if (sw) {
  const buttons = [...sw.querySelectorAll("button")];
  const show = (period) => {
    for (const b of buttons) b.setAttribute("aria-pressed", String(b.dataset.period === period));
    for (const el of document.querySelectorAll("[data-month]")) el.textContent = el.dataset[period];
  };
  buttons.forEach((b) => b.addEventListener("click", () => show(b.dataset.period)));
  // The plan they press goes with them: it is kept in this browser only, and the app has it ready
  // when the trial ends (pick.js; /signed-in hands it over, and /account marks it).
  const yearly = () => sw.querySelector('[aria-pressed="true"]')?.dataset.period === "year";
  for (const plan of document.querySelectorAll(".plan[data-plan]")) {
    plan.querySelector("a.btn")?.addEventListener("click", () => savePick(plan.dataset.plan, yearly()));
  }
}

// ---------------------------------------------------------------- questions: ask in the bar, the list answers
const ask = document.getElementById("ask");
if (ask) {
  const items = [...document.querySelectorAll(".qa")];
  const groups = [...document.querySelectorAll(".qa-group")];
  const count = document.getElementById("count");
  const none = document.getElementById("none");
  const texts = new Map(items.map((d) => [d, d.textContent.toLowerCase()]));
  const filter = () => {
    const words = ask.value.toLowerCase().split(/\s+/).filter((w) => w.length > 1);
    let n = 0;
    for (const d of items) {
      const hit = words.every((w) => texts.get(d).includes(w));
      d.hidden = !hit;
      if (hit) n++;
    }
    for (const g of groups) g.hidden = !g.querySelector(".qa:not([hidden])");
    count.textContent = n === 1 ? "1 answer" : n + " answers";
    none.hidden = n > 0;
    if (words.length && n === 1) items.find((d) => !d.hidden).open = true;
  };
  ask.addEventListener("input", filter);
  ask.form.addEventListener("submit", (e) => {
    e.preventDefault();
    const first = items.find((d) => !d.hidden);
    if (first) {
      first.open = true;
      first.querySelector("summary").focus();
    }
  });
  document.querySelectorAll(".try button").forEach((b) =>
    b.addEventListener("click", () => {
      ask.value = b.textContent;
      filter();
      ask.focus();
    }),
  );
  // the bar shows the kind of thing to ask, typed, until they ask their own
  if (!reduced) {
    const lines = ask.dataset.asks.split("|");
    let on = true;
    ask.addEventListener("focus", () => ((on = false), (ask.placeholder = "Ask a question")));
    (async () => {
      for (let i = 0; on; i = (i + 1) % lines.length) {
        for (let n = 1; n <= lines[i].length && on; n++) {
          ask.placeholder = lines[i].slice(0, n);
          await sleep(42);
        }
        await sleep(2200);
        while (document.hidden && on) await sleep(500);
      }
    })();
  }
  filter();
}

// ---------------------------------------------------------------- legal pages: mark where you are in the list
const toc = document.querySelector(".toc");
if (toc && "IntersectionObserver" in window) {
  const links = new Map([...toc.querySelectorAll("a")].map((a) => [a.getAttribute("href").slice(1), a]));
  const spy = new IntersectionObserver(
    (entries) => {
      for (const e of entries) {
        if (!e.isIntersecting) continue;
        links.forEach((a) => a.classList.remove("on"));
        links.get(e.target.id)?.classList.add("on");
      }
    },
    { rootMargin: "0px 0px -70% 0px" },
  );
  links.forEach((_, id) => {
    const h = document.getElementById(id);
    if (h) spy.observe(h);
  });
}

// ---------------------------------------------------------------- the live 3D stage (the site's own, untouched)
// build3d.js is the light part: it fetches three.js and the models only when the stage is a screen
// away, plays only while the stage is on screen, and with reduced motion shows the model already built.
if (document.getElementById("b3")) {
  import("./build3d.js").then((m) => m.initBuild3D({ reduced })).catch((err) => {
    document.getElementById("b3").classList.add("is-no3d");
    console.warn("3D stage unavailable:", err);
  });
}

// ---------------------------------------------------------------- how many people press Download
// Only on the pages that load Vercel's counting script (site/build.py; the privacy policy, "This
// website", says what it counts). The queue holds a press that comes before the script has arrived.
if (document.querySelector('script[src="/_vercel/insights/script.js"]')) {
  window.va ??= (...a) => (window.vaq ??= []).push(a);
  document.addEventListener("click", (e) => {
    const a = e.target.closest?.("a[href$='.exe']");
    if (a) window.va("event", { name: "Download", data: { page: location.pathname } });
  });
}

// ---------------------------------------------------------------- the engine you scroll through
const spark = document.getElementById("spark");
if (spark) import("./spark.js").then((m) => m.initSpark(spark, { reduced })).catch((err) => console.warn("The engine scene is unavailable:", err));

// ---------------------------------------------------------------- lights off
// The head of each page has already put data-lights="off" on <html> if that was the choice (so there
// is no flash). This is the switch: it is remembered on this device, and the default is light.
const lamp = document.querySelector(".lights");
if (lamp) {
  const root = document.documentElement;
  const sync = () => lamp.setAttribute("aria-pressed", String(root.dataset.lights === "off"));
  lamp.addEventListener("click", () => {
    const off = root.dataset.lights !== "off";
    if (off) root.dataset.lights = "off";
    else delete root.dataset.lights;
    try {
      if (off) localStorage.setItem("pyxi-lights", "off");
      else localStorage.removeItem("pyxi-lights");
    } catch {
      /* it just won't be remembered */
    }
    sync();
  });
  sync();
}

// ---------------------------------------------------------------- hold Ctrl + Alt
// Pyxi's own gesture, on the site. Hold both for a moment and the voice bar drops from the top
// edge; let go and Pyxi answers with a line written for this page. A web page cannot hear, and the
// lines never pretend it did. Nothing is prevented: the keys do whatever they did before.
const LINES = {
  index: [
    "Shows: This page can't hear you. On your desktop, that hold is when I'd look at your screen and mark where to click.",
    "Tells: That is the whole gesture: hold both keys, ask, let go. In the app I answer out loud, beside the thing you asked about.",
    "Does: A website can't listen, so try me for real. The first 7 days are free, and no card is asked for.",
  ],
  features: [
    "Shows: On this page I'd point you at the 3D stage. Pick a question there, then drag the model to turn it.",
    "Tells: I can't hear you from a web page. In the app, that hold is how every clip on this page began.",
    "Does: Had that been a job, I'd hand it to a teammate, and an Allow card would wait for you before anything was sent.",
  ],
  team: [
    "Tells: You don't have to pick a teammate. Say the job to me and I work out who should take it.",
    "Shows: On this page I'd point you at \"What it reads\" on each row. It says exactly what that teammate looks at.",
    "Does: Next time try a name, as in \"Scout, is this cheaper anywhere?\" This page can't hear it. The app can.",
  ],
  pricing: [
    "Tells: If you were asking how much: free for 7 days with no card, then from $9 a month.",
    "Tells: Every plan answers, points, speaks in Google's voices and has the teammates. Pro and Max add 3D models, routines and integrations beyond Google.",
    "Tells: And if you change your mind, ask within 14 days of a charge and that charge is refunded.",
  ],
  faq: [
    "Shows: A web page can't hear a question. Type a word in the bar at the top and the list sorts itself.",
    "Tells: The one asked first: no, I don't watch your screen all the time. I look only when you talk or type to me.",
    "Tells: To stop me in the app, say \"Stop\", move the mouse, or press Esc.",
  ],
  download: [
    "Shows: On this page I'd mark the Download button, then walk you through the six steps under it.",
    "Tells: If Windows shows a blue box, choose More info, then Run anyway. Step 2 has the pictures.",
    "Tells: You just did step 6. Once Pyxi is installed, that same hold is how you ask.",
  ],
  privacy: [
    "Tells: This page heard nothing. A website can't listen, and this one only counts visits, with no cookies and nothing that says who you are.",
    "Tells: In the app I look at your screen only when you talk or type to me, and passwords are blacked out first.",
    "Shows: The part most people come for is the table under \"What leaves your computer\".",
  ],
  terms: [
    "Tells: The short of it: I act only after you press Allow, and I never type passwords or pay for anything.",
    "Tells: Refunds: ask within 14 days of a charge. Cancelling: any time, from Settings in the app.",
    "Tells: And one to remember: AI can be wrong. Check anything important.",
  ],
  404: [
    "Shows: I'd point you home. The black button does that.",
    "Tells: I can't find that page either. The link may be old, or mistyped.",
  ],
};
{
  const lines = LINES[document.body.dataset.page] || LINES.index;
  let bar = null;
  let state = "idle"; // idle, arming (keys down, waiting a moment), listening, answered
  let arm = 0;
  let away = 0;
  let turn = 0;
  try {
    turn = Number(sessionStorage.getItem("pyxi-turn")) || 0;
  } catch {
    /* each page starts from its first line */
  }
  const make = () => {
    bar = document.createElement("div");
    bar.className = "heard";
    bar.setAttribute("role", "status");
    bar.setAttribute("aria-live", "polite");
    const fly = document.querySelector(".logo .fly");
    bar.innerHTML =
      '<span class="wave" aria-hidden="true"><i></i><i></i><i></i><i></i><i></i></span>' +
      (fly ? fly.outerHTML : "") +
      '<p class="heard-line"><b class="mode" hidden></b><span></span></p>' +
      '<span class="heard-keys" aria-hidden="true"><kbd>Ctrl</kbd><kbd>Alt</kbd></span>';
    document.body.append(bar);
    void bar.offsetWidth; // so its first appearance slides too
  };
  const hide = () => {
    clearTimeout(arm);
    clearTimeout(away);
    state = "idle";
    bar?.classList.remove("on", "speaking");
    document.documentElement.classList.remove("hearing");
  };
  const listen = () => {
    if (!bar) make();
    state = "listening";
    clearTimeout(away);
    bar.classList.remove("answered");
    bar.classList.add("on");
    document.documentElement.classList.add("hearing");
    if (!reduced) bar.classList.add("speaking");
    bar.querySelector(".mode").hidden = true;
    bar.querySelector(".heard-line span").textContent = "This is where you'd talk. Let go when you're done.";
  };
  const answer = () => {
    state = "answered";
    const line = lines[turn % lines.length];
    turn++;
    try {
      sessionStorage.setItem("pyxi-turn", String(turn));
    } catch {
      /* fine */
    }
    const cut = line.indexOf(": ");
    const tag = bar.querySelector(".mode");
    tag.textContent = line.slice(0, cut);
    tag.className = "mode " + line.slice(0, cut).toLowerCase();
    tag.hidden = false;
    bar.querySelector(".heard-line span").textContent = line.slice(cut + 2);
    bar.classList.remove("speaking");
    bar.classList.add("answered");
    away = setTimeout(hide, 7000);
  };
  const typing = () => {
    const el = document.activeElement;
    return !!el && (el.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName));
  };
  addEventListener("keydown", (e) => {
    if (e.key === "Escape") return hide();
    const both = e.ctrlKey && e.altKey && !e.metaKey && !e.shiftKey && !e.getModifierState("AltGraph");
    const modifier = e.key === "Control" || e.key === "Alt";
    // AltGr, a real shortcut (Ctrl + Alt + a letter), or typing in a field: not this gesture
    if (!both || !modifier || typing()) {
      if (state === "arming" || state === "listening") hide();
      return;
    }
    if (state === "arming" || state === "listening") return; // the keys repeat while held
    clearTimeout(away);
    state = "arming";
    arm = setTimeout(listen, 260);
  });
  addEventListener("keyup", (e) => {
    if (e.key !== "Control" && e.key !== "Alt") return;
    if (state === "listening") answer();
    else if (state === "arming") hide();
  });
  addEventListener("blur", () => state !== "answered" && hide()); // they switched window with the keys down
}

// ---------------------------------------------------------------- the firefly marks things
// Only with a mouse, and only with motion on. The pointer's place is written once a frame at most,
// as one transform; the ring is measured and drawn when the pointer comes to rest on a target, and
// taken away when it leaves. Nothing here reads layout while the pointer moves, and nothing runs
// while it is still.
const MARKS = ".btn:not(.clip-play), .nav nav a.get, .plan, .plans-mini .tile, .mate, .clip, .mini, .dl, .b3-tabs button";
const ringOf = (el) => (el.matches(".mate") ? el.querySelector("h3 .say") : el.matches(".mini") ? el.querySelector("b") : el);
if (!reduced && matchMedia("(hover: hover) and (pointer: fine)").matches) {
  const logoFly = document.querySelector(".logo .fly svg");
  const fly = document.createElement("div");
  fly.className = "pfly";
  fly.setAttribute("aria-hidden", "true");
  if (logoFly) fly.append(logoFly.cloneNode(true));
  const NS = "http://www.w3.org/2000/svg";
  const ring = document.createElementNS(NS, "svg");
  ring.setAttribute("class", "ring");
  ring.setAttribute("aria-hidden", "true");
  const path = document.createElementNS(NS, "path");
  path.setAttribute("pathLength", "1");
  ring.append(path);
  document.body.append(ring, fly);

  let x = 0;
  let y = 0;
  let frame = 0;
  const place = () => {
    frame = 0;
    fly.style.transform = `translate3d(${x + 14}px, ${y + 12}px, 0)`;
  };
  addEventListener(
    "pointermove",
    (e) => {
      if (e.pointerType !== "mouse") return;
      x = e.clientX;
      y = e.clientY;
      fly.classList.add("on");
      frame ||= requestAnimationFrame(place);
    },
    { passive: true },
  );
  document.documentElement.addEventListener("pointerleave", () => fly.classList.remove("on"));

  /** A loop drawn by hand: round a small thing, a soft-cornered box round a big one. It starts
      at the top left, goes round, and runs a little past where it began. */
  const loop = (w, h) => {
    const f = (n) => n.toFixed(1);
    if (w < 240 && h < 110) {
      const rx = w / 2;
      const ry = h / 2;
      const k = 0.5523;
      return (
        `M ${f(rx * 0.55)} ${f(ry * 0.08)} ` +
        `C ${f(rx * 1.3)} ${f(-ry * 0.12)}, ${f(w + 3)} ${f(ry * (1 - k))}, ${f(w + 1)} ${f(ry + 1)} ` +
        `C ${f(w - 1)} ${f(ry + ry * k + 2)}, ${f(rx + rx * k)} ${f(h + 2)}, ${f(rx - 2)} ${f(h + 1)} ` +
        `C ${f(rx - rx * k)} ${f(h)}, ${f(-2)} ${f(ry + ry * k)}, ${f(-1)} ${f(ry - 1)} ` +
        `C ${f(0)} ${f(ry * (1 - k) - 1)}, ${f(rx * 0.5)} ${f(-3)}, ${f(rx * 1.25)} ${f(ry * 0.16)}`
      );
    }
    const r = Math.min(34, w / 4, h / 4);
    return (
      `M ${f(r + 6)} 2 L ${f(w - r)} -1 Q ${f(w + 1)} 0, ${f(w)} ${f(r)} ` +
      `L ${f(w + 2)} ${f(h - r)} Q ${f(w + 1)} ${f(h + 1)}, ${f(w - r)} ${f(h)} ` +
      `L ${f(r)} ${f(h + 2)} Q -1 ${f(h + 1)}, 0 ${f(h - r)} ` +
      `L -2 ${f(r + 2)} Q -1 -1, ${f(r + 2)} -2 L ${f(Math.min(w - r, r + 70))} 3`
    );
  };
  let over = null;
  let rest = 0;
  const unmark = () => {
    clearTimeout(rest);
    over = null;
    ring.classList.remove("on");
  };
  const mark = (target) => {
    const el = ringOf(target);
    if (!el) return;
    const b = el.getBoundingClientRect();
    if (!b.width) return;
    const pad = b.width < 240 && b.height < 110 ? 9 : 7;
    const w = b.width + pad * 2;
    const h = b.height + pad * 2;
    ring.setAttribute("width", w);
    ring.setAttribute("height", h);
    ring.style.transform = `translate(${(b.left + scrollX - pad).toFixed(1)}px, ${(b.top + scrollY - pad).toFixed(1)}px)`;
    path.setAttribute("d", loop(w, h));
    ring.classList.remove("on");
    void ring.getBoundingClientRect(); // start the drawing again from nothing
    ring.classList.add("on");
  };
  document.addEventListener("pointerover", (e) => {
    if (e.pointerType !== "mouse") return;
    const target = e.target.closest?.(MARKS);
    if (target === over) return;
    unmark();
    if (!target) return;
    over = target;
    rest = setTimeout(() => over === target && mark(target), 160); // it has come to rest here
  });
  document.documentElement.addEventListener("pointerleave", unmark);
  addEventListener("resize", unmark);
}

// ---------------------------------------------------------------- team: one scene plays at a time
// Each teammate's entry has a small scene. At rest it shows its finished state. The entry nearest
// the middle of the window gets .playing (its line is "said", then the scene answers), and a timer
// starts it again every few seconds. No scene animates off screen, and none with reduced motion.
const mates = [...document.querySelectorAll(".mate")].filter((m) => m.querySelector(".scene"));
if (mates.length && !reduced && "IntersectionObserver" in window) {
  const seen = new Set();
  let now = null;
  let again = 0;
  let looking = 0;
  const start = (m) => {
    m.classList.remove("playing");
    void m.offsetWidth; // from the beginning
    m.classList.add("playing");
  };
  const choose = () => {
    looking = 0;
    let best = null;
    let gap = Infinity;
    if (!document.hidden)
      for (const m of seen) {
        const r = m.querySelector(".scene").getBoundingClientRect();
        const d = Math.abs((r.top + r.bottom) / 2 - innerHeight / 2);
        if (d < gap) [best, gap] = [m, d];
      }
    if (best === now) return;
    now?.classList.remove("playing");
    clearInterval(again);
    now = best;
    if (now) {
      start(now);
      again = setInterval(() => start(now), 7200);
    }
  };
  const watch = new IntersectionObserver(
    (entries) => {
      for (const e of entries) (e.isIntersecting ? seen.add(e.target) : seen.delete(e.target));
      choose();
    },
    { rootMargin: "-18% 0px -18% 0px" },
  );
  mates.forEach((m) => watch.observe(m));
  addEventListener("scroll", () => seen.size && (looking ||= requestAnimationFrame(choose)), { passive: true });
  document.addEventListener("visibilitychange", choose);
}

// ---------------------------------------------------------------- home: the anatomy of a reply
// Six steps on one small desktop, each showing a piece of Pyxi's real interface. It plays through
// once when it is first on screen (timers), and after that the visitor steps through it. The Allow
// card's buttons are real buttons: Allow turns the setting on, Don't leaves it alone.
const ua = document.getElementById("ua");
if (ua) {
  const text = ua.querySelector(".ua-notch-text");
  const buttons = [...ua.querySelectorAll(".ua-steps button")];
  const chip = ua.querySelector(".ua-chip span");
  const head = ua.querySelector(".ua-tray-head span");
  const NOTCH = ["Listening", "Looking at Lumen", "Speaking: \u201cTurn this on.\u201d", "Speaking: \u201cThree things on this page.\u201d", "Waiting for your OK", "Ready"];
  let auto = 0;
  let later = 0;
  const show = (n) => {
    clearTimeout(later);
    ua.dataset.step = String(n);
    ua.classList.remove("answered", "done");
    buttons.forEach((b) => b.setAttribute("aria-pressed", String(Number(b.dataset.step) === n)));
    text.textContent = NOTCH[n - 1];
    if (n !== 5 && n !== 6) ua.classList.remove("allowed");
    if (n === 6) {
      head.textContent = "Working in the background \u00b7 1";
      chip.innerHTML = "<b>Scout</b> Finding coffee near you<small>step 3</small>";
      later = setTimeout(() => {
        ua.classList.add("done");
        head.textContent = "Background tasks";
        chip.innerHTML = "<b>Scout</b> Finding coffee near you<small>Found three places open now</small>";
      }, 2600);
    }
  };
  const stop = () => {
    clearInterval(auto);
    auto = 0;
  };
  buttons.forEach((b) =>
    b.addEventListener("click", () => {
      stop();
      show(Number(b.dataset.step));
      // the Allow card is the next thing to press: put the keyboard on it
      if (b.dataset.step === "5") setTimeout(() => ua.querySelector(".ua-req .yes").focus({ preventScroll: true }), 380);
    }),
  );
  ua.querySelectorAll("[data-answer]").forEach((b) =>
    b.addEventListener("click", () => {
      stop();
      const yes = b.dataset.answer !== "no";
      ua.classList.add("answered");
      ua.classList.toggle("allowed", yes);
      text.textContent = yes ? "Done. Private profile is on." : "OK. Nothing was changed.";
      buttons[4].focus({ preventScroll: true }); // the card has gone: keep the keyboard somewhere sensible
    }),
  );
  if (reduced) show(3);
  else if ("IntersectionObserver" in window) {
    let played = false;
    new IntersectionObserver(
      ([e]) => {
        ua.classList.toggle("live", e.isIntersecting);
        if (!e.isIntersecting) return stop();
        if (played) return;
        played = true;
        let n = 1;
        auto = setInterval(() => {
          if (n >= 6) return stop();
          show(++n);
        }, 3400);
      },
      { threshold: 0.45 },
    ).observe(ua.querySelector(".ua-stage"));
  }
}

// ---------------------------------------------------------------- home: ask it yourself
// A scripted demo, and it says so. It knows the few asks below, for three made-up screens. What is
// typed is compared with their keywords, here in the page: nothing is sent anywhere. An ask it does
// not know gets an honest answer and the ones it does know.
const ty = document.getElementById("try");
if (ty) {
  const ASKS = [
    { screen: "settings", line: "How do I make my profile private?", keys: ["private", "profile", "hide", "who can see", "only people"], mode: "Shows", state: "is-ring", notch: "Speaking: \u201cTurn this on.\u201d", say: "A ring on the switch to press, and the step beside it. I wait for your click, then mark the next one." },
    { screen: "settings", line: "What does this page do?", keys: ["what", "page", "explain", "settings", "mean", "do"], mode: "Tells", state: "is-card", notch: "Speaking: \u201cThree things on this page.\u201d", say: "A card beside the page, each point numbered to the line it is about.", card: ["Privacy, in short", "Private: only people you approve see your posts", "The green dot tells others you are online", "Search engines can list your profile"] },
    { screen: "sheet", line: "Add a totals row.", keys: ["total", "sum", "add up", "add a row", "totals"], mode: "Does", state: "asking", notch: "Waiting for your OK", say: "That changes your sheet, so Ledger asks first. Press Allow or Don't on the card." },
    { screen: "sheet", line: "Which region sold the most?", keys: ["which", "most", "best", "highest", "region", "top", "biggest"], mode: "Tells", state: "is-card", notch: "Speaking: \u201cWest, with 3,120.\u201d", say: "Added up from the cells, not guessed, and pinned beside the sheet.", card: ["Sales by region", "West sold the most: 3,120", "South sold the least: 960", "All four together: 8,230"] },
    { screen: "article", line: "What's this post about?", keys: ["about", "post", "summar", "what", "gist", "read", "explain", "short"], mode: "Tells", state: "is-card", notch: "Speaking: \u201cA lantern walk, this Saturday.\u201d", say: "The gist in three points, each tied to the words it came from.", card: ["The lantern walk", "Free, this Saturday from 7 pm", "Park in the lot on Mill Road", "Rain moves it to Sunday"] },
  ];
  const STATES = ["is-ring", "is-card", "asking", "is-total", "is-on", "is-wave"];
  const input = ty.querySelector("#ty-ask");
  const chips = ty.querySelector(".ty-chips");
  const reply = ty.querySelector(".ty-reply");
  const tag = reply.querySelector(".mode");
  const notch = ty.querySelector(".ua-notch-text");
  const card = ty.querySelector(".ty-card");
  const tabs = [...ty.querySelectorAll(".ty-screens button")];
  let pending = 0;

  const say = (mode, text) => {
    tag.hidden = !mode;
    if (mode) {
      tag.textContent = mode;
      tag.className = "mode " + mode.toLowerCase();
    }
    reply.querySelector("span").textContent = text;
  };
  const clear = () => {
    clearTimeout(pending);
    ty.classList.remove(...STATES);
    notch.textContent = "Ready";
  };
  const screen = (name, quiet) => {
    clear();
    ty.dataset.screen = name;
    tabs.forEach((t) => t.setAttribute("aria-pressed", String(t.dataset.screen === name)));
    chips.replaceChildren(
      ...ASKS.filter((a) => a.screen === name).map((a) => {
        const b = document.createElement("button");
        b.type = "button";
        b.textContent = "\u201c" + a.line + "\u201d";
        b.addEventListener("click", () => {
          input.value = a.line;
          answer(a);
        });
        return b;
      }),
    );
    if (!quiet) say("", "Now ask about it. Or press one of the lines above.");
  };
  let hands = false; // somebody has taken over: from then on it only does what they ask
  const answer = (a) => {
    if (a.screen !== ty.dataset.screen) screen(a.screen, true);
    clear();
    // a moment of "Looking", as in the app, then the answer lands on the screen
    notch.textContent = "Looking at your screen";
    say("", "\u2026");
    pending = setTimeout(
      () => {
        if (a.card) {
          card.querySelector(".ua-card-title").textContent = a.card[0];
          card.querySelectorAll("p span").forEach((s, i) => (s.textContent = a.card[i + 1]));
        }
        ty.classList.add(a.state);
        notch.textContent = a.notch;
        say(a.mode, a.say);
        if (a.state === "asking" && hands) ty.querySelector(".ty-req .yes").focus({ preventScroll: true });
      },
      reduced ? 0 : 650,
    );
  };
  /** The nearest ask it knows: most keywords found, this screen's asks first. None found: null. */
  const match = (text) => {
    const t = " " + text.toLowerCase().replace(/[^a-z0-9' ]+/g, " ") + " ";
    let best = null;
    let top = 0;
    for (const a of ASKS) {
      // a keyword counts at the start of a word ("summar" finds "summary"); a longer one counts double
      let score = a.keys.reduce((n, k) => n + (t.includes(" " + k) ? (k.length > 4 ? 2 : 1) : 0), 0);
      if (score < 2) continue; // one small word in common is not an ask it knows
      if (a.screen === ty.dataset.screen) score += 1.5;
      if (score > top) [best, top] = [a, score];
    }
    return best;
  };
  ty.querySelector(".ty-bar").addEventListener("submit", (e) => {
    e.preventDefault();
    const text = input.value.trim();
    if (!text) return say("", "Type an ask, or press one of the lines above.");
    const a = match(text);
    if (a) return answer(a);
    clear();
    say("", "I only know a few asks in this demo, and that was not one of them. Try one of the lines above. On your own screen I'd have a real look.");
  });
  tabs.forEach((t) => t.addEventListener("click", () => screen(t.dataset.screen)));
  ty.querySelectorAll(".ty-req [data-answer]").forEach((b) =>
    b.addEventListener("click", () => {
      const yes = b.dataset.answer === "allow";
      ty.classList.remove("asking");
      if (yes) ty.classList.add("is-total");
      notch.textContent = yes ? "Ledger finished" : "OK. Nothing was changed.";
      say("Does", yes ? "Done. Row 6 holds real formulas, =SUM(B2:B5) and =SUM(C2:C5), not pasted numbers." : "Nothing was changed. That is all Don't ever does.");
      input.focus({ preventScroll: true });
    }),
  );
  // the ring is something to click, as in the app: clicking the switch finishes the step
  ty.querySelector(".s1 .ua-switch").addEventListener("click", () => {
    if (!ty.classList.contains("is-ring")) return;
    ty.classList.remove("is-ring");
    ty.classList.add("is-on");
    notch.textContent = "Speaking: \u201cThat's it. You're private now.\u201d";
    say("Shows", "You did it yourself, so you know the way next time.");
  });
  if ("IntersectionObserver" in window) new IntersectionObserver(([e]) => ty.classList.toggle("live", e.isIntersecting)).observe(ty.querySelector(".ty-stage"));
  screen("settings", true);

  // Left alone, it shows itself off: one ask after another, typed in the bar and answered on the
  // screen, while it is in view. The first touch, key or focus inside it stops that for good.
  if (!reduced && "IntersectionObserver" in window) {
    const live = reply.getAttribute("aria-live");
    reply.setAttribute("aria-live", "off"); // nobody asked, so nothing is read out
    let shown = false;
    new IntersectionObserver(([e]) => (shown = e.isIntersecting), { threshold: 0.4 }).observe(ty.querySelector(".ty-stage"));
    const mine = () => {
      if (hands) return;
      hands = true;
      input.value = "";
      input.classList.remove("typing");
      reply.setAttribute("aria-live", live);
    };
    ["pointerdown", "keydown", "focusin"].forEach((k) => ty.addEventListener(k, mine, true));
    const rest = (ms) => new Promise((r) => setTimeout(r, ms));
    const turn = async (a) => {
      while (!hands && (!shown || document.hidden)) await rest(300);
      if (hands) return;
      screen(a.screen, true);
      say("", "Listening\u2026");
      input.classList.add("typing");
      for (let i = 1; i <= a.line.length && !hands; i++) {
        input.value = a.line.slice(0, i);
        await rest(38);
      }
      await rest(350);
      if (hands) return;
      answer(a);
      await rest(a.card ? 5600 : 4300);
      if (hands || a.state !== "asking") return;
      // the card is pressed, as you would press it
      const yes = ty.querySelector(".ty-req .yes");
      yes.classList.add("press");
      await rest(420);
      yes.classList.remove("press");
      if (hands) return;
      ty.classList.remove("asking");
      ty.classList.add("is-total");
      notch.textContent = "Ledger finished";
      say("Does", "Done. Row 6 holds real formulas, not pasted numbers.");
      await rest(3600);
    };
    (async () => {
      await rest(700);
      for (let i = 0; !hands; i++) await turn(ASKS[[0, 4, 2, 3][i % 4]]);
    })();
  }
}

// ---------------------------------------------------------------- the race (home): the usual way against one question
document.querySelectorAll("[data-race]").forEach((r) => initRace(r, reduced));

// ---------------------------------------------------------------- say this, see that (home)
document.querySelectorAll("[data-see]").forEach((s) => initSee(s, reduced));
