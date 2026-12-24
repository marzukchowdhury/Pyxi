import { describe, expect, it } from "vitest";
import { arc, aside, DARK, DAWN, dimFor, flightMs, flyHome, flyRadius, flyTarget, lampRow, lampWords, lightsFor, namePlan, nameReveal, nameSize, NEEDS_BACKING, ownFirefly, PER_LAMP, POINTING, type Seen, stagePlace, telling, unitDelays } from "./lights";
import { begin, reduce, STEPS, T, tidyName, type Tour, type TourEvent } from "./machine";

const run = (t: Tour, ...events: TourEvent[]) => events.reduce(reduce, t);
const wait = (ms: number): TourEvent => ({ type: "tick", ms });
/** A tour that did every step, standing at the start of `step`. */
function done(step: (typeof STEPS)[number]): Tour {
  const walk: TourEvent[] = [
    { type: "next" }, { type: "name", name: "Sam" }, wait(T.written), { type: "heard", text: "hello" }, wait(T.talkAnswered),
    { type: "asked" }, { type: "answered" }, wait(T.screenAnswered), { type: "submit" }, { type: "saved" }, wait(T.thanks),
    { type: "connect" }, { type: "connected" }, wait(T.connected), { type: "add_browser" }, { type: "paired" }, wait(T.paired), { type: "demo", demo: "build" }, wait(T.demo), { type: "next" },
  ];
  let t = begin();
  for (const e of walk) {
    if (t.step === step) return t;
    t = reduce(t, e);
  }
  return t;
}
const VIEW = { w: 1366, h: 768 };
const SEEN: Seen = {
  view: VIEW, fly: [118, 300], cursor: [700, 400], notch: [683, 16], jar: { x: 800, y: 300, w: 100, h: 136 }, jarLights: 0, name: { x: 300, y: 280, w: 760, h: 160 }, card: { x: 164, y: 330, w: 430, h: 300 },
  lamps: { code: [600, 60], arrival: [636, 70], talk: [672, 64], screen: [708, 74], about: [744, 64], google: [780, 70], browser: [816, 74], demos: [852, 60] },
};
const ids = (t: Tour, s: Seen = SEEN) => lightsFor(t, s).map((l) => l.id);

describe("the lamps", () => {
  it("hangs one for each step, and none for the landing", () => {
    expect(lampRow(begin()).map((l) => l.step)).toEqual(["arrival", "talk", "screen", "about", "google", "browser", "demos"]);
    expect(lampRow(begin({ code: true })).map((l) => l.step)).toEqual(["code", "arrival", "talk", "screen", "about", "google", "browser", "demos"]);
    expect(lampRow(begin()).map((l) => l.state)).toEqual(["now", "ahead", "ahead", "ahead", "ahead", "ahead", "ahead"]);
  });

  it("lights a lamp for each step that was done", () => {
    const t = done("landing");
    expect(t.step).toBe("landing");
    expect(lampRow(t).map((l) => l.state)).toEqual(["lit", "lit", "lit", "lit", "lit", "lit", "lit"]);
    expect(lampWords(lampRow(t))).toBe("7 steps. 7 lamps lit.");
  });

  it("leaves a lamp unlit for each step that was passed by", () => {
    let t = begin();
    for (let i = 0; i < 7; i++) t = reduce(t, { type: "skip_step" });
    expect(t.step).toBe("landing");
    expect(lampRow(t).map((l) => l.state)).toEqual(["passed", "passed", "passed", "passed", "passed", "passed", "passed"]);
    expect(t.lit).toEqual([]);
  });

  it("knows done from passed by, step by step", () => {
    // No name: passed. Said hello: lit. "Next" instead of asking: passed.
    let t = run(begin(), { type: "next" }, { type: "name", name: "  " }, { type: "heard", text: "hi" }, wait(T.talkAnswered), wait(T.screenHint), { type: "next" });
    expect([t.step, t.passed, t.lit]).toEqual(["about", ["arrival", "screen"], ["talk"]]);
    // An empty card sent: passed, even though it says thank you. Maybe later: passed, after its line.
    t = run(t, { type: "submit", told: false }, { type: "saved" }, wait(T.thanks));
    expect([t.step, t.passed]).toEqual(["google", ["arrival", "screen", "about"]]);
    t = run(t, { type: "next" });
    expect([t.step, t.phase]).toEqual(["google", "later"]);
    t = run(t, wait(T.later));
    expect([t.step, t.passed]).toEqual(["browser", ["arrival", "screen", "about", "google"]]);
    t = run(t, { type: "next" }); // maybe later
    expect([t.step, t.passed]).toEqual(["demos", ["arrival", "screen", "about", "google", "browser"]]);
    // Carrying on without playing one: passed. Playing one: lit.
    expect(run(t, { type: "next" }).passed).toContain("demos");
    expect(run(t, { type: "demo", demo: "explain" }, { type: "next" }, { type: "next" }).lit).toEqual(["talk", "demos"]);
  });

  it("lights Google's lamp for someone already connected", () => {
    const t = run(done("google"), { type: "next", done: true });
    expect([t.step, t.lit.includes("google")]).toEqual(["browser", true]);
  });

  it("lights the first lamp for a code or a sign-in that worked, not for going without", () => {
    const first = run(begin({ code: true, signIn: true }), { type: "next" });
    expect(lampRow(first)[0]).toMatchObject({ step: "code", state: "now", label: "Sign in" });
    expect(lampRow(run(begin({ code: true }), { type: "next" }))[0].label).toBe("Your invite code");
    const inside = run(first, { type: "sign_in" }, { type: "signed_in", welcome: "" }, { type: "ready", demo: false });
    expect([inside.step, lampRow(inside)[0].state, lampRow(inside)[1].state]).toEqual(["arrival", "lit", "now"]);
    const without = run(first, { type: "no_code" }, { type: "next" });
    expect([without.step, lampRow(without)[0].state]).toEqual(["arrival", "passed"]);
  });

  it("has no row when it is only signing back in", () => {
    expect(lampRow(begin({ code: true, signIn: true, only: true }))).toEqual([]);
    expect(lampWords([])).toBe("");
  });

  it("says where the tour is, for a screen reader", () => {
    expect(lampWords(lampRow(done("screen")))).toBe("Step 3 of 7: Your screen. 2 lamps lit.");
    expect(lampWords(lampRow(run(begin(), { type: "next" }, { type: "name", name: "Sam" })))).toBe("Step 2 of 7: Your voice. 1 lamp lit.");
  });
});

describe("the dim", () => {
  it("is dark from the first moment, and every lit lamp brings the room up a little", () => {
    expect(dimFor(begin())).toEqual({ level: DARK, backing: false });
    expect(dimFor(done("about")).level).toBeCloseTo(DARK - 3 * PER_LAMP);
    expect(dimFor(done("demos")).level).toBeCloseTo(DARK - 6 * PER_LAMP);
    // However many lamps, the big words still read on the dark alone.
    for (const step of STEPS) if (step !== "landing" && step !== "screen") expect(dimFor(done(step)).backing, step).toBe(false);
  });

  it("lifts for sign-in in the browser, and for connecting Google", () => {
    const browser = run(begin({ code: true, signIn: true }), { type: "next" }, { type: "sign_in" });
    expect(dimFor(browser)).toEqual({ level: 0, backing: true });
    expect(dimFor(run(browser, { type: "sign_in_failed", message: "" })).level).toBe(DARK); // cancelled: dark again
    expect(dimFor(run(done("google"), { type: "connect" }))).toEqual({ level: 0, backing: true });
  });

  it("is half up while they point, all the way up once they ask and while Pyxi answers", () => {
    const pointing = done("screen");
    expect(dimFor(pointing)).toEqual({ level: POINTING, backing: true });
    const holding = run(pointing, { type: "keys", down: true }, wait(600));
    expect(dimFor(holding).level).toBe(0);
    expect(dimFor(run(pointing, { type: "asked" })).level).toBe(0);
    expect(dimFor(run(pointing, { type: "asked" }, { type: "answered" })).level).toBe(0);
    // A scripted brain never looks: that moment is an ordinary dark one.
    const demo = run(begin({ demo: true }), { type: "next" }, { type: "name", name: "" }, { type: "skip_step" });
    expect([demo.step, demo.phase, dimFor(demo).level]).toEqual(["screen", "demo", DARK]);
  });

  it("comes up with their voice, and settles again after", () => {
    const talk = run(begin(), { type: "next" }, { type: "name", name: "Sam" }, wait(T.written));
    const dark = dimFor(talk).level;
    let t = run(talk, { type: "keys", down: true }, wait(1000));
    expect(dimFor(t).level).toBeLessThan(dark);
    const one = dimFor(t).level;
    t = run(t, wait(1000));
    expect(dimFor(t).level).toBeLessThan(one);
    t = run(t, wait(T.voiceFull));
    expect(dimFor(t).level).toBeCloseTo(dark - 0.5);
    expect(dimFor(t).backing).toBe(true); // light enough now that the words need a backing
    t = run(t, { type: "keys", down: false }, wait(T.voiceFull));
    expect(dimFor(t).level).toBe(dark);
  });

  it("comes up when they ask for it, and goes down again when they come back or the step changes", () => {
    const t = run(done("about"), { type: "lights", up: true });
    expect(dimFor(t)).toEqual({ level: 0, backing: true });
    expect(dimFor(run(t, { type: "lights", up: false })).level).toBeCloseTo(DARK - 3 * PER_LAMP);
    expect(run(t, { type: "skip_step" }).up).toBe(false);
    // Holding the keys to talk is coming back to the tour.
    const talking = run(begin(), { type: "next" }, { type: "name", name: "" }, { type: "lights", up: true }, { type: "keys", down: true });
    expect(talking.up).toBe(false);
  });

  it("gives way to cards on a backing when the dark can't be trusted", () => {
    for (const step of STEPS) {
      if (step === "landing") continue;
      expect(dimFor(done(step), { plain: true }), step).toEqual({ level: 0, backing: true });
    }
    expect(dimFor(done("landing"), { plain: true }).level).toBe(0);
  });

  it("the lights are up from the first moment of the landing, whatever is still being said", () => {
    // The recording of 1 December: the room stayed dark for some fifteen seconds after the
    // last card, while the last line was still on its way from the voice.
    const before = done("demos");
    expect(dimFor(before).level).toBeGreaterThan(NEEDS_BACKING - 0.001);
    const rise = run(before, { type: "next" }); // "Carry on"
    expect([rise.step, rise.phase]).toEqual(["landing", "rise"]);
    expect(dimFor(rise)).toEqual({ level: 0, backing: true }); // the last words stand on a backing
    const speaking: TourEvent = { type: "tick", ms: 100, speaking: true };
    let t = rise;
    for (let ms = 0; ms < T.rise + T.glow - 100; ms += 100) {
      t = reduce(t, speaking);
      expect(dimFor(t).level, `${ms} ms in`).toBe(0);
      expect(lightsFor(t, SEEN).filter((l) => l.id !== "fly" && !l.id.startsWith("lamp-")), `${ms} ms in`).toEqual([]);
    }
    expect(dimFor(run(rise, wait(T.rise)))).toEqual({ level: 0, backing: false }); // the words have gone
    // Skipped from the last card, the same.
    expect(dimFor(run(before, { type: "skip_step" })).level).toBe(0);
  });

  it("is gone the moment the tour is over, however it ended", () => {
    for (const e of [{ type: "skip_tour" }, { type: "fail" }] as TourEvent[]) expect(dimFor(reduce(done("about"), e))).toEqual({ level: 0, backing: false });
    expect(lightsFor(reduce(done("about"), { type: "fail" }), SEEN)).toEqual([]);
  });

  it("never goes outside 0 to 1", () => {
    for (const step of STEPS) {
      const level = dimFor(run(done(step), { type: "keys", down: true }, wait(T.voiceFull * 2))).level;
      expect(level).toBeGreaterThanOrEqual(0);
      expect(level).toBeLessThanOrEqual(1);
    }
  });
});

describe("the pools of light", () => {
  it("the firefly carries the only light at first", () => {
    expect(ids(begin())).toEqual(["fly"]);
    expect(flyRadius(begin())).toBe(150);
    expect(flyRadius(run(begin(), wait(T.land)))).toBe(215); // it talks about what is under it
  });

  it("every lit lamp is a small light of its own, where the lamp hangs", () => {
    const lit = lightsFor(done("about"), SEEN).filter((l) => l.id.startsWith("lamp-"));
    expect(lit.map((l) => [l.id, l.x, l.y])).toEqual([["lamp-arrival", 636, 70], ["lamp-talk", 672, 64], ["lamp-screen", 708, 74]]);
  });

  it("the light is at their cursor while they talk and point, and grows with their voice", () => {
    const talk = run(begin(), { type: "next" }, { type: "name", name: "" });
    expect(ownFirefly(talk)).toBe(false);
    expect(ids(talk)).toEqual(["cursor"]);
    const quiet = lightsFor(talk, SEEN)[0];
    const loud = lightsFor(run(talk, { type: "keys", down: true }, wait(T.voiceFull)), SEEN)[0];
    expect("r" in quiet && "r" in loud && loud.r > quiet.r).toBe(true);
    expect(ids(talk, { ...SEEN, cursor: null })).toEqual([]); // the cursor is on another screen
    expect(ids(done("screen"))).toContain("cursor");
  });

  it("the jar lights the room around it as it fills", () => {
    const about = done("about");
    const empty = lightsFor(about, SEEN).find((l) => l.id === "jar")!;
    const full = lightsFor(about, { ...SEEN, jarLights: 4 }).find((l) => l.id === "jar")!;
    expect(empty.k).toBe(0);
    expect(full.k).toBeGreaterThan(0.8);
    expect("r" in empty && "r" in full && full.r > empty.r).toBe(true);
    expect(ids(reduce(about, { type: "underage" }))).not.toContain("jar");
  });

  it("lights the whole Allow card (never a guess at where their icons are)", () => {
    const allow = run(done("demos"), { type: "demo", demo: "tidy" });
    expect(allow.phase).toBe("allow");
    expect(ids(allow)).toContain("card");
    expect(ids(run(allow, { type: "allow", yes: true }))).toContain("card");
    expect(ids(run(allow, { type: "allow", yes: false }))).not.toContain("card");
    expect(ids(run(done("demos"), { type: "demo", demo: "build" }))).not.toContain("card");
  });

  it("the landing cuts no hole of its own: the room is already up", () => {
    const rise = done("landing");
    expect(ids(rise)).not.toContain("sun");
    expect(ids(run(rise, wait(DAWN)))).not.toContain("sun");
    expect(dimFor(run(rise, wait(DAWN))).level).toBe(0);
  });

  it("only ever uses numbers a canvas can draw", () => {
    for (const step of STEPS)
      for (const l of lightsFor(done(step), SEEN)) for (const v of Object.values(l)) if (typeof v === "number") expect(Number.isFinite(v), `${step} ${l.id}`).toBe(true);
  });
});

describe("where things sit", () => {
  const SIZES = [{ w: 1366, h: 768 }, { w: 1920, h: 1080 }, { w: 1280, h: 720 }, { w: 2560, h: 1440 }, { w: 1024, h: 640 }];
  const CARDS = [{ w: 520, h: 150 }, { w: 780, h: 470 }, { w: 720, h: 330 }, { w: 430, h: 420 }];

  it("keeps the whole stage on the screen at every size, clear of the lamps", () => {
    for (const view of SIZES)
      for (const size of CARDS)
        for (const t of [begin(), done("about"), done("screen"), run(done("google"), { type: "connect" })]) {
          const [x, y] = stagePlace(t, size, view);
          expect(x, `${view.w} ${size.w}`).toBeGreaterThanOrEqual(24);
          expect(x + size.w).toBeLessThanOrEqual(view.w - 24);
          expect(y).toBeGreaterThanOrEqual(96);
          if (size.h + 96 + 56 <= view.h) expect(y + size.h).toBeLessThanOrEqual(view.h - 56);
        }
  });

  it("steps aside to the bottom corner when what is under it matters", () => {
    expect(aside(begin())).toBe(false);
    expect(aside(done("screen"))).toBe(true);
    expect(aside(run(done("google"), { type: "connect" }))).toBe(true);
    expect(aside(run(begin({ code: true, signIn: true }), { type: "next" }, { type: "sign_in" }))).toBe(true);
    const [, y] = stagePlace(done("screen"), { w: 430, h: 220 }, VIEW);
    expect(y).toBe(768 - 220 - 96);
    const [, mid] = stagePlace(begin(), { w: 430, h: 220 }, VIEW);
    expect(mid).toBe((768 - 220) / 2);
  });

  it("puts the firefly just left of the first line, never off the screen", () => {
    expect(flyHome({ x: 164, y: 300, w: 500, h: 200 }, { x: 164, y: 300, w: 400, h: 48 })).toEqual([118, 324]);
    expect(flyHome({ x: 24, y: 300, w: 500, h: 200 }, null)[0]).toBe(26);
  });

  it("sends the firefly home, along their name, to their cursor, and at last to the notch", () => {
    const where = { home: [118, 324] as [number, number], cursor: [700, 400] as [number, number], name: SEEN.name, notch: SEEN.notch, plan: namePlan(nameReveal("Sam")) };
    expect(flyTarget(begin(), where)).toEqual([118, 324]);
    const named = run(begin(), { type: "next" }, { type: "name", name: "Sam" });
    expect(flyTarget(named, where)![0]).toBeLessThan(SEEN.name!.x); // before the first letter
    expect(flyTarget(run(named, wait(600)), where)![0]).toBeGreaterThan(SEEN.name!.x + SEEN.name!.w); // past the last
    expect(flyTarget(run(named, wait(T.written)), where)).toEqual([700, 400]); // hands over to the cursor's own
    expect(flyTarget(run(named, wait(T.written)), { ...where, cursor: null })).toBeNull();
    expect(flyTarget(done("landing"), where)).toEqual([118, 324]);
    expect(flyTarget(run(done("landing"), wait(500)), where)).toEqual(SEEN.notch);
    // A name written right to left is flown right to left.
    const rtl = { ...where, plan: namePlan(nameReveal("سارة")) };
    expect(flyTarget(named, rtl)![0]).toBeGreaterThan(SEEN.name!.x + SEEN.name!.w);
  });

  it("flies along a curve from one place exactly to the other", () => {
    expect(arc([0, 0], [100, 50], 0)).toEqual([0, 0]);
    const end = arc([0, 0], [100, 50], 1);
    expect(end[0]).toBeCloseTo(100);
    expect(end[1]).toBeCloseTo(50);
    expect(arc([0, 0], [100, 0], 0.5, 0.2)[1]).not.toBe(0); // it bends
    expect(arc([0, 0], [100, 0], 0.5, 0)[1]).toBe(0);
    expect(arc([0, 0], [100, 50], 7)).toEqual(arc([0, 0], [100, 50], 1));
    expect(flightMs(0)).toBe(420);
    expect(flightMs(5000)).toBe(1250);
  });
});

describe("telling the rest of the app", () => {
  it("is not the talk step until their name has been written", () => {
    const named = run(begin(), { type: "next" }, { type: "name", name: "Sam" });
    expect([named.step, telling(named), ownFirefly(named)]).toEqual(["talk", "arrival", true]);
    expect(telling(run(named, wait(T.written)))).toBe("talk");
    expect(telling(run(named, { type: "keys", down: true }))).toBe("talk"); // they began to talk: listen now
    expect(telling(run(begin(), { type: "next" }, { type: "name", name: "" }))).toBe("talk"); // no name, nothing to write
  });
});

describe("a name, written in light", () => {
  it("lights the letters of a script that stands alone, one at a time", () => {
    expect(nameReveal("Sam")).toEqual({ mode: "letters", units: ["S", "a", "m"], rtl: false });
    expect(nameReveal("Zoë O'Neil-Smith").mode).toBe("letters");
    expect(nameReveal("Zoë O'Neil-Smith").units).toHaveLength(16);
    expect(nameReveal("Дмитрий").mode).toBe("letters");
    expect(nameReveal("Ελένη").mode).toBe("letters");
    expect(nameReveal("美咲").units).toEqual(["美", "咲"]);
    expect(nameReveal("지민").units).toEqual(["지", "민"]);
  });

  it("never splits a letter from its accent", () => {
    const decomposed = "Zoe" + String.fromCharCode(0x308); // e, then a combining diaeresis
    expect(nameReveal(decomposed)).toMatchObject({ mode: "letters" });
    expect(nameReveal(decomposed).units).toHaveLength(3);
  });

  it("sweeps a joined script whole, in its own direction", () => {
    expect(nameReveal("সুমাইয়া")).toEqual({ mode: "sweep", units: ["সুমাইয়া"], rtl: false }); // Bangla
    expect(nameReveal("سارة")).toEqual({ mode: "sweep", units: ["سارة"], rtl: true }); // Arabic
    expect(nameReveal("דנה")).toMatchObject({ mode: "sweep", rtl: true }); // Hebrew
    expect(nameReveal("प्रिया")).toMatchObject({ mode: "sweep", rtl: false }); // Devanagari
    expect(nameReveal("สมชาย")).toMatchObject({ mode: "sweep", rtl: false }); // Thai
  });

  it("sweeps anything it is not sure of: emoji, a mix, signs", () => {
    expect(nameReveal("Sam 🙂").mode).toBe("sweep");
    expect(nameReveal("Sam سارة").mode).toBe("sweep");
    expect(nameReveal("S@m!").mode).toBe("sweep");
    expect(nameReveal("X Æ A-12").mode).toBe("letters");
  });

  it("has a way to draw every name the box accepts", () => {
    const names = ["A", "a".repeat(40), "  Sam   Rivera ", "José María de la Santísima Trinidad Ruiz", "李", "Nguyễn Thị Minh Khai", "محمد بن سلمان", "শেখ হাসিনা", "12345", "-", "'", "Ωmega", "🙂🙂"];
    for (const raw of names) {
      const name = tidyName(raw);
      const r = nameReveal(name);
      expect(r.units.join(""), name).toBe(name); // nothing lost, nothing added, in order
      expect(r.units.every((u) => u.length > 0)).toBe(true);
      const delays = unitDelays(r);
      expect(delays).toHaveLength(r.units.length);
      const plan = namePlan(r);
      // All of it is written, with time left to look at it, before it lifts; and it lifts before the talk line.
      expect(Math.max(...delays)).toBeLessThanOrEqual(plan.start + plan.sweep);
      expect(plan.start + plan.sweep).toBeLessThan(plan.lift);
      expect(plan.lift).toBeLessThan(T.written);
    }
  });

  it("writes a long name no slower than a short one takes to read", () => {
    expect(namePlan(nameReveal("Al")).sweep).toBe(360);
    expect(namePlan(nameReveal("Sam")).sweep).toBe(450);
    expect(namePlan(nameReveal("a".repeat(40))).sweep).toBe(1500);
    const delays = unitDelays(nameReveal("Jo Li"));
    expect(delays[0]).toBe(500);
    expect(delays[2]).toBe(delays[1]); // the space takes no time
    expect(delays[4]).toBeGreaterThan(delays[3]);
  });

  it("is written large, but always inside the screen", () => {
    expect(nameSize(160, VIEW)).toBe(154); // a short name: a fifth of the screen's height
    expect(nameSize(160, { w: 1920, h: 1080 })).toBe(170);
    const long = nameSize(2400, VIEW); // forty wide letters
    expect(long).toBeLessThan(154);
    expect((2400 * long) / 100).toBeLessThanOrEqual(VIEW.w * 0.74 + 12);
    expect(nameSize(9000, { w: 800, h: 600 })).toBe(26); // never too small to read
  });
});
