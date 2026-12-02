// The race on the home page: the usual way (tabs piling up, searches changing, a sped-up clock)
// against one question to Pyxi. It plays only while on screen and loops; with animations off it
// shows the finished picture.

const QUERIES = [
  "which phone plan is cheaper",
  "phone plan 10gb vs 25gb",
  "how much data do i use a month",
  "brightwave plans compare",
  "is 10gb enough for a month",
  "brightwave cancel fee",
];
const SITES = ["Plans compared", "Best plans of 2026", "Forum: is 10 GB enough", "Brightwave help", "Data calculator", "Deals this week", "Reddit thread", "Plan review", "Help: my usage", "Price list", "Another forum", "Coupon site"];
const sleep = (ms) => new Promise((ok) => setTimeout(ok, ms));
const fmt = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

export function initRace(race, reduced) {
  const old = race.querySelector(".old"), neu = race.querySelector(".new");
  const tabs = old.querySelector("[data-tabs]"), query = old.querySelector("[data-query]"), results = old.querySelector("[data-results]");
  const cursor = old.querySelector("[data-cursor]"), count = old.querySelector("[data-count]"), still = old.querySelector("[data-still]");
  const [oldClock, newClock] = race.querySelectorAll("[data-clock]");
  const ask = neu.querySelector("[data-ask]"), card = neu.querySelector("[data-card]"), pick = neu.querySelector("[data-pick]"), done = neu.querySelector("[data-done]");
  const q = ask.querySelector(".q"), full = q.textContent;

  const addTab = (i) => {
    const t = document.createElement("span");
    t.className = "rtab";
    t.textContent = SITES[i % SITES.length];
    tabs.append(t);
    tabs.querySelectorAll(".rtab").forEach((x, k, all) => x.classList.toggle("on", k === all.length - 1));
    count.textContent = String(tabs.children.length);
  };
  const finished = () => {
    tabs.textContent = "";
    for (let i = 0; i < 12; i++) addTab(i);
    query.textContent = QUERIES.at(-1);
    oldClock.textContent = "7:40"; newClock.textContent = "0:06";
    race.classList.add("ended", "answered");
  };
  if (reduced) { finished(); return; }

  let visible = false, run = 0;
  new IntersectionObserver(([e]) => {
    visible = e.isIntersecting;
    if (visible && !race.dataset.running) loop();
  }, { threshold: .35 }).observe(race);

  async function loop() {
    race.dataset.running = "1";
    while (visible) await once(++run);
    delete race.dataset.running;
  }

  async function once(id) {
    race.classList.remove("ended", "answered", "asking");
    tabs.textContent = ""; addTab(0);
    query.textContent = QUERIES[0]; q.textContent = full;
    oldClock.textContent = newClock.textContent = "0:00";
    const t0 = performance.now();
    let qi = 0, ti = 1, typedAt = 0;
    // Pyxi's side, at real speed: the ask is said over 2.4 s, the answer lands at about 5 s
    const pyxi = (async () => {
      await sleep(500);
      race.classList.add("asking");
      for (let n = 0; n <= full.length; n++) { q.textContent = full.slice(0, n) + " ".repeat(0); q.dataset.rest = full.slice(n); await sleep(2400 / full.length); }
      await sleep(1700);
      race.classList.add("answered");
    })();
    // the usual way: 14 s of real time shown as 7 min 40 s
    while (performance.now() - t0 < 14000 && visible) {
      const el = (performance.now() - t0) / 1000;
      oldClock.textContent = fmt(el * (460 / 14));
      newClock.textContent = fmt(Math.min(6, el));
      if (el > ti * 1.1 && ti < 12) addTab(ti++);
      if (el > (qi + 1) * 2.3 && qi < QUERIES.length - 1) {
        query.textContent = QUERIES[++qi];
        results.classList.remove("shuffle"); void results.offsetWidth; results.classList.add("shuffle");
      }
      if (el - typedAt > .7) {
        typedAt = el;
        cursor.style.transform = `translate(${40 + Math.random() * 300}px, ${90 + Math.random() * 170}px)`;
      }
      await sleep(80);
    }
    await pyxi;
    race.classList.add("ended");
    await sleep(3200);
    return id;
  }
}
