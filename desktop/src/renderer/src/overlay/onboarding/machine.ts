/**
 * The first-run tour as a step machine: a plain reducer, so its order, its timeouts and every
 * way out can be tested without a screen (machine.test.ts). Onboarding.tsx feeds it what
 * happens (a key held, words heard, a clock tick) and draws what it says.
 *
 * It is staged as "Lights off": the desktop dims, the firefly is the only light, and every step
 * that gets done leaves a lamp lit (lights.ts turns this machine's state into the dim, the lamps
 * and the pools of light).
 *
 *   code     only for someone who needs it (needsCode), before the tour itself. When the server
 *            has sign-in on: "Continue with Google" (and a small "I have an invite code").
 *            Otherwise, as before: "First, your invite code."
 *   arrival  the lights go down, the firefly flies in, says hello, asks what to call them
 *   talk     their name is written in light; then "Hold Ctrl and Alt, and say hello": their
 *            first words, answered by name
 *   screen   "point me at something": one real question about their screen (in demo mode,
 *            where the brain is scripted, one honest line instead)
 *   about    "Let me get to know you": Pyxi looks around the PC, if they say so, and what it
 *            picked up is on the card, each with a tick; two taps more, and the form details
 *            are folded away for whoever wants them
 *   google   connect Google, or maybe later; connected, their own day is on the card
 *   browser  add Pyxi to their browser: one press, one paste
 *   demos    four tiny demos to tap, or skip; "Tidy my desktop" rehearses the first Allow
 *   landing  the lights come back on at once; the firefly flies up into the notch
 *
 * Every step can be skipped (Esc), the whole tour can be skipped from any step, and nothing
 * waits forever: a step that needs them offers "Next" after a while.
 */

export type Step = "code" | "arrival" | "talk" | "screen" | "about" | "google" | "browser" | "demos" | "landing";
/** The tour itself. The invite code step ("code") comes before it, for those who need one. */
export const STEPS: Step[] = ["arrival", "talk", "screen", "about", "google", "browser", "demos", "landing"];

export type Phase =
  // code: the box, asking the beta server, "You're in." (the brain restarts), going on without one
  | "enter" | "joining" | "joined" | "without"
  // code, when the server has sign-in on: the button, Google's page open in the browser, and
  // the server not reached at all ("Try again")
  | "signin" | "browser" | "offline"
  // arrival (and "fly" opens the code step when there is one)
  | "fly" | "hello" | "ask"
  // talk and screen ("demo": the scripted brain can't answer about their screen, and says so)
  | "wait" | "working" | "answered" | "demo"
  // about ("look": may I look around? "looking": it is)
  | "look" | "looking" | "form" | "saving" | "thanks" | "underage"
  // google ("later": "They stay dark until you say.")
  | "offer" | "connecting" | "connected" | "later"
  // browser ("add": which one; "adding": its page is open and the code is copied; "paired")
  | "add" | "adding" | "paired"
  // demos ("allow": the rehearsed Allow card is waiting; "declined": they pressed Don't)
  | "pick" | "play" | "allow" | "declined"
  // landing
  | "rise" | "glow";

export type Ending = "finished" | "skipped" | "underage" | "failed";
export type Demo = "explain" | "draw" | "build" | "tidy";
export const DEMOS: Demo[] = ["explain", "draw", "build", "tidy"];

export interface Tour {
  step: Step;
  phase: Phase;
  /** What they asked to be called ("" when they skipped it). */
  name: string;
  /** Milliseconds in this phase (not counted while Pyxi is still speaking a line that ends it). */
  elapsed: number;
  /** The quiet way on ("or double-tap Ctrl to type", "Next") is showing. */
  hint: boolean;
  /** The talk keys are held right now. */
  keys: boolean;
  /** Their words were not made out: ask once more. */
  again: boolean;
  demo: Demo | null;
  played: Demo[];
  /** Demo mode: no invite code and no key, so the brain is scripted and can't really answer. */
  demoMode: boolean;
  /** Why the invite code (or the sign-in) did not work, in the server's own words. */
  note: string;
  /** The server's /api/config: it offers "Continue with Google"; it still takes invite codes. */
  signIn: boolean;
  inviteCodes: boolean;
  /** The server could not be asked: nothing to offer until it can ("Try again"). */
  offline: boolean;
  /** Only this step, no tour after it: they signed out, and are signing back in. */
  only: boolean;
  /** Said once, under "You're in.": "7-day trial, 7 days left." */
  welcome: string;
  /** Set once: the tour is over, and how. */
  ended: Ending | null;
  /** It opened with the step before the tour (so that step has a lamp too). */
  withCode: boolean;
  /** The steps that were done (each has a lit lamp), and the ones passed by (an unlit one). */
  lit: Step[];
  passed: Step[];
  /** How long the talk keys have been held, in milliseconds: their voice brings the room up.
   * It falls back again once they let go. */
  held: number;
  /** Their name has been written in light (or they began to talk instead of watching). */
  written: boolean;
  /** Their own words, as heard: shown back to them in the voice bar. */
  said: string;
  /** They typed their hello: "I can hear you" would not be true. */
  typed?: boolean;
  /** They asked for the lights to come up (to use something under the tour): the dim is off
   * until the next step, or until they come back to the tour. */
  up: boolean;
  /** The app in front when the tour began, when it is one that is safe to name (title.ts). */
  front: string;
  /** The brain can look around this PC to get to know them (signed in, not asked before). */
  canLook: boolean;
  /** How many things the look picked up (0: nothing, or no look). */
  found: number;
}

export type TourEvent =
  /** The clock. `speaking`: one of Pyxi's lines is still being said. */
  | { type: "tick"; ms: number; speaking?: boolean }
  /** The invite code step: sent, refused (with the reason), accepted, "I don't have one". */
  | { type: "join" }
  | { type: "join_failed"; message: string }
  | { type: "joined" }
  | { type: "no_code" }
  /** What the server offers (asked again after "Try again"). */
  | { type: "config"; signIn: boolean; inviteCodes: boolean; offline: boolean }
  /** Continue with Google: pressed, did not finish (with why; "" when they cancelled), done. */
  | { type: "sign_in" }
  | { type: "sign_in_failed"; message: string }
  | { type: "signed_in"; welcome: string }
  /** The small links between the two ways in. */
  | { type: "use_code" }
  | { type: "use_sign_in" }
  /** The brain is ready for the tour itself (back from its restart after a join). */
  | { type: "ready"; demo: boolean; look?: boolean }
  | { type: "name"; name: string }
  | { type: "keys"; down: boolean }
  /** Their words in the talk step, as the brain heard them ("" when it could not). */
  | { type: "heard"; text: string; typed?: boolean }
  /** A real turn began (their question, when the brain says what it was), and ended. */
  | { type: "asked"; text?: string }
  | { type: "answered" }
  /** "Have a look", and what it picked up. */
  | { type: "look" }
  | { type: "found"; n: number }
  /** Add Pyxi to a browser: its page is open; the browser is paired. */
  | { type: "add_browser" }
  | { type: "paired" }
  /** The about card was sent. `told: false`: nothing was filled in, so its lamp stays unlit. */
  | { type: "submit"; told?: boolean }
  | { type: "saved" }
  | { type: "underage" }
  | { type: "connect" }
  | { type: "connected" }
  | { type: "demo"; demo: Demo }
  /** The rehearsed Allow card: Allow, or Don't. */
  | { type: "allow"; yes: boolean }
  /** The lights, on demand: up to use what is under the tour, down again to carry on. */
  | { type: "lights"; up: boolean }
  /** Enter, or the step's own way on. `done`: the step was already done (Google was connected
   * before the tour), so its lamp is lit. */
  | { type: "next"; done?: boolean }
  /** Esc: leave this step. */
  | { type: "skip_step" }
  | { type: "skip_tour" }
  | { type: "fail" };

/** How long things take, in milliseconds. */
export const T = {
  land: 1500, // the lights go down and the firefly flies in: then it speaks
  fly: 5600, // its way in, and its first line: "I turned the lights down."
  hello: 3400, // "Hi. I'm Pyxi. I live in the corner of your screen."
  written: 3600, // their name, written in light, before the talk step's own line
  talkHint: 12000, // then: "or double-tap Ctrl to type", and Next
  talkAnswered: 3000, // "Hello, Sam. I can hear you."
  screenHint: 15000,
  screenWorking: 45000, // a real turn that never ends is not waited for
  screenAnswered: 4500,
  saving: 4000, // the brain not answering "saved" never holds the tour
  thanks: 1500,
  underage: 9000,
  looking: 50000, // the look around; no answer by then and the card comes up without one
  connected: 7000, // their day is on the card: time to read it
  paired: 3200,
  later: 2600, // "They stay dark until you say."
  demo: 5200,
  allow: 60000, // the rehearsed Allow card, left alone: back to the three, as if they said Don't
  declined: 3200, // "Left exactly as it was."
  rise: 3400, // up into the notch, with something to try first
  glow: 2400,
  maxSpeaking: 15000, // a line still being said holds a phase this long at most
  joining: 25000, // the beta server not answering never holds the code step
  restart: 90000, // "You're in.": the brain restarts; one that never comes back ends the tour
  screenDemo: 6000, // "That one needs your invite code."
  signIn: 330000, // Google's page left open: the brain gives up at five minutes, this just after
  voiceFull: 3000, // held this long, their voice has brought the room all the way up
} as const;

export const SIGN_IN_SLOW = "The sign-in took too long. Try again.";

/** Is the invite code asked for first? Only from someone who needs one: they could join, have
 * not, and have no AI key of their own on this PC. Never in the developer build. */
export function needsCode(beta: { joined: boolean; can_join: boolean; own_key?: boolean } | null | undefined, dev: boolean): boolean {
  return !dev && !!beta && beta.can_join && !beta.joined && !beta.own_key;
}

export function begin(opts: { code?: boolean; demo?: boolean; signIn?: boolean; inviteCodes?: boolean; offline?: boolean; only?: boolean; front?: string; look?: boolean } = {}): Tour {
  return {
    step: opts.code ? "code" : "arrival", phase: "fly", name: "", elapsed: 0, hint: false, keys: false, again: false, demo: null, played: [], demoMode: !!opts.demo, note: "",
    signIn: !!opts.signIn, inviteCodes: opts.inviteCodes ?? true, offline: !!opts.offline, only: !!opts.only && !!opts.code, welcome: "", ended: null,
    withCode: !!opts.code, lit: [], passed: [], held: 0, written: false, said: "", up: false, front: opts.front ?? "",
    canLook: !!opts.look, found: 0,
  };
}

/** Where the code step opens: the server not reached, "Continue with Google", or the invite code. */
function firstWay(t: Tour): Phase {
  return t.offline ? "offline" : t.signIn ? "signin" : "enter";
}

/** Past the code step: on into the tour, or (signing back in, no tour) over. */
function through(t: Tour, how: Ending): Tour {
  return t.only ? { ...t, ended: how } : arrive(t);
}

const FIRST_PHASE: Record<Step, Phase> = { code: "fly", arrival: "fly", talk: "wait", screen: "wait", about: "form", google: "offer", browser: "add", demos: "pick", landing: "rise" };

function enter(t: Tour, step: Step): Tour {
  // A scripted brain would only pretend to look at their screen: it says so instead.
  const first = step === "screen" && t.demoMode ? "demo" : step === "about" && t.canLook ? "look" : FIRST_PHASE[step];
  return { ...t, step, phase: first, elapsed: 0, hint: false, again: false, demo: null, held: 0, said: "", up: false };
}

/** Was this step done, as it stands now? (Else leaving it is passing it by.) */
function done(t: Tour): boolean {
  switch (t.step) {
    case "code": return t.phase === "joined";
    case "talk": return t.phase === "answered";
    case "screen": return t.phase === "working" || t.phase === "answered";
    case "about": return t.phase === "saving" || t.phase === "thanks";
    case "google": return t.phase === "connected";
    case "browser": return t.phase === "paired";
    case "demos": return t.played.length > 0;
    default: return false; // arrival is done by giving a name; the landing has no lamp
  }
}

/** Leaving this step: its lamp is lit, or stays unlit. Marked once (the first word stands). */
function mark(t: Tour, lit: boolean): Tour {
  if (t.step === "landing" || t.lit.includes(t.step) || t.passed.includes(t.step)) return t;
  return lit ? { ...t, lit: [...t.lit, t.step] } : { ...t, passed: [...t.passed, t.step] };
}

/** From the code step into the tour: the firefly is already here, so it says hello at once. */
function arrive(t: Tour): Tour {
  return { ...enter(mark(t, done(t)), "arrival"), phase: "hello", note: "" };
}

function phase(t: Tour, to: Phase): Tour {
  return { ...t, phase: to, elapsed: 0, held: 0 };
}

/** The step after this one. */
function onward(t: Tour, lit: boolean = done(t)): Tour {
  if (t.step === "code") return arrive(t);
  const i = STEPS.indexOf(t.step);
  return i < STEPS.length - 1 ? enter(mark(t, lit), STEPS[i + 1]) : { ...t, ended: "finished" };
}

/** One line, at most 40 characters: what they typed, tidied. */
export function tidyName(raw: string): string {
  return raw.replace(/\s+/g, " ").trim().slice(0, 40).trim();
}

/** Phases that end by themselves once their time is up (and the line has been said). */
function timeout(t: Tour): number | null {
  switch (`${t.step}/${t.phase}`) {
    case "code/fly": return t.only ? T.land : T.fly; // signing back in: no speech about the lights
    case "arrival/fly": return T.fly;
    case "code/joining": return T.joining;
    case "code/joined": return T.restart;
    case "code/browser": return T.signIn;
    case "arrival/hello": return T.hello;
    case "talk/answered": return T.talkAnswered;
    case "screen/demo": return T.screenDemo;
    case "screen/working": return T.screenWorking;
    case "screen/answered": return T.screenAnswered;
    case "about/looking": return T.looking;
    case "about/saving": return T.saving;
    case "about/thanks": return T.thanks;
    case "about/underage": return T.underage;
    case "google/connected": return T.connected;
    case "google/later": return T.later;
    case "browser/paired": return T.paired;
    case "demos/play": return T.demo;
    case "demos/allow": return T.allow;
    case "demos/declined": return T.declined;
    case "landing/rise": return T.rise;
    case "landing/glow": return T.glow;
    default: return null;
  }
}

function timedOut(t: Tour): Tour {
  switch (`${t.step}/${t.phase}`) {
    case "code/fly": return phase(t, firstWay(t));
    case "code/browser": return { ...phase(t, "signin"), note: SIGN_IN_SLOW };
    case "code/joining": return { ...phase(t, "enter"), note: "I couldn't get an answer. Check your internet and try again." };
    case "code/joined": return { ...t, ended: "failed" };
    case "arrival/fly": return phase(t, "hello");
    case "arrival/hello": return phase(t, "ask");
    case "screen/working": return phase(t, "answered");
    case "about/looking": return phase(t, "form");
    case "about/saving": return phase(t, "thanks");
    case "about/underage": return { ...t, ended: "underage" };
    case "demos/play":
    case "demos/allow":
    case "demos/declined": return { ...phase(t, "pick"), demo: null };
    case "landing/rise": return phase(t, "glow");
    case "landing/glow": return { ...t, ended: "finished" };
    default: return onward(t); // talk/answered, screen/demo, screen/answered, about/thanks, google/connected, google/later
  }
}

function tick(t: Tour, ms: number, speaking: boolean): Tour {
  const limit = timeout(t);
  const waiting = t.phase === "wait" && (t.step === "talk" || t.step === "screen");
  // Their voice brings the room up while the keys are down; it settles again after.
  const held = waiting && t.keys ? Math.min(T.voiceFull, t.held + ms) : Math.max(0, t.held - ms);
  // A line still being said holds the phase (its words are the point), but never for long.
  // Never the landing: the tour is over, and its last line is said as the room comes back
  // (a voice from the cloud arrives late and held the dark for some fifteen seconds).
  const next = { ...t, elapsed: t.elapsed + ms, held };
  const holds = speaking && limit !== null && next.elapsed < limit + T.maxSpeaking && t.phase !== "working" && t.phase !== "allow" && t.step !== "landing";
  if (limit !== null && next.elapsed >= limit && !holds) return timedOut(next);
  if (t.step === "talk" && t.phase === "wait" && !t.written && next.elapsed >= T.written) next.written = true;
  if (t.phase === "wait" && !t.hint && next.elapsed >= (t.step === "talk" ? T.talkHint : T.screenHint)) return { ...next, hint: true };
  return next;
}

export function reduce(t: Tour, e: TourEvent): Tour {
  if (t.ended) return t;
  switch (e.type) {
    case "tick":
      return tick(t, e.ms, !!e.speaking);
    case "fail":
      return { ...t, ended: "failed" };
    case "skip_tour":
      // A child's tour has already ended for its own reason.
      return { ...t, ended: t.phase === "underage" ? "underage" : "skipped" };
    case "keys":
      // Talking is coming back to the tour: the lights go down again, and the name steps aside.
      return { ...t, keys: e.down, written: t.written || (e.down && t.step === "talk"), up: e.down && (t.step === "talk" || t.step === "screen") ? false : t.up };
    case "lights":
      return t.up === e.up ? t : { ...t, up: e.up };
    case "join":
      return t.step === "code" && t.phase === "enter" ? { ...phase(t, "joining"), note: "" } : t;
    case "join_failed":
      // Their code stays in the box, with the reason under it: they can try again.
      return t.step === "code" && t.phase === "joining" ? { ...phase(t, "enter"), note: e.message } : t;
    case "joined":
      return t.step === "code" && t.phase !== "joined" ? { ...phase(t, "joined"), note: "" } : t;
    case "no_code":
      return t.step === "code" && (t.phase === "enter" || t.phase === "fly" || t.phase === "signin" || t.phase === "offline") ? { ...phase(t, "without"), note: "" } : t;
    case "config": {
      // The server's answer, asked again: only while nothing is under way.
      if (t.step !== "code" || !["fly", "offline", "signin", "enter"].includes(t.phase)) return t;
      const next = { ...t, signIn: e.signIn, inviteCodes: e.inviteCodes, offline: e.offline };
      if (t.phase === "fly") return next;
      // Still where they chose to be (typing a code), unless that way is gone.
      const stay = t.phase === "enter" && !e.offline && (e.inviteCodes || !e.signIn);
      return stay ? next : { ...phase(next, firstWay(next)), note: "" };
    }
    case "sign_in":
      return t.step === "code" && t.phase === "signin" ? { ...phase(t, "browser"), note: "" } : t;
    case "sign_in_failed":
      return t.step === "code" && t.phase === "browser" ? { ...phase(t, "signin"), note: e.message } : t;
    case "signed_in":
      return t.step === "code" && t.phase !== "joined" ? { ...phase(t, "joined"), note: "", welcome: e.welcome } : t;
    case "use_code":
      return t.step === "code" && t.phase === "signin" && t.inviteCodes ? { ...phase(t, "enter"), note: "" } : t;
    case "use_sign_in":
      return t.step === "code" && t.phase === "enter" && t.signIn ? { ...phase(t, "signin"), note: "" } : t;
    case "ready":
      return t.step === "code" ? through({ ...t, demoMode: e.demo, canLook: e.look ?? t.canLook }, "finished") : t;
    case "name": {
      if (t.step !== "arrival") return t;
      const name = tidyName(e.name);
      return { ...enter(mark({ ...t, name }, !!name), "talk"), written: !name };
    }
    case "heard":
      if (t.step !== "talk" || t.phase !== "wait") return t;
      return e.text.trim() ? { ...phase({ ...t, again: false }, "answered"), said: e.text.trim(), typed: !!e.typed } : { ...t, again: true, hint: true, held: 0 };
    case "asked":
      return t.step === "screen" && t.phase === "wait" ? { ...phase(t, "working"), said: (e.text ?? "").trim() } : t;
    case "answered":
      return t.step === "screen" && t.phase === "working" ? phase(t, "answered") : t;
    case "look":
      return t.step === "about" && t.phase === "look" ? phase(t, "looking") : t;
    case "found":
      // Late is still welcome, while the card is up.
      return t.step === "about" && (t.phase === "looking" || t.phase === "form") ? { ...(t.phase === "looking" ? phase(t, "form") : t), found: e.n } : t;
    case "add_browser":
      return t.step === "browser" && t.phase === "add" ? phase(t, "adding") : t;
    case "paired":
      return t.step === "browser" && t.phase !== "paired" ? phase(t, "paired") : t;
    case "submit":
      // Nothing told: the card is passed by, whatever comes next.
      return t.step === "about" && t.phase === "form" ? phase(e.told === false ? mark(t, false) : t, "saving") : t;
    case "saved":
      return t.step === "about" && t.phase === "saving" ? phase(t, "thanks") : t;
    case "underage":
      return t.step === "about" && t.phase !== "underage" ? phase(t, "underage") : t;
    case "connect":
      return t.step === "google" && t.phase === "offer" ? phase(t, "connecting") : t;
    case "connected":
      return t.step === "google" && t.phase !== "connected" ? phase(t, "connected") : t;
    case "demo": {
      if (t.step !== "demos") return t;
      const played = t.played.includes(e.demo) ? t.played : [...t.played, e.demo];
      // Tidying is something Pyxi does: it asks first, here as everywhere.
      return { ...phase(t, e.demo === "tidy" ? "allow" : "play"), demo: e.demo, played };
    }
    case "allow":
      return t.step === "demos" && t.phase === "allow" ? phase(t, e.yes ? "play" : "declined") : t;
    case "next":
      if (t.phase === "underage") return { ...t, ended: "underage" };
      if (t.step === "code") return t.phase === "fly" ? phase(t, firstWay(t)) : t.phase === "without" ? through(t, "skipped") : t; // the box's own form sends the code
      if (t.step === "arrival" && t.phase !== "ask") return phase(t, "ask"); // straight to the question
      if (t.step === "arrival") return enter(mark(t, false), "talk"); // no name given
      if (t.step === "about" && t.phase === "look") return phase(t, "form"); // "I'll tell you myself"
      if (t.step === "about" && (t.phase === "form" || t.phase === "looking")) return t; // the card's own button submits it
      if (t.step === "google" && t.phase === "offer" && !e.done) return phase(t, "later"); // "Maybe later"
      if (t.step === "demos" && t.phase === "allow") return t; // the card's own buttons answer it
      if (t.step === "demos" && (t.phase === "play" || t.phase === "declined")) return { ...phase(t, "pick"), demo: null };
      if (t.step === "landing") return { ...t, ended: "finished" };
      return onward(t, e.done || done(t));
    case "skip_step":
      if (t.phase === "underage") return { ...t, ended: "underage" };
      // Esc on the code: first what going without one means, then on. Never while it is joining.
      // (Nor while Google's page is open: its own Cancel ends that.)
      if (t.step === "code") return t.phase === "without" ? through(t, "skipped") : t.phase === "joining" || t.phase === "joined" || t.phase === "browser" ? t : { ...phase(t, "without"), note: "" };
      if (t.step === "demos" && t.phase !== "pick") return { ...phase(t, "pick"), demo: null };
      if (t.step === "landing") return { ...t, ended: "finished" };
      return onward(t);
  }
}

export interface Line {
  /** Stable per line, so it is said once. */
  id: string;
  text: string;
  /** A second, smaller line under it. */
  sub?: string;
  /** What is spoken, when that is not what is shown: the shown line may name the app in
   * front, and that name never leaves this PC, not even to be turned into a voice. */
  say?: string;
}

const LIGHTS_SUB = "Only for a minute. Everything under me stays exactly as it is.";

/** What Pyxi is saying at this moment of the tour: shown in large type, and spoken. */
export function lineFor(t: Tour, keys: string[] = ["Ctrl", "Alt"]): Line | null {
  const hold = keys.length ? `Hold ${keys.join(" and ")}` : "Click the notch";
  const named = t.name ? `, ${t.name}` : "";
  switch (`${t.step}/${t.phase}`) {
    case "code/fly":
    case "arrival/fly":
      // The lights go down and the firefly flies in first. Signing back in gets no speech.
      if (t.only || t.elapsed < T.land) return null;
      return t.front
        ? { id: "lights", text: "I turned the lights down.", sub: `Only for a minute. That's ${t.front} under me, and I'll leave it exactly as it is.`, say: `I turned the lights down. ${LIGHTS_SUB}` }
        : { id: "lights", text: "I turned the lights down.", sub: LIGHTS_SUB };
    case "code/enter":
    case "code/joining": return { id: "code", text: "First, your invite code.", sub: "It came with your invitation. It lets me think." };
    case "code/signin": return t.only
      ? { id: "signin-again", text: "Sign in to carry on.", sub: "Everything you set up is still here." }
      : { id: "signin", text: "First, sign in.", sub: "Your 7-day trial starts when you do. No card needed." };
    case "code/browser": return { id: "signin-browser", text: "Finish in your browser.", sub: "Google's page opened on this PC. Pick your account there. I've put the lights back on for it." };
    case "code/offline": return { id: "signin-offline", text: "I can't reach Pyxi right now.", sub: "Check your internet, then try again." };
    case "code/joined": return { id: "code-joined", text: "You're in.", sub: t.welcome ? `${t.welcome} One moment while I get ready.` : "One moment while I get ready." };
    case "code/without": return { id: "code-without", text: "That's fine.", sub: t.signIn ? "I'll run as a demo until you sign in from Settings." : "I'll run as a demo until you enter a code in Settings." };
    case "screen/demo": return t.signIn
      ? { id: "screen-demo", text: "Next, you'd ask me about your screen.", sub: "That one needs you to sign in. You can do it in Settings any time." }
      : { id: "screen-demo", text: "Next, you'd ask me about your screen.", sub: "That one needs your invite code. You can add it in Settings any time." };
    case "arrival/hello": return { id: "hello", text: "Hi. I'm Pyxi.", sub: "I live in the corner of your screen." };
    case "arrival/ask": return { id: "ask-name", text: "What should I call you?" };
    case "talk/wait":
      return t.again
        ? { id: "talk-again", text: "I didn't catch that.", sub: `${hold}, and say hello once more.` }
        : { id: "talk", text: `${hold}, and say hello.` };
    case "talk/answered": return { id: "talk-answered", text: `Hello${named}.`, sub: t.typed ? "Got it. That's all it takes." : "I can hear you. That's all it takes." };
    case "screen/wait": return { id: "screen", text: "Now point me at something.", sub: `Hover anything on your screen, ${hold[0].toLowerCase()}${hold.slice(1)}, and ask what it is.` };
    case "screen/working": return { id: "screen-working", text: "Looking." };
    case "screen/answered": return { id: "screen-answered", text: "That's it.", sub: "Anything you can see, you can ask me about." };
    case "about/look": return { id: "about-look", text: `Let me get to know you${named}.`, sub: "So you never have to explain yourself. I have a look, you decide what I keep." };
    case "about/looking": return { id: "about-looking", text: "Having a look around.", sub: "Only at names. I'm not opening anything." };
    case "about/form": return t.found
      ? { id: "about-found", text: "Did I get it right?", sub: "Untick anything that's off. I only keep what you leave." }
      : { id: "about", text: "A few things about you,", sub: "so I can help." };
    case "about/saving":
    case "about/thanks": return { id: "about-thanks", text: `Thank you${named}.` };
    case "about/underage": return { id: "underage", text: "Pyxi is for people 13 and over.", sub: "I haven't kept anything you typed. Come back when you're older." };
    case "google/offer":
    case "google/connecting": return { id: "google", text: "Shall I keep an eye on your day?", sub: "Connect Google, and I know what's coming up and can work in your Docs, Sheets and Slides." };
    case "google/connected": return { id: "google-connected", text: "Connected.", sub: "Ask me about your day any time." };
    case "google/later": return { id: "google-later", text: "They stay dark until you say.", sub: "Settings, Connected accounts, any time." };
    case "browser/add": return { id: "browser", text: "Now, let me into your browser.", sub: "Then I can read a page, fill a form or draft a reply right in your tab, without taking your mouse." };
    case "browser/adding": return { id: "browser-adding", text: "Two presses and a paste.", sub: "Its page just opened. I've already copied your code." };
    case "browser/paired": return { id: "browser-paired", text: "We're in.", sub: "Ask me about any page you have open." };
    case "demos/pick": return { id: "demos", text: "A few things I can do.", sub: "Tap one, or carry on." };
    case "demos/allow": return { id: "demo-allow", text: "First, I ask.", sub: "I list exactly what I'd touch, and wait. Nothing moves until you say." };
    case "demos/declined": return { id: "demo-declined", text: "Left exactly as it was.", sub: "Don't always means don't." };
    case "demos/play":
      if (t.demo === "explain") return { id: "demo-explain", text: "I read it, so you don't have to.", sub: "A page, a contract, an error message. Anything you can see." };
      if (t.demo === "draw") return { id: "demo-draw", text: "I draw it while you watch.", sub: "Ask for a picture, in 3D if you like, and it appears in Paint." };
      if (t.demo === "build") return { id: "demo-build", text: "Sketch builds it.", sub: "Ask how something works, and you get a model to turn over. Not a paragraph." };
      if (t.demo === "tidy") return { id: "demo-tidy", text: "Done.", sub: "Six files, two folders. That is all Allow ever is: one plain question, and I wait." };
      return { id: "demos", text: "A few things I can do.", sub: "Tap one, or carry on." };
    case "landing/rise":
    case "landing/glow": return { id: "landing", text: "I'll be right here.", sub: `${hold} whenever you need me. Try: ${firstAsk(t)}` };
    default: return null;
  }
}

/** Something to ask first that will really work, from what they have just set up. */
export function firstAsk(t: Tour): string {
  if (t.lit.includes("google")) return "\u201cWhat's on my calendar this week?\u201d";
  if (t.lit.includes("browser")) return "\u201cSum up this page for me.\u201d";
  return "\u201cDraw me a 3D chess board.\u201d";
}

/** The words to speak for a line (the big line and the small one, as one sentence run). */
export function spoken(line: Line): string {
  return line.say ?? (line.sub ? `${line.text} ${line.sub}` : line.text);
}

/** Is their name being written in light right now? (The talk step's own line waits for it.) */
export function writing(t: Tour): boolean {
  return t.step === "talk" && t.phase === "wait" && !!t.name && !t.written && !t.again;
}

/** The line on screen: what `lineFor` says, except that nothing is said over the name while
 * it is being written. */
export function showing(t: Tour, keys: string[] = ["Ctrl", "Alt"]): Line | null {
  return writing(t) ? null : lineFor(t, keys);
}

/** Does this moment leave the screen clear (no dim), so they can use what is under it? */
export function screenClear(t: Tour): boolean {
  // Signing in to Google happens in their browser, under this: the dark hid the page and the
  // card sat on the list of accounts, so a tester could not see what to click.
  if (t.step === "google" && t.phase === "connecting") return true;
  if (t.step === "code" && t.phase === "browser") return true; // the same, signing in to Pyxi
  if (t.step === "browser" && t.phase === "adding") return true; // the store's page is under this
  // The landing: the lights are up from its first moment (lights.ts, dimFor).
  return (t.step === "screen" && t.phase !== "demo") || t.step === "landing";
}
