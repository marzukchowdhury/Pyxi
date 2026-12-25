import { describe, expect, it } from "vitest";
import { begin, firstAsk, lineFor, needsCode, reduce, screenClear, showing, SIGN_IN_SLOW, spoken, STEPS, T, type Tour, type TourEvent, writing } from "./machine";

const run = (t: Tour, ...events: TourEvent[]) => events.reduce(reduce, t);
const wait = (ms: number, speaking = false): TourEvent => ({ type: "tick", ms, speaking });
/** A tour standing at the start of `step` (walked there the short way). */
function at(step: (typeof STEPS)[number], name = "Sam"): Tour {
  if (step === "arrival") return begin();
  let t = run(begin(), { type: "next" }, { type: "name", name });
  for (let i = 0; i < STEPS.length && t.step !== step; i++) t = reduce(t, { type: "skip_step" });
  return t;
}

describe("the tour's order", () => {
  it("walks every step in order and ends finished", () => {
    let t = begin();
    expect([t.step, t.phase]).toEqual(["arrival", "fly"]);
    t = run(t, wait(T.fly));
    expect(t.phase).toBe("hello");
    t = run(t, wait(T.hello));
    expect(t.phase).toBe("ask");
    t = run(t, wait(60_000)); // the question waits for them
    expect([t.step, t.phase]).toEqual(["arrival", "ask"]);
    t = run(t, { type: "name", name: "  Sam   Rivera " });
    expect([t.step, t.phase, t.name]).toEqual(["talk", "wait", "Sam Rivera"]);
    t = run(t, { type: "heard", text: "hello" });
    expect(t.phase).toBe("answered");
    t = run(t, wait(T.talkAnswered));
    expect([t.step, t.phase]).toEqual(["screen", "wait"]);
    t = run(t, { type: "asked" }, { type: "answered" });
    expect(t.phase).toBe("answered");
    t = run(t, wait(T.screenAnswered));
    expect([t.step, t.phase]).toEqual(["about", "form"]);
    t = run(t, { type: "submit" }, { type: "saved" });
    expect(t.phase).toBe("thanks");
    t = run(t, wait(T.thanks));
    expect([t.step, t.phase]).toEqual(["google", "offer"]);
    t = run(t, { type: "connect" }, { type: "connected" });
    expect(t.phase).toBe("connected");
    t = run(t, wait(T.connected));
    expect([t.step, t.phase]).toEqual(["browser", "add"]);
    t = run(t, { type: "add_browser" }, wait(290_000)); // the store's page takes as long as it takes
    expect([t.phase, screenClear(t)]).toEqual(["adding", true]);
    t = run(t, { type: "paired" });
    expect(t.phase).toBe("paired");
    t = run(t, wait(T.paired));
    expect([t.step, t.phase]).toEqual(["demos", "pick"]);
    t = run(t, { type: "demo", demo: "build" });
    expect([t.phase, t.demo, t.played]).toEqual(["play", "build", ["build"]]);
    t = run(t, wait(T.demo));
    expect([t.phase, t.demo]).toEqual(["pick", null]);
    t = run(t, { type: "next" });
    expect([t.step, t.phase]).toEqual(["landing", "rise"]);
    t = run(t, wait(T.rise));
    expect(t.phase).toBe("glow");
    expect(t.ended).toBeNull();
    t = run(t, wait(T.glow));
    expect(t.ended).toBe("finished");
  });

  it("has the eight steps the brain knows", () => {
    expect(STEPS).toEqual(["arrival", "talk", "screen", "about", "google", "browser", "demos", "landing"]);
  });
});

describe("skipping", () => {
  it("Esc leaves each step for the next, and the last one ends it", () => {
    let t = begin();
    const seen = [t.step];
    for (let i = 0; i < 20 && !t.ended; i++) {
      t = reduce(t, { type: "skip_step" });
      if (!t.ended && seen[seen.length - 1] !== t.step) seen.push(t.step);
    }
    expect(seen).toEqual(STEPS);
    expect(t.ended).toBe("finished");
  });

  it("Skip tour ends it from any step, as skipped", () => {
    for (const step of STEPS) expect(reduce(at(step), { type: "skip_tour" }).ended).toBe("skipped");
    expect(reduce(begin(), { type: "skip_tour" }).ended).toBe("skipped");
  });

  it("no name is fine: Enter on the empty box moves on", () => {
    const t = run(begin(), wait(T.fly + T.hello), { type: "name", name: "   " });
    expect([t.step, t.name]).toEqual(["talk", ""]);
    expect(lineFor(run(t, { type: "heard", text: "hi" }))?.text).toBe("Hello.");
  });

  it("Enter during the hello goes straight to the question", () => {
    expect(reduce(begin(), { type: "next" }).phase).toBe("ask");
  });

  it("Esc during a demo only stops the demo", () => {
    const t = run(at("demos"), { type: "demo", demo: "tidy" }, { type: "skip_step" });
    expect([t.step, t.phase, t.demo]).toEqual(["demos", "pick", null]);
  });

  it("nothing moves a tour that has ended", () => {
    const over = reduce(at("google"), { type: "skip_tour" });
    expect(run(over, { type: "next" }, wait(99_000), { type: "connected" })).toBe(over);
  });
});

describe("waiting, and not waiting forever", () => {
  it("offers typing and Next when nobody speaks for about 12 seconds", () => {
    let t = run(at("talk"), wait(T.talkHint - 100));
    expect(t.hint).toBe(false);
    t = run(t, wait(100));
    expect([t.hint, t.step, t.phase]).toEqual([true, "talk", "wait"]); // still waiting, no lecture
    expect(reduce(t, { type: "next" }).step).toBe("screen");
  });

  it("asks once more when their words could not be made out", () => {
    const t = run(at("talk"), { type: "heard", text: "  " });
    expect([t.phase, t.again, t.hint]).toEqual(["wait", true, true]);
    expect(lineFor(t)?.text).toBe("I didn't catch that.");
    expect(run(t, { type: "heard", text: "hello" }).phase).toBe("answered");
  });

  it("lights the keys while they are held", () => {
    const t = run(at("talk"), { type: "keys", down: true });
    expect(t.keys).toBe(true);
    expect(run(t, { type: "keys", down: false }).keys).toBe(false);
  });

  it("the screen step takes one try, and a turn that never ends is not waited for", () => {
    let t = run(at("screen"), wait(T.screenHint));
    expect(t.hint).toBe(true);
    t = run(t, { type: "asked" });
    expect(t.phase).toBe("working");
    t = run(t, { type: "asked" }, wait(T.screenWorking));
    expect(t.phase).toBe("answered");
    expect(run(t, wait(T.screenAnswered)).step).toBe("about");
  });

  it("an answer outside the screen step changes nothing", () => {
    const t = at("google");
    expect(run(t, { type: "asked" }, { type: "answered" }, { type: "heard", text: "hi" })).toEqual(t);
  });

  it("a brain that never says saved does not hold the card", () => {
    const t = run(at("about"), { type: "submit" }, wait(T.saving));
    expect(t.phase).toBe("thanks");
  });

  it("a line still being said holds the step, but not for ever", () => {
    let t = run(at("talk"), { type: "heard", text: "hello" }, wait(T.talkAnswered, true));
    expect([t.step, t.phase]).toEqual(["talk", "answered"]);
    t = run(t, wait(500, true));
    expect(t.step).toBe("talk");
    expect(run(t, wait(100, false)).step).toBe("screen"); // the line ended
    expect(run(t, wait(T.maxSpeaking, true)).step).toBe("screen"); // or it never did
  });

  it("Enter on the about card is the card's own business", () => {
    const t = at("about");
    expect(reduce(t, { type: "next" })).toBe(t);
  });

  it("connecting Google waits for them, and Maybe later moves on", () => {
    let t = run(at("google"), { type: "connect" }, wait(120_000));
    expect([t.step, t.phase]).toEqual(["google", "connecting"]);
    t = reduce(t, { type: "next" });
    expect(t.step).toBe("browser");
  });
});

describe("getting to know them", () => {
  const offered = () => run(begin({ look: true }), { type: "next" }, { type: "name", name: "Sam" }, { type: "skip_step" }, { type: "skip_step" });

  it("offers a look around first, and the card says what it found", () => {
    let t = offered();
    expect([t.step, t.phase]).toEqual(["about", "look"]);
    expect(run(t, wait(600_000)).phase).toBe("look"); // nothing is looked at until they say so
    t = run(t, { type: "look" });
    expect([t.phase, run(t, { type: "next" }).phase]).toEqual(["looking", "looking"]);
    t = run(t, { type: "found", n: 3 });
    expect([t.phase, lineFor(t)?.text]).toEqual(["form", "Did I get it right?"]);
    t = run(t, { type: "submit" }, { type: "saved" }, wait(T.thanks));
    expect([t.step, t.lit.includes("about")]).toEqual(["google", true]);
  });

  it("goes to the plain card when they say no, when nothing was found, and when the look never ends", () => {
    for (const t of [run(offered(), { type: "next" }), run(offered(), { type: "look" }, { type: "found", n: 0 }), run(offered(), { type: "look" }, wait(T.looking))])
      expect([t.step, t.phase, lineFor(t)?.text]).toEqual(["about", "form", "A few things about you,"]);
    expect(run(offered(), { type: "skip_step" }).step).toBe("google");
  });

  it("is not offered when the brain can't, and is once signing in made it possible", () => {
    expect(at("about").phase).toBe("form");
    const t = run(begin({ code: true, signIn: true }), { type: "next" }, { type: "sign_in" }, { type: "signed_in", welcome: "" }, { type: "ready", demo: false, look: true });
    expect(t.canLook).toBe(true);
  });

  it("ends on something to try that will work with what they set up", () => {
    expect(firstAsk(at("landing"))).toContain("chess board");
    expect(firstAsk(run(at("google"), { type: "connected" }, wait(T.connected)))).toContain("calendar");
    expect(firstAsk(run(at("browser"), { type: "paired" }, wait(T.paired)))).toContain("this page");
  });
});

describe("a child", () => {
  it("ends the tour as underage, whatever is pressed next", () => {
    const t = reduce(at("about"), { type: "underage" });
    expect([t.step, t.phase, t.ended]).toEqual(["about", "underage", null]);
    expect(lineFor(t)?.text).toBe("Pyxi is for people 13 and over.");
    for (const e of [{ type: "next" }, { type: "skip_step" }, { type: "skip_tour" }, wait(T.underage)] as TourEvent[])
      expect(reduce(t, e).ended).toBe("underage");
  });
});

describe("failing", () => {
  it("ends quietly as failed from anywhere", () => {
    for (const step of STEPS) expect(reduce(at(step), { type: "fail" }).ended).toBe("failed");
  });
});

describe("the lines", () => {
  const every: Tour[] = [];
  let t = begin();
  const walk: TourEvent[] = [
    wait(T.fly), wait(T.hello), { type: "name", name: "Sam" }, { type: "heard", text: "" }, { type: "heard", text: "hi" }, wait(T.talkAnswered),
    { type: "asked" }, { type: "answered" }, wait(T.screenAnswered), { type: "submit" }, { type: "saved" }, wait(T.thanks),
    { type: "connect" }, { type: "connected" }, wait(T.connected), { type: "add_browser" }, { type: "paired" }, wait(T.paired), { type: "demo", demo: "explain" }, { type: "next" }, { type: "next" }, wait(T.rise),
  ];
  for (const e of walk) {
    every.push(t);
    t = reduce(t, e);
  }
  every.push(t, reduce(at("about"), { type: "underage" }));

  it("says the founder's lines", () => {
    const said = every.map((x) => lineFor(x)).filter(Boolean).map((l) => spoken(l!));
    expect(said).toContain("Hi. I'm Pyxi. I live in the corner of your screen.");
    expect(said).toContain("What should I call you?");
    expect(said).toContain("Hold Ctrl and Alt, and say hello.");
    expect(said).toContain("Hello, Sam. I can hear you. That's all it takes.");
    expect(said).toContain("Now point me at something. Hover anything on your screen, hold Ctrl and Alt, and ask what it is.");
    expect(said).toContain("Shall I keep an eye on your day? Connect Google, and I know what's coming up and can work in your Docs, Sheets and Slides.");
    expect(said).toContain("I'll be right here. Hold Ctrl and Alt whenever you need me. Try: \u201cWhat's on my calendar this week?\u201d");
  });

  it("has a line at every moment after the firefly lands", () => {
    for (const x of every.slice(1)) expect(lineFor(x), `${x.step}/${x.phase}`).not.toBeNull();
  });

  it("never uses an em dash or an emoji", () => {
    for (const x of every) {
      const l = lineFor(x);
      if (l) expect(spoken(l)).not.toMatch(/[—–]|\p{Extended_Pictographic}/u);
    }
  });

  it("names the keys this PC really uses", () => {
    expect(lineFor(at("talk"), ["Ctrl", "Shift", "Space"])?.text).toBe("Hold Ctrl and Shift and Space, and say hello.");
    expect(lineFor(at("talk"), [])?.text).toBe("Click the notch, and say hello.");
  });
});

describe("the invite code step", () => {
  const NEW_TESTER = { joined: false, can_join: true, own_key: false };
  /** The code step with its box showing. */
  const box = () => run(begin({ code: true, demo: true }), wait(T.fly));

  it("is only for someone who needs a code", () => {
    expect(needsCode(NEW_TESTER, false)).toBe(true);
    expect(needsCode({ joined: false, can_join: true }, false)).toBe(true); // an older brain: no own_key
    expect(needsCode({ joined: true, can_join: false, own_key: false }, false)).toBe(false); // already joined
    expect(needsCode({ joined: false, can_join: true, own_key: true }, false)).toBe(false); // a key of their own
    expect(needsCode({ joined: false, can_join: false, own_key: false }, false)).toBe(false);
    expect(needsCode(null, false)).toBe(false);
    expect(needsCode(undefined, false)).toBe(false);
  });

  it("is never shown in the developer build", () => {
    expect(needsCode(NEW_TESTER, true)).toBe(false);
  });

  it("comes first when it is needed, and not at all otherwise", () => {
    expect(begin().step).toBe("arrival");
    expect(begin({ code: false, demo: true }).step).toBe("arrival");
    const t = begin({ code: true });
    expect([t.step, t.phase]).toEqual(["code", "fly"]);
    expect(lineFor(box())).toEqual({ id: "code", text: "First, your invite code.", sub: "It came with your invitation. It lets me think." });
    expect(run(box(), wait(600_000)).phase).toBe("enter"); // the box waits for them
  });

  it("a code that works goes on to the name once the brain is back", () => {
    let t = run(box(), { type: "join" });
    expect(t.phase).toBe("joining");
    t = run(t, { type: "joined" });
    expect([t.step, t.phase, lineFor(t)?.text]).toEqual(["code", "joined", "You're in."]);
    // The brain restarts: nothing here ends the tour or moves it on while it is away.
    t = run(t, wait(20_000), { type: "next" }, { type: "skip_step" });
    expect([t.step, t.phase, t.ended]).toEqual(["code", "joined", null]);
    t = run(t, { type: "ready", demo: false });
    expect([t.step, t.phase, t.demoMode]).toEqual(["arrival", "hello", false]);
    t = run(t, wait(T.hello));
    expect([t.step, t.phase]).toEqual(["arrival", "ask"]);
    t = run(t, { type: "name", name: "Sam" }, { type: "heard", text: "hello" }, wait(T.talkAnswered));
    expect([t.step, t.phase]).toEqual(["screen", "wait"]); // joined: the real question
  });

  it("a brain that never comes back ends the tour for another start", () => {
    const t = run(box(), { type: "join" }, { type: "joined" }, wait(T.restart));
    expect(t.ended).toBe("failed");
  });

  it("a code that fails stays there with the server's message, to try again", () => {
    let t = run(box(), { type: "join" }, { type: "join_failed", message: "That invite code isn't valid." });
    expect([t.step, t.phase, t.note]).toEqual(["code", "enter", "That invite code isn't valid."]);
    t = run(t, { type: "join" });
    expect([t.phase, t.note]).toEqual(["joining", ""]);
    t = run(t, { type: "joined" });
    expect(t.phase).toBe("joined");
  });

  it("no answer from the server gives the box back", () => {
    const t = run(box(), { type: "join" }, wait(T.joining));
    expect([t.phase, t.note]).toEqual(["enter", "I couldn't get an answer. Check your internet and try again."]);
  });

  it("\"I don't have one\" says what that means and continues in demo mode", () => {
    let t = run(box(), { type: "no_code" });
    expect([t.step, t.phase]).toEqual(["code", "without"]);
    expect(spoken(lineFor(t)!)).toBe("That's fine. I'll run as a demo until you enter a code in Settings.");
    t = run(t, wait(600_000)); // it waits to be read
    expect(t.phase).toBe("without");
    t = run(t, { type: "next" });
    expect([t.step, t.phase, t.demoMode]).toEqual(["arrival", "hello", true]);
  });

  it("Esc explains first, then goes on; the whole tour can still be skipped", () => {
    let t = run(box(), { type: "skip_step" });
    expect(t.phase).toBe("without");
    expect(run(t, { type: "skip_step" }).step).toBe("arrival");
    expect(run(box(), { type: "skip_tour" }).ended).toBe("skipped");
    t = run(box(), { type: "join" }, { type: "skip_step" }, { type: "no_code" });
    expect(t.phase).toBe("joining"); // not while the code is on its way
  });

  it("never pretends to look at the screen in demo mode", () => {
    let t = run(begin({ demo: true }), { type: "next" }, { type: "name", name: "Sam" }, { type: "heard", text: "hello" }, wait(T.talkAnswered));
    expect([t.step, t.phase]).toEqual(["screen", "demo"]);
    expect(lineFor(t)?.sub).toBe("That one needs your invite code. You can add it in Settings any time.");
    expect(screenClear(t)).toBe(false);
    t = run(t, { type: "asked" }, { type: "answered" }); // a canned answer is not taken for a real one
    expect(t.phase).toBe("demo");
    expect(run(t, wait(T.screenDemo)).step).toBe("about");
    expect(run(t, { type: "next" }).step).toBe("about");
  });

  it("keeps its lines free of em dashes and emoji", () => {
    for (const t of [box(), run(box(), { type: "join" }, { type: "joined" }), run(box(), { type: "no_code" })]) expect(spoken(lineFor(t)!)).not.toMatch(/[—–]|\p{Extended_Pictographic}/u);
  });
});

describe("signing in, when the server has it on", () => {
  /** The step before the tour, as the server's /api/config makes it. */
  const first = (opts: { signIn?: boolean; inviteCodes?: boolean; offline?: boolean; only?: boolean } = { signIn: true }) => run(begin({ code: true, demo: true, ...opts }), wait(T.fly));

  it("opens on Continue with Google when sign_in is true, and on the invite code when it is not", () => {
    const on = first({ signIn: true });
    expect([on.step, on.phase]).toEqual(["code", "signin"]);
    expect(lineFor(on)).toEqual({ id: "signin", text: "First, sign in.", sub: "Your 7-day trial starts when you do. No card needed." });
    const off = first({ signIn: false });
    expect([off.step, off.phase]).toEqual(["code", "enter"]);
    expect(lineFor(off)).toEqual({ id: "code", text: "First, your invite code.", sub: "It came with your invitation. It lets me think." });
    // Enter on the way in lands on the same step.
    expect(run(begin({ code: true, signIn: true }), { type: "next" }).phase).toBe("signin");
    // Someone who needs neither gets neither.
    expect(begin({ code: false, signIn: true }).step).toBe("arrival");
  });

  it("signs in through the browser, says the trial once, and goes on when the brain is back", () => {
    let t = run(first(), { type: "sign_in" });
    expect([t.phase, lineFor(t)?.text]).toEqual(["browser", "Finish in your browser."]);
    expect(screenClear(t)).toBe(true); // Google's page is under it: no dim in the way
    expect(run(t, { type: "skip_step" }).phase).toBe("browser"); // Esc does not drop a sign-in under way
    t = run(t, { type: "signed_in", welcome: "Your 7-day trial has 7 days left." });
    expect([t.phase, lineFor(t)?.text, lineFor(t)?.sub]).toEqual(["joined", "You're in.", "Your 7-day trial has 7 days left. One moment while I get ready."]);
    t = run(t, wait(20_000)); // the brain restarts
    expect([t.phase, t.ended]).toEqual(["joined", null]);
    t = run(t, { type: "ready", demo: false });
    expect([t.step, t.phase, t.demoMode]).toEqual(["arrival", "hello", false]); // the tour, as today
    expect(run(t, wait(T.hello)).phase).toBe("ask");
  });

  it("a sign-in that fails, is cancelled or is left open comes back to the button", () => {
    let t = run(first(), { type: "sign_in" }, { type: "sign_in_failed", message: "That Google sign-in didn't work. Try again." });
    expect([t.phase, t.note]).toEqual(["signin", "That Google sign-in didn't work. Try again."]);
    t = run(t, { type: "sign_in" });
    expect([t.phase, t.note]).toEqual(["browser", ""]);
    t = run(t, { type: "sign_in_failed", message: "" }); // Cancel
    expect([t.phase, t.note]).toEqual(["signin", ""]);
    t = run(t, { type: "sign_in" }, wait(T.signIn));
    expect([t.phase, t.note]).toEqual(["signin", SIGN_IN_SLOW]);
    expect(run(t, { type: "sign_in_failed", message: "late" }).note).toBe(SIGN_IN_SLOW); // an answer for a try that is over
  });

  it("offers the invite code only when the server still takes them, and the way back", () => {
    let t = run(first({ signIn: true, inviteCodes: true }), { type: "use_code" });
    expect([t.phase, lineFor(t)?.text]).toEqual(["enter", "First, your invite code."]);
    t = run(t, { type: "join" }, { type: "joined" }, { type: "ready", demo: false });
    expect([t.step, t.phase]).toEqual(["arrival", "hello"]); // the invite code works as it did
    expect(run(first({ signIn: true, inviteCodes: true }), { type: "use_code" }, { type: "use_sign_in" }).phase).toBe("signin");
    expect(run(first({ signIn: true, inviteCodes: false }), { type: "use_code" }).phase).toBe("signin");
    expect(run(first({ signIn: false }), { type: "use_sign_in" }).phase).toBe("enter");
  });

  it("says so when the server can't be reached, and tries again", () => {
    let t = first({ offline: true });
    expect([t.phase, lineFor(t)?.text, lineFor(t)?.sub]).toEqual(["offline", "I can't reach Pyxi right now.", "Check your internet, then try again."]);
    t = run(t, { type: "config", signIn: false, inviteCodes: true, offline: true }); // still down
    expect(t.phase).toBe("offline");
    expect(run(t, { type: "config", signIn: true, inviteCodes: true, offline: false }).phase).toBe("signin");
    expect(run(t, { type: "config", signIn: false, inviteCodes: true, offline: false }).phase).toBe("enter");
    expect(run(t, { type: "no_code" }).phase).toBe("without"); // or carry on without
    // The server's answer never pulls them out of a sign-in or a code that is under way.
    const busy = run(first(), { type: "sign_in" });
    expect(run(busy, { type: "config", signIn: false, inviteCodes: true, offline: true }).phase).toBe("browser");
    const typing = run(first(), { type: "use_code" });
    expect(run(typing, { type: "config", signIn: true, inviteCodes: true, offline: false }).phase).toBe("enter");
  });

  it("going on without signing in is the demo, and says how to sign in later", () => {
    let t = run(first(), { type: "no_code" });
    expect(spoken(lineFor(t)!)).toBe("That's fine. I'll run as a demo until you sign in from Settings.");
    t = run(t, { type: "next" });
    expect([t.step, t.phase]).toEqual(["arrival", "hello"]);
    t = run(t, { type: "next" }, { type: "name", name: "Sam" }, { type: "skip_step" });
    expect(lineFor(t)?.sub).toBe("That one needs you to sign in. You can do it in Settings any time.");
    expect(run(first(), { type: "skip_tour" }).ended).toBe("skipped");
  });

  it("signing back in after signing out is that one step, with no tour after it", () => {
    let t = first({ signIn: true, only: true });
    expect(lineFor(t)).toEqual({ id: "signin-again", text: "Sign in to carry on.", sub: "Everything you set up is still here." });
    t = run(t, { type: "sign_in" }, { type: "signed_in", welcome: "You're on the Pro plan." }, { type: "ready", demo: false });
    expect([t.step, t.ended]).toEqual(["code", "finished"]);
    t = run(first({ signIn: true, only: true }), { type: "no_code" }, { type: "next" });
    expect([t.step, t.ended]).toEqual(["code", "skipped"]);
    expect(begin({ only: true }).only).toBe(false); // "only" means only the step before the tour
  });

  it("keeps its lines free of em dashes, emoji and jargon", () => {
    const moments = [first(), first({ offline: true }), first({ signIn: true, only: true }), run(first(), { type: "sign_in" }), run(first(), { type: "signed_in", welcome: "Your 7-day trial has 7 days left." }), run(first(), { type: "no_code" })];
    for (const t of moments) expect(spoken(lineFor(t)!)).not.toMatch(/[—–]|\p{Extended_Pictographic}|token|OAuth|webhook/u);
  });
});

describe("lights off: the opening", () => {
  it("says nothing while the lights go down and the firefly flies in, then its first line", () => {
    expect(lineFor(begin())).toBeNull();
    expect(lineFor(run(begin(), wait(T.land - 100)))).toBeNull();
    const landed = run(begin(), wait(T.land));
    expect([landed.step, landed.phase]).toEqual(["arrival", "fly"]);
    expect(spoken(lineFor(landed)!)).toBe("I turned the lights down. Only for a minute. Everything under me stays exactly as it is.");
    expect(lineFor(run(begin({ code: true }), wait(T.land)))?.id).toBe("lights"); // the same before the sign-in
    expect(run(landed, wait(T.fly)).phase).toBe("hello");
  });

  it("names the app in front on screen, and never in what is sent to be spoken", () => {
    const t = run(begin({ front: "Excel" }), wait(T.land));
    expect(lineFor(t)?.sub).toBe("Only for a minute. That's Excel under me, and I'll leave it exactly as it is.");
    expect(spoken(lineFor(t)!)).toBe("I turned the lights down. Only for a minute. Everything under me stays exactly as it is.");
    expect(spoken(lineFor(t)!)).not.toContain("Excel");
  });

  it("waits for its first line to be said, and Enter still goes straight on", () => {
    const t = run(begin(), wait(T.land), wait(T.fly, true));
    expect(t.phase).toBe("fly"); // still speaking
    expect(run(t, wait(100)).phase).toBe("hello");
    expect(run(begin(), wait(T.land), { type: "next" }).phase).toBe("ask");
    expect(run(begin({ code: true, signIn: true }), wait(T.land), { type: "next" }).phase).toBe("signin");
  });

  it("makes no speech about the lights when it is only signing back in", () => {
    const only = begin({ code: true, signIn: true, only: true });
    expect(lineFor(run(only, wait(T.land - 100)))).toBeNull();
    expect(run(only, wait(T.land)).phase).toBe("signin");
  });
});

describe("lights off: their name, written in light", () => {
  const named = () => run(begin(), { type: "next" }, { type: "name", name: "Sam" });

  it("holds the talk line back while the name is written, and no longer", () => {
    let t = named();
    expect([t.step, t.phase, writing(t)]).toEqual(["talk", "wait", true]);
    expect(showing(t)).toBeNull();
    expect(lineFor(t)?.id).toBe("talk"); // the line is the same: it only waits
    t = run(t, wait(T.written - 100));
    expect(writing(t)).toBe(true);
    t = run(t, wait(100));
    expect([writing(t), showing(t)?.id]).toEqual([false, "talk"]);
  });

  it("steps aside at once if they start talking, and does not come back", () => {
    let t = run(named(), wait(800), { type: "keys", down: true });
    expect([writing(t), showing(t)?.id]).toEqual([false, "talk"]);
    t = run(t, { type: "keys", down: false });
    expect(writing(t)).toBe(false);
    expect(run(named(), { type: "heard", text: "hello" }).phase).toBe("answered"); // their hello is never lost to it
  });

  it("writes nothing when there is no name", () => {
    expect(writing(run(begin(), { type: "next" }, { type: "name", name: "  " }))).toBe(false);
    expect(writing(run(begin(), { type: "next" }, { type: "next" }))).toBe(false);
    expect(writing(run(begin(), { type: "skip_step" }))).toBe(false);
  });

  it("shows their own words back to them", () => {
    expect(run(named(), { type: "heard", text: " hello there " }).said).toBe("hello there");
    let t = run(named(), { type: "heard", text: "hi" }, wait(T.talkAnswered));
    expect([t.step, t.said]).toEqual(["screen", ""]); // a new step starts clean
    t = run(t, { type: "asked", text: "what is this?" });
    expect(t.said).toBe("what is this?");
  });
});

describe("lights off: the first Allow, rehearsed", () => {
  const ask = () => run(at("demos"), { type: "demo", demo: "tidy" });

  it("asks before it tidies, and waits", () => {
    let t = ask();
    expect([t.phase, t.demo, lineFor(t)?.text]).toEqual(["allow", "tidy", "First, I ask."]);
    t = run(t, wait(30_000), { type: "next" });
    expect(t.phase).toBe("allow"); // Enter is not an answer: the card's own buttons are
  });

  it("Allow plays it; Don't leaves everything as it was", () => {
    const yes = run(ask(), { type: "allow", yes: true });
    expect([yes.phase, yes.demo, lineFor(yes)?.text]).toEqual(["play", "tidy", "Done."]);
    expect(run(yes, wait(T.demo)).phase).toBe("pick");
    const no = run(ask(), { type: "allow", yes: false });
    expect([no.phase, lineFor(no)?.text, lineFor(no)?.sub]).toEqual(["declined", "Left exactly as it was.", "Don't always means don't."]);
    expect([run(no, wait(T.declined)).phase, run(no, wait(T.declined)).demo]).toEqual(["pick", null]);
    expect(run(no, { type: "next" }).phase).toBe("pick");
  });

  it("left alone, it goes back to the three as if they had said Don't", () => {
    const t = run(ask(), wait(T.allow));
    expect([t.step, t.phase, t.demo]).toEqual(["demos", "pick", null]);
  });

  it("an answer with no card in front of it changes nothing", () => {
    const t = at("demos");
    expect(run(t, { type: "allow", yes: true })).toBe(t);
    expect(run(run(t, { type: "demo", demo: "build" }), { type: "allow", yes: false }).phase).toBe("play");
  });

  it("each demo has its own line while it plays", () => {
    expect(lineFor(run(at("demos"), { type: "demo", demo: "explain" }))?.id).toBe("demo-explain");
    expect(lineFor(run(at("demos"), { type: "demo", demo: "build" }))?.text).toBe("Sketch builds it.");
  });
});

describe("lights off: Google, later", () => {
  it("Maybe later says the rooms stay dark, then moves on", () => {
    let t = run(at("google"), { type: "next" });
    expect([t.step, t.phase, lineFor(t)?.text]).toEqual(["google", "later", "They stay dark until you say."]);
    expect(run(t, wait(T.later)).step).toBe("browser");
    expect(run(t, { type: "next" }).step).toBe("browser");
    expect(run(t, { type: "skip_step" }).step).toBe("browser");
    t = run(at("google"), { type: "next", done: true }); // connected before the tour: nothing to say
    expect(t.step).toBe("browser");
  });
});

describe("lights off: the new lines", () => {
  it("are plain: no em dash, no emoji, no jargon, and short enough to be spoken", () => {
    const moments = [
      run(begin(), wait(T.land)), run(begin({ front: "Excel" }), wait(T.land)), run(at("google"), { type: "next" }),
      run(at("demos"), { type: "demo", demo: "tidy" }), run(at("demos"), { type: "demo", demo: "tidy" }, { type: "allow", yes: true }), run(at("demos"), { type: "demo", demo: "tidy" }, { type: "allow", yes: false }),
      run(at("demos"), { type: "demo", demo: "explain" }), run(at("demos"), { type: "demo", demo: "build" }), run(at("demos"), { type: "demo", demo: "draw" }), at("browser"), run(at("browser"), { type: "add_browser" }), run(at("browser"), { type: "paired" }), run(begin({ code: true, signIn: true }), { type: "next" }, { type: "sign_in" }),
    ];
    for (const t of moments) {
      const l = lineFor(t)!;
      expect(`${l.text} ${l.sub ?? ""} ${spoken(l)}`).not.toMatch(/[—–]|\p{Extended_Pictographic}|token|OAuth|permission/u);
      expect(spoken(l).length, l.id).toBeLessThanOrEqual(240); // the brain voices no more than this
    }
  });
});

describe("the dim", () => {
  it("lifts while they ask about their screen and when the tour lands", () => {
    expect(screenClear(at("screen"))).toBe(true);
    expect(screenClear(at("about"))).toBe(false);
    expect(screenClear(at("landing"))).toBe(true); // from its first moment
    expect(screenClear(run(at("landing"), wait(T.rise)))).toBe(true);
    expect(screenClear(begin())).toBe(false);
  });
});

describe("the landing", () => {
  it("never waits for the last line to be said", () => {
    // A voice from the cloud arrives late and talks for a while. Every other phase is held
    // for its line; the landing is the end, and the screen is theirs again on time.
    let t = at("landing");
    expect([t.step, t.phase]).toEqual(["landing", "rise"]);
    t = run(t, wait(T.rise, true));
    expect(t.phase).toBe("glow");
    t = run(t, wait(T.glow, true));
    expect(t.ended).toBe("finished");
    // In small ticks, as the overlay sends them: over within the two timers, to the tick.
    let slow = at("landing");
    let ms = 0;
    while (!slow.ended && ms < 60_000) {
      slow = reduce(slow, wait(100, true));
      ms += 100;
    }
    expect(ms).toBe(T.rise + T.glow);
  });

  it("is where Carry on goes, at once", () => {
    const t = run(at("demos"), { type: "next" });
    expect([t.step, t.phase, t.elapsed]).toEqual(["landing", "rise", 0]);
    expect(screenClear(t)).toBe(true);
  });

  it("still holds an earlier line that is being said", () => {
    const hello = run(begin(), wait(T.fly), wait(T.hello, true));
    expect(hello.phase).toBe("hello");
  });
});
