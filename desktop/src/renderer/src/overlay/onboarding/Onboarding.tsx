/**
 * The first-run tour, played on the user's real desktop: no setup window and no slides. It is
 * staged as "Lights off": the whole screen dims as if the lights were turned down, and one
 * firefly is the only light on it. Whatever it talks about, it lights; their voice brings the
 * room up; their name is written in light; each step that gets done leaves a lamp lit along the
 * top; and at the end the lights come back on at once and the firefly flies into the notch.
 * See machine.ts for the steps, lights.ts for the dim and the lights, dark.ts for the painter,
 * and docs/PRIVACY.md for what is kept.
 *
 * - It draws on one screen: the one the cursor is on when it starts. The others dim a little,
 *   evenly, with one line saying why (when this screen can tell them: see Elsewhere).
 * - Nothing here catches the mouse except its own cards (Interactive), so the PC stays usable:
 *   the dark is only painted, never in the way of a click. A click on anything under the tour
 *   brings the lights up; so does "Lights up".
 * - Every step can be skipped (Esc, "Skip step", or the step's own "Next"); "Skip tour" is always on it.
 * - Any error, or the brain going away, ends it quietly: the brain offers it again next start.
 * - The lines are always shown; the voice is extra (quiet, or no voice yet: captions carry it).
 * - Signing in happens in the browser, and Pyxi can't know which window that is: the lights
 *   come up on this screen for it, and the firefly and the lamps stay.
 */
import { Component, type FormEvent, type ReactNode, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { bridge, cursorToLocal, keysOf, onThisDisplay, toLocal } from "../../shared/bridge";
import type { ConnectorStatus, OnboardingEnding } from "../../shared/protocol";
import { useAccount } from "../../shared/account";
import { trusted } from "../../shared/trusted";
import { STUCK_MS, STUCK_WORDS } from "../../shared/connectWait";
import { brain } from "../../shared/socket";
import { Interactive } from "../Interactive";
import { isPrimary, useOverlay, voice } from "../store";
import { Dark } from "./dark";
import { arc, aside, DAWN, dimFor, flightMs, flyHome, flyTarget, lampRow, lampWords, lightsFor, namePlan, nameReveal, nameSize, ownFirefly, type Point, type Rect, type Seen, stagePlace, telling, unitDelays } from "./lights";
import { begin, type Demo, DEMOS, type Line, needsCode, reduce, showing, spoken, type Step, type Tour, type TourEvent, writing } from "./machine";
import { safeTitle } from "./title";
import { type About, birthdayFromIso, details, EMPTY_ABOUT, JAR_FULL, lights, LIKES, MONTHS, postalCode, postalNote, problems, tooYoung, USES } from "./validate";
import "./onboarding.css";

const TICK_MS = 100;
const START_DELAY_MS = 1200; // after the brain says hello: let the app settle first
const LEAVE_MS = 700; // the fade once it has ended
/** Lines that are shown but not spoken (Pyxi is listening or answering then). */
const UNSPOKEN = new Set(["screen-working", "about-thanks", "code-joined", "signin-browser"]);
const VOICE_OWNER = "tour";
/** "Start the tour": with the invite code first, for someone who needs one (never in the
 * developer build, as in Settings). The brain has the last word on it. */
const askToStart = () => brain.send({ type: "onboarding", action: "start", code: needsCode(useOverlay.getState().beta, import.meta.env.DEV) });
const query = new URLSearchParams(location.search);
/** It starts by itself in the app. A browser preview (used by checks and recordings against a
 * brain with an empty data folder) only does when asked: ?tour=1. */
const AUTO = bridge.electron || query.get("tour") === "1";

type Have = Partial<Record<"first_name" | "email" | "date_of_birth" | "postal_code", string>>;
/** What the step before the tour offers (the server's /api/config, through the brain). */
type Way = { signIn: boolean; inviteCodes: boolean; offline: boolean; only: boolean };
/** What is left of their day, and the browsers Pyxi can be added to (null: not heard yet). */
type Today = { title: string; time: string }[] | null;
type Browsers = { key: string; name: string }[] | null;

/**
 * Things the tour can use when the app gives them, and does without when it does not (the
 * installed app has them: main/frontWindow.ts; an older preload or a browser preview may not).
 *  - foregroundTitle: the title of the window in front, read on this PC by the app itself, for
 *    the first line. Without it the first line is the general one.
 *  - screenCovered / onScreenCovered: something Pyxi can't draw over is in front (a full-screen
 *    game, say), so the dark would only cover part of what they see. Without it the tour can't
 *    tell, and dims as usual.
 */
type Extras = {
  foregroundTitle?: () => Promise<string | null>;
  warmForegroundTitle?: () => void;
  screenCovered?: () => Promise<boolean>;
  onScreenCovered?: (fn: (covered: boolean) => void) => () => void;
  /** The same word as the BroadcastChannel below, carried by the app between its windows. */
  tourRoom?: (level: number) => void;
  onTourRoom?: (fn: (level: number) => void) => () => void;
};
const extras = bridge as unknown as Extras;

/** The app in front, when it is one that is safe to name (title.ts decides). Asked of this PC
 * only, and never waited for long. */
async function frontApp(): Promise<string> {
  // A browser preview has no window in front: ?front= stands in, for checks.
  if (!bridge.electron) return safeTitle(query.get("front"));
  if (!extras.foregroundTitle) return "";
  try {
    return safeTitle(await Promise.race([extras.foregroundTitle(), new Promise<null>((done) => window.setTimeout(() => done(null), 300))]));
  } catch {
    return "";
  }
}

/** Where the cursor last was on this screen (null: on another one), and whether we ever heard. */
const pointer: { at: [number, number] | null; heard: boolean } = { at: null, heard: false };
const pointerMoved = new Set<(at: [number, number] | null) => void>();
bridge.onCursor((p) => {
  pointer.heard = true;
  pointer.at = cursorToLocal(p);
  pointerMoved.forEach((fn) => fn(pointer.at));
});

/** The screen the tour plays on tells the others how dark it is, so they can dim with it. */
const ROOM = "pyxi-tour-room";
const ROOM_BEAT_MS = 1500;
function room(): BroadcastChannel | null {
  try {
    return new BroadcastChannel(ROOM);
  } catch {
    return null; // no such thing here: the other screens stay as they are
  }
}

function useReducedMotion(): boolean {
  const [reduced, setReduced] = useState(() => matchMedia("(prefers-reduced-motion: reduce)").matches);
  useEffect(() => {
    const q = matchMedia("(prefers-reduced-motion: reduce)");
    const heard = () => setReduced(q.matches);
    q.addEventListener("change", heard);
    return () => q.removeEventListener("change", heard);
  }, []);
  return reduced;
}

export function Onboarding() {
  const [run, setRun] = useState<{ id: number; have: Have; look: boolean; code: boolean; way: Way; front: string } | null>(null);
  const runs = useRef(0);
  const asked = useRef(false);
  const askedSignIn = useRef(false);
  const due = useOverlay((s) => s.tourDue);
  const askSignIn = useAccount((s) => !!s.account?.ask_sign_in);

  // The brain says the tour is due (it waits for the brain: no hello, no tour). The main screen
  // asks for it, once.
  useEffect(() => {
    if (!due || !isPrimary || asked.current || !AUTO) return;
    asked.current = true;
    extras.warmForegroundTitle?.(); // so the window in front can be named within its moment
    window.setTimeout(askToStart, START_DELAY_MS);
  }, [due]);

  // They signed out (or the sign-in ran out) after the tour was over: only the sign-in step.
  useEffect(() => {
    if (!askSignIn) askedSignIn.current = false;
    if (!askSignIn || due || !isPrimary || askedSignIn.current || !AUTO) return;
    askedSignIn.current = true;
    window.setTimeout(() => brain.send({ type: "onboarding", action: "signin" }), START_DELAY_MS);
  }, [askSignIn, due]);

  useEffect(
    () =>
      brain.on((e) => {
        if (e.type !== "onboarding" || e.event !== "start") return;
        // It plays on the screen the cursor is on (the main one when nobody knows).
        const mine = pointer.heard ? pointer.at !== null : isPrimary;
        if (!mine) return;
        const way: Way = { signIn: !!e.sign_in, inviteCodes: e.invite_codes ?? true, offline: !!e.offline, only: !!e.only };
        const start = { have: e.have ?? {}, look: !!e.look, code: !!e.code && !e.replay, way };
        // What is in front, for its first line (asked on this PC; a moment at most).
        void frontApp().then((front) => setRun((now) => now ?? { id: ++runs.current, ...start, front }));
      }),
    [],
  );

  if (!run) return <Elsewhere />;
  const over = (how: OnboardingEnding, tell: boolean) => {
    if (tell) brain.send({ type: "onboarding", action: "finish", how });
    // A tour that ran to its end leaves its last line to be said out: the lights are already
    // up and the screen is theirs again, and "whenever you need me" is worth hearing whole.
    if (how !== "finished") voice.stop(VOICE_OWNER);
    bridge.releaseFocus();
    useOverlay.setState({ touring: false, tourFirefly: false });
    setRun(null);
  };
  return (
    <Guard key={run.id} onError={() => over("failed", true)}>
      <Play have={run.have} look={run.look} code={run.code} way={run.way} front={run.front} onOver={over} />
    </Guard>
  );
}

/** Anything thrown while drawing the tour ends it quietly; the app is never in its way. */
class Guard extends Component<{ children: ReactNode; onError: () => void }, { broken: boolean }> {
  state = { broken: false };
  static getDerivedStateFromError() {
    return { broken: true };
  }
  componentDidCatch(error: unknown) {
    console.warn("the tour stopped", error);
    this.props.onError();
  }
  render() {
    return this.state.broken ? null : this.props.children;
  }
}

/**
 * A screen the tour is not playing on. When the playing screen says how dark its room is, this
 * one dims with it, evenly and a little less, and says why in one line: the lights go down in
 * the whole room, not on one monitor. It never catches the mouse, and it lifts by itself the
 * moment the playing screen stops saying so (the tour ended, or went away). When it hears
 * nothing at all, it stays exactly as it is.
 */
function Elsewhere() {
  const touring = useOverlay((s) => s.touring);
  const [level, setLevel] = useState(0);
  useEffect(() => {
    if (!touring) {
      setLevel(0);
      return undefined;
    }
    // Heard two ways, and either is enough: a BroadcastChannel (when the app's windows share
    // one) and the app's own relay between its windows (main process, "tour-room").
    const ch = room();
    let stale = 0;
    const hear = (said: unknown) => {
      const heard = typeof said === "number" && Number.isFinite(said) ? Math.max(0, Math.min(1, said)) : 0;
      setLevel(heard);
      window.clearTimeout(stale);
      stale = window.setTimeout(() => setLevel(0), ROOM_BEAT_MS * 3);
    };
    if (ch) ch.onmessage = (e: MessageEvent<{ level?: number }>) => hear(e.data?.level);
    const off = extras.onTourRoom?.(hear);
    return () => {
      window.clearTimeout(stale);
      ch?.close();
      off?.();
    };
  }, [touring]);
  if (!touring && level === 0) return null;
  const dim = Math.min(0.62, level * 0.75);
  return (
    <div className={`ob-far ${dim > 0 ? "on" : ""}`} style={{ ["--far" as string]: dim }} aria-hidden={dim === 0}>
      <p>Pyxi is saying hello on your other screen. The lights come back on in a minute.</p>
    </div>
  );
}

/** The firefly's flight: one element, moved by one transform, and only while it is flying. */
class Flight {
  at: Point = [-80, 300];
  private token = 0;
  constructor(private apply: (p: Point) => void) {}
  /** Put it there, now. */
  place(p: Point): void {
    this.token++;
    this.at = p;
    this.apply(p);
  }
  /** Fly there along a gentle curve (`snap`: reduced motion, so it steps there instead). */
  to(p: Point, o: { ms?: number; bend?: number; snap?: boolean } = {}): void {
    const from = this.at;
    const d = Math.hypot(p[0] - from[0], p[1] - from[1]);
    if (o.snap || d < 2) return this.place(p);
    const mine = ++this.token;
    const ms = o.ms ?? flightMs(d);
    const began = performance.now();
    const frame = (now: number) => {
      if (mine !== this.token) return;
      const u = Math.min(1, (now - began) / ms);
      this.at = arc(from, p, u, o.bend);
      this.apply(this.at);
      if (u < 1) requestAnimationFrame(frame);
    };
    requestAnimationFrame(frame);
  }
  stop(): void {
    this.token++;
  }
}

/** Is the dark not to be trusted on this screen? Then: no dim, cards on a backing. */
function usePlain(): boolean {
  const [plain, setPlain] = useState(() => (!bridge.electron && query.get("tourdim") === "plain") || matchMedia("(forced-colors: active)").matches);
  useEffect(() => {
    void extras.screenCovered?.().then((covered) => covered && setPlain(true)).catch(() => {});
    return extras.onScreenCovered?.((covered) => setPlain(covered));
  }, []);
  return plain;
}

const NO_SEEN: Seen = { view: { w: innerWidth, h: innerHeight }, fly: null, cursor: null, lamps: {}, jar: null, jarLights: 0, name: null, card: null, notch: [innerWidth / 2, 16] };
const sameRect = (a: Rect | null, b: Rect | null) => a === b || (!!a && !!b && Math.abs(a.x - b.x) < 1 && Math.abs(a.y - b.y) < 1 && Math.abs(a.w - b.w) < 1 && Math.abs(a.h - b.h) < 1);

function Play({ have: had, look, code, way, front, onOver }: { have: Have; look: boolean; code: boolean; way: Way; front: string; onOver: (how: OnboardingEnding, tell: boolean) => void }) {
  const [tour, setTour] = useState<Tour>(() => begin({ code, demo: useOverlay.getState().demo, front, look, ...way }));
  const send = (e: TourEvent) => setTour((t) => reduce(t, e));
  const [have, setHave] = useState(had);
  const [about, setAbout] = useState<About>(() => filled(EMPTY_ABOUT, had));
  /** What the look around picked up, and which of it they leave ticked. */
  const [facts, setFacts] = useState<{ all: string[]; on: string[] }>({ all: [], on: [] });
  const [today, setToday] = useState<Today>(null);
  const [browsers, setBrowsers] = useState<Browsers>(null);
  const [adding, setAdding] = useState<{ key: string; name: string; code: string }>({ key: "", name: "", code: "" });
  const [google, setGoogle] = useState<{ status: ConnectorStatus | null; note: string }>({ status: null, note: "" });
  const [leaving, setLeaving] = useState(false);
  const [hold, setHold] = useState<string[]>(["Ctrl", "Alt"]);
  const tourRef = useRef(tour);
  tourRef.current = tour;
  const toldBrain = useRef(false); // the brain ended it itself: no need to say so back
  const reduced = useReducedMotion();
  const covered = usePlain();

  // What is drawn, and where it is on this screen.
  const root = useRef<HTMLDivElement>(null);
  const stage = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const bug = useRef<HTMLDivElement>(null);
  const dark = useRef<Dark | null>(null);
  const [noDark, setNoDark] = useState(false);
  const [view, setView] = useState({ w: innerWidth, h: innerHeight });
  const [size, setSize] = useState({ w: 520, h: 200 });
  const [seen, setSeen] = useState<Seen>(NO_SEEN);
  const plain = covered || noDark;
  const flight = useRef<Flight | null>(null);
  if (!flight.current)
    flight.current = new Flight((p) => {
      if (bug.current) bug.current.style.transform = `translate(${p[0].toFixed(1)}px, ${p[1].toFixed(1)}px)`;
      dark.current?.move("fly", p[0], p[1]);
    });

  useEffect(() => {
    void bridge.hotkeys().then((h) => setHold(h.hold ? keysOf(h.hold) : h.talk ? keysOf(h.talk) : []));
    // Hooks for the browser preview and UI checks (never in the installed app).
    if (!window.pyxiBridge || import.meta.env.DEV)
      (window as unknown as { __pyxiTour?: unknown }).__pyxiTour = {
        send,
        state: () => tourRef.current,
        // How the dark is doing: frames painted, and how long they took (the build's frame-time check).
        frames: () => dark.current?.painted ?? 0,
        perf: () => dark.current?.stats() ?? null,
        resetPerf: () => dark.current?.resetStats(),
      };
  }, []);

  // The clock. A line still being said holds the phase that ends with it.
  useEffect(() => {
    let last = performance.now();
    const id = window.setInterval(() => {
      const now = performance.now();
      send({ type: "tick", ms: Math.min(1000, now - last), speaking: voice.busy });
      last = now;
    }, TICK_MS);
    return () => window.clearInterval(id);
  }, []);

  // What happens outside the tour's own cards.
  useEffect(() => {
    const offs = [
      bridge.onPttDown(() => send({ type: "keys", down: true })),
      bridge.onPttUp(() => send({ type: "keys", down: false })),
      bridge.onPttCancel(() => send({ type: "keys", down: false })),
      // The brain went away: try next start. Not in the invite code step: a code that worked
      // restarts the brain, and the tour waits there for it to come back.
      brain.onStatus((up) => !up && tourRef.current.step !== "code" && send({ type: "fail" })),
      brain.on((e) => {
        if (tourRef.current.step === "code") {
          // The beta server's answer to their code (the same one Settings shows).
          if (e.type === "beta") send(e.ok ? { type: "joined" } : { type: "join_failed", message: e.message });
          // "Continue with Google": how it went, and (after "Try again") what the server offers.
          else if (e.type === "account" && e.what === "sign_in") send(e.ok ? { type: "signed_in", welcome: e.message ?? "" } : { type: "sign_in_failed", message: e.message ?? "" });
          else if (e.type === "account" && e.what === "config") send({ type: "config", signIn: !!e.account.offered, inviteCodes: e.account.invite_codes, offline: !e.ok });
          // Signing back in, with no tour after it: the brain is back and signed in. That is all.
          else if (e.type === "hello" && tourRef.current.only) {
            if (e.beta?.joined) send({ type: "ready", demo: !!e.demo });
          }
          // The brain is back from its restart: ask for the tour again. Joined now, it starts
          // with no code step, and the tour here carries on from "You're in." to its hello.
          else if (e.type === "hello") brain.send({ type: "onboarding", action: "start", code: needsCode(e.beta, import.meta.env.DEV) });
          else if (e.type === "onboarding" && e.event === "start" && !e.replay && (!e.code || tourRef.current.phase === "joined")) {
            // Signed in now: what Google said their name and email are is already filled in.
            setHave(e.have ?? {});
            setAbout((a) => filled(a, e.have ?? {}));
            send({ type: "ready", demo: useOverlay.getState().demo, look: !!e.look });
          }
        }
        if (e.type === "user") send({ type: "asked", text: e.text });
        else if (e.type === "turn_done" || e.type === "error") send({ type: "answered" });
        else if (e.type === "browser") {
          if (e.code) setAdding((a) => ({ ...a, code: e.code ?? "" }));
          if (e.connected) send({ type: "paired" });
        } else if (e.type === "connectors") {
          const g = e.connectors.find((c) => c.id === "google") ?? null;
          setGoogle({ status: g, note: e.message?.startsWith("Couldn't") ? "That didn't connect. You can try again, or do it later from Settings." : "" });
          if (g?.connected && !g.needs && tourRef.current.phase === "connecting") send({ type: "connected" });
          else if (e.message?.startsWith("Couldn't")) setTour((t) => (t.step === "google" && t.phase === "connecting" ? { ...t, phase: "offer", elapsed: 0 } : t));
        } else if (e.type === "onboarding") {
          if (e.event === "heard") send({ type: "heard", text: e.text, typed: e.typed });
          else if (e.event === "found") {
            setFacts({ all: e.facts, on: e.facts });
            send({ type: "found", n: e.facts.length });
          } else if (e.event === "glimpse") setToday(e.today);
          else if (e.event === "browser") {
            setBrowsers(e.browsers);
            if (e.connected) send({ type: "paired" });
          } else if (e.event === "saved") send(e.underage ? { type: "underage" } : { type: "saved" });
          else if (e.event === "ended" && e.how === "failed") {
            toldBrain.current = true;
            send({ type: "fail" });
          } else if (e.event === "voice" && showing(tourRef.current, hold)?.id === e.line) {
            // Pyxi's own voice for the line that is on screen now (a line that has gone is dropped).
            voice.enqueue({ b64: e.audio, text: e.text, owner: VOICE_OWNER });
          }
        }
      }),
    ];
    return () => offs.forEach((off) => off());
  }, [hold]);

  // Tell the brain which step this is (not the talk step until their name has been written:
  // the brain starts listening for their hello with it, and the cursor's firefly comes back).
  const told = telling(tour);
  useEffect(() => {
    brain.send({ type: "onboarding", action: "step", step: told });
    if (told === "google") brain.send({ type: "connectors" });
    if (told === "browser") brain.send({ type: "onboarding", action: "browser" });
  }, [told]);
  // Give the keyboard to the steps that are typed into.
  useEffect(() => {
    const typed = tour.step === "code" || tour.step === "about" || tour.step === "google" || tour.step === "browser" || tour.step === "demos";
    if (typed) bridge.focusOverlay();
    else if (tour.step !== "arrival") bridge.releaseFocus();
  }, [tour.step]);

  // The store's page is theirs to type in; and once Google is connected, their day comes in.
  useEffect(() => {
    if (tour.step === "browser" && tour.phase === "adding") bridge.releaseFocus();
    if (tour.step === "browser" && tour.phase === "paired") bridge.focusOverlay();
  }, [tour.step, tour.phase]);
  const googleOn = !!google.status?.connected && !google.status.needs;
  useEffect(() => {
    if (tour.step === "google" && googleOn) brain.send({ type: "onboarding", action: "glimpse" });
  }, [tour.step, googleOn]);

  // Say the line that is on screen (shown either way; the voice arrives as an event).
  const line = showing(tour, hold);
  useEffect(() => {
    voice.stop(VOICE_OWNER);
    if (line && !UNSPOKEN.has(line.id)) brain.send({ type: "onboarding", action: "say", line: line.id, text: spoken(line) });
  }, [line?.id]);

  // The notch and the cursor's own firefly know the tour is on.
  const own = ownFirefly(tour);
  useEffect(() => {
    useOverlay.setState({ touring: true, tourFirefly: own });
  }, [own]);
  useEffect(() => () => useOverlay.setState({ touring: false, tourFirefly: false }), []);

  // Enter moves on, Esc skips the step (when the tour has the keyboard).
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const field = e.target instanceof HTMLElement && /^(INPUT|SELECT|TEXTAREA|BUTTON)$/.test(e.target.tagName);
      if (e.key === "Escape") {
        e.preventDefault();
        skipStep();
      } else if (e.key === "Enter" && !field) send({ type: "next" });
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  // The lights, on demand. A click on anything under the tour means they are using it: the
  // lights come up, and stay up until they come back to the tour (a click on one of its cards).
  useEffect(() => {
    const mine = (el: Element | null) => !!el?.closest(".ob-own");
    const off = bridge.onGlobalClick((p) => {
      if (bridge.electron && !onThisDisplay(p.x, p.y)) return;
      const [x, y] = bridge.electron ? toLocal(p.x, p.y) : [p.x, p.y];
      if (!mine(document.elementFromPoint(x, y))) send({ type: "lights", up: true });
    });
    const back = (e: MouseEvent) => {
      const el = e.target instanceof Element ? e.target : null;
      if (mine(el) && !el?.closest(".ob-lights")) send({ type: "lights", up: false });
    };
    window.addEventListener("mousedown", back, true);
    return () => {
      off();
      window.removeEventListener("mousedown", back, true);
    };
  }, []);

  // Over: fade, then tell the brain how it ended.
  useEffect(() => {
    if (!tour.ended) return;
    setLeaving(true);
    const how = tour.ended;
    const id = window.setTimeout(() => onOver(how, !toldBrain.current), LEAVE_MS);
    return () => window.clearTimeout(id);
  }, [tour.ended]);

  // The landing: once the firefly has flown up into the notch, the notch glows once.
  useEffect(() => {
    if (tour.step === "landing" && tour.phase === "glow") useOverlay.setState({ notchGlow: performance.now() });
  }, [tour.step, tour.phase]);

  /* ---------------------------------------------------------------- the dark, the lights, the firefly */

  // The painter.
  useLayoutEffect(() => {
    if (!canvas.current) return undefined;
    const d = new Dark(canvas.current);
    dark.current = d;
    if (!d.ok) setNoDark(true); // no canvas to paint on: cards on a backing instead
    d.size(innerWidth, innerHeight);
    const resize = () => {
      d.size(innerWidth, innerHeight);
      setView({ w: innerWidth, h: innerHeight });
    };
    window.addEventListener("resize", resize);
    return () => {
      window.removeEventListener("resize", resize);
      d.stop();
      flight.current?.stop();
      dark.current = null;
    };
  }, []);

  // Keep the whole stage on this screen, clear of the lamps and the taskbar, whatever its size.
  useLayoutEffect(() => {
    const el = stage.current;
    if (!el) return undefined;
    const fit = () => setSize((s) => (Math.abs(s.w - el.offsetWidth) < 0.5 && Math.abs(s.h - el.offsetHeight) < 0.5 ? s : { w: el.offsetWidth, h: el.offsetHeight }));
    const ro = new ResizeObserver(fit);
    ro.observe(el);
    fit();
    return () => ro.disconnect();
  }, []);
  const stepped = aside(tour);
  const place = useMemo(() => stagePlace(tour, size, view), [stepped, size, view]);

  // Their name, written in light.
  const scribing = writing(tour);
  const reveal = useMemo(() => (tour.name ? nameReveal(tour.name) : null), [tour.name]);
  const plan = useMemo(() => (reveal ? namePlan(reveal) : null), [reveal]);

  // Measure what the lights need: once things have landed, and whenever they move.
  const lamps = lampRow(tour);
  const jarLights = Math.min(JAR_FULL, lights(tour.name, about) + (facts.on.length ? 1 : 0));
  const lampSig = lamps.map((l) => l.state[0]).join("");
  const measure = () => {
    const el = root.current;
    const st = stage.current;
    if (!el || !st) return;
    const box = (node: Element | null): Rect | null => {
      if (!node) return null;
      const r = node.getBoundingClientRect();
      return r.width > 0 ? { x: r.left, y: r.top, w: r.width, h: r.height } : null;
    };
    // The stage glides to its place: things on it are measured against it, and put where it will be.
    const sr = st.getBoundingClientRect();
    const onStage = (node: Element | null): Rect | null => {
      const r = box(node);
      return r && { x: place[0] + (r.x - sr.left), y: place[1] + (r.y - sr.top), w: r.w, h: r.h };
    };
    const lampAt: Partial<Record<Step, Point>> = {};
    el.querySelectorAll<HTMLElement>(".ob-lamps li").forEach((li) => {
      const r = box(li.querySelector("i"));
      if (r && li.dataset.step) lampAt[li.dataset.step as Step] = [r.x + r.w / 2, r.y + r.h / 2];
    });
    const lineBox = onStage(st.querySelector(".ob-line"));
    const home = flyHome({ x: place[0], y: place[1], w: size.w, h: size.h }, lineBox);
    const next: Seen = {
      view,
      fly: home,
      cursor: pointer.at,
      lamps: lampAt,
      jar: onStage(st.querySelector(".ob-jar svg")),
      jarLights,
      name: box(el.querySelector(".ob-name-ink")),
      card: onStage(st.querySelector(".ob-lit-card")),
      notch: [view.w / 2, 16],
    };
    setSeen((was) => {
      const same =
        was.view === next.view && was.jarLights === next.jarLights && sameRect(was.jar, next.jar) && sameRect(was.name, next.name) && sameRect(was.card, next.card) &&
        !!was.fly && Math.abs(was.fly[0] - home[0]) < 1 && Math.abs(was.fly[1] - home[1]) < 1 &&
        JSON.stringify(was.lamps) === JSON.stringify(next.lamps) && String(was.cursor) === String(next.cursor);
      return same ? was : next;
    });
  };
  useLayoutEffect(measure, [tour.step, tour.phase, line?.id, place, size, view, lampSig, jarLights, scribing, tour.demo]);
  const measureNow = useRef(measure);
  measureNow.current = measure;
  useEffect(() => {
    // Cards land with a small move of their own: measure again once they are still.
    const el = root.current;
    if (!el) return undefined;
    const again = () => measureNow.current();
    el.addEventListener("animationend", again);
    return () => el.removeEventListener("animationend", again);
  }, []);

  // Where the firefly is headed, and its flight there.
  const target = flyTarget(tour, { home: seen.fly ?? [place[0] - 46, place[1] + 30], cursor: seen.cursor, name: seen.name, notch: seen.notch, plan });
  const started = useRef(false);
  const targetSig = target ? `${Math.round(target[0])},${Math.round(target[1])}` : "none";
  useEffect(() => {
    const f = flight.current;
    if (!f || !target) return;
    if (!started.current) {
      // It comes in from the left edge, low, as the lights go down.
      started.current = true;
      f.place([-70, view.h * 0.62]);
      f.to(target, { ms: 1300, bend: -0.3, snap: reduced });
      return;
    }
    const sweeping = scribing && plan && tour.elapsed >= plan.start;
    f.to(target, { snap: reduced, ms: sweeping ? plan.sweep : tour.step === "landing" ? 1400 : undefined, bend: sweeping ? 0 : tour.step === "landing" ? 0.3 : undefined });
  }, [targetSig, reduced]);

  // The room and its lights, handed to the painter only when they change.
  const dim = dimFor(tour, { plain });
  const lit = lightsFor(tour, { ...seen, fly: own && target ? flight.current?.at ?? target : null });
  const lightSig = `${dim.level}|${reduced}|${lit.map((l) => ("r" in l ? `${l.id}:${l.r}:${l.k}` : `${l.id}:${Math.round(l.x)}:${Math.round(l.y)}:${Math.round(l.w)}:${Math.round(l.h)}:${l.k}`)).join(";")}|${lampSig}|${JSON.stringify(seen.lamps)}|${seen.jar ? Math.round(seen.jar.x + seen.jar.y) : ""}`;
  useEffect(() => {
    dark.current?.set(leaving ? 0 : dim.level, leaving ? [] : lit, reduced);
  }, [lightSig, leaving]);

  // In the talk and screen steps the light is at their cursor, and follows it.
  useEffect(() => {
    if (own) return undefined;
    const moved = (at: [number, number] | null) => {
      if (at) dark.current?.move("cursor", at[0], at[1]);
      else setSeen((s) => (s.cursor ? { ...s, cursor: null } : s));
      if (at && !seenRef.current.cursor) setSeen((s) => ({ ...s, cursor: at }));
    };
    pointerMoved.add(moved);
    return () => void pointerMoved.delete(moved);
  }, [own]);
  const seenRef = useRef(seen);
  seenRef.current = seen;

  // The other screens dim with this one (when they can hear it: see Elsewhere).
  const shared = leaving ? 0 : dim.level;
  useEffect(() => {
    const ch = room();
    const say = (level: number) => {
      ch?.postMessage({ level });
      extras.tourRoom?.(level); // the app's own relay, for windows that share no channel
    };
    say(shared);
    const id = window.setInterval(() => say(shared), ROOM_BEAT_MS);
    return () => {
      window.clearInterval(id);
      say(0);
      ch?.close();
    };
  }, [shared]);

  /* ---------------------------------------------------------------- what the cards do */

  const saveAbout = (e?: FormEvent) => {
    e?.preventDefault();
    if (Object.keys(problems(about)).length) return; // the card says what looks wrong
    if (tooYoung(about.birthday)) {
      // A child: nothing they typed leaves this card, and the tour ends.
      setAbout(EMPTY_ABOUT);
      setFacts({ all: [], on: [] });
      setTour((t) => reduce({ ...t, name: "" }, { type: "underage" }));
      return;
    }
    brain.send({ type: "onboarding", action: "save", details: { ...details(tour.name, about), ...(facts.all.length ? { facts: facts.on } : {}) } });
    // Only their name (or nothing): the card was passed by, so its lamp stays unlit.
    send({ type: "submit", told: facts.on.length > 0 || lights(tour.name, about) > (tour.name ? 1 : 0) });
  };
  /** "Not now": only what they asked to be called is kept. */
  const skipAbout = () => {
    const name = tourRef.current.name;
    if (name) brain.send({ type: "onboarding", action: "save", details: { name } });
    send({ type: "skip_step" });
  };
  /** Esc, or "Skip step". */
  const skipStep = () => {
    if (tourRef.current.step === "about" && tourRef.current.phase === "form") skipAbout();
    else send({ type: "skip_step" });
  };

  const landing = tour.step === "landing";
  const dawn = landing && (tour.phase === "glow" || tour.elapsed >= DAWN);
  // The tour has the keyboard (so Esc reaches it) in the steps that are typed into.
  const hasKeys = tour.step === "code" || tour.step === "about" || tour.step === "google" || (tour.step === "browser" && tour.phase !== "adding") || tour.step === "demos" || (tour.step === "arrival" && tour.phase === "ask");
  const listening = (tour.step === "talk" || tour.step === "screen") && tour.phase === "wait" && tour.keys;
  const backed = dim.backing && !leaving;
  // The landing's words stay while the firefly rises (the room is up, so they stand on a
  // backing), and go when it is home.
  const said = landing && tour.phase === "glow";
  return (
    <div ref={root} className={`ob ${leaving ? "leaving" : ""} ${backed ? "backed" : ""} ${plain ? "plain" : ""} ${reduced ? "still" : ""} step-${tour.step} phase-${tour.phase}`}>
      <canvas ref={canvas} className="ob-dark" aria-hidden="true" />

      {lamps.length > 0 && (
        <ol className={`ob-lamps ${dawn ? "merge" : ""}`} aria-label={lampWords(lamps)}>
          {lamps.map((l) => (
            <li key={l.step} data-step={l.step} className={l.state} style={{ ["--cord" as string]: `${l.cord}px` }}>
              <i />
              <span className="ob-sr">{l.label}{l.state === "lit" ? ", done" : l.state === "passed" ? ", skipped" : l.state === "now" ? ", now" : ""}</span>
            </li>
          ))}
        </ol>
      )}
      {/* Their name, kept beside the lamps once it is written. */}
      {tour.name && lamps.length > 0 && <div className={`ob-sig ${!scribing && !dawn ? "on" : ""}`} dir="auto" aria-hidden="true">{tour.name}</div>}
      {scribing && reveal && plan && <NameLight name={tour.name} reveal={reveal} lift={tour.elapsed >= plan.lift} view={view} onSized={measure} />}

      {(listening || (tour.said && (tour.phase === "answered" || tour.phase === "working"))) && (
        <div className={`ob-vbar ${listening ? "live" : ""}`} role="status">
          <span className="ob-wave" aria-hidden="true"><i /><i /><i /><i /><i /></span>
          <span className="ob-words" dir="auto">{listening ? "Listening" : tour.said}</span>
        </div>
      )}

      <div ref={bug} className={`ob-bug ${own && !leaving && !(landing && dawn) ? "on" : ""}`} aria-hidden="true"><Bug /></div>

      <div ref={stage} className={`ob-stage ${stepped ? "aside" : ""} ${scribing || said ? "hide" : ""}`} style={{ left: place[0], top: place[1] }}>
        {line && (
          <div className="ob-say" key={line.id} aria-live="polite">
            <p className="ob-line">{line.text}</p>
            {line.sub && <p className="ob-sub"><Sub line={line} mark={tour.front} /></p>}
          </div>
        )}

        {tour.step === "code" && (tour.phase === "enter" || tour.phase === "joining") && (
          <CodeBox
            busy={tour.phase === "joining"}
            note={tour.note}
            onCode={(invite) => {
              brain.send({ type: "beta_join", code: invite }); // the same message Settings sends
              send({ type: "join" });
            }}
            onNone={() => send({ type: "no_code" })}
            onSignIn={tour.signIn ? () => send({ type: "use_sign_in" }) : undefined}
          />
        )}
        {tour.step === "code" && (tour.phase === "signin" || tour.phase === "browser" || tour.phase === "offline") && (
          <SignInBox
            phase={tour.phase}
            note={tour.note}
            codes={tour.inviteCodes && !tour.only}
            onSignIn={() => {
              brain.send({ type: "account", action: "sign_in" }); // the same sign-in Settings uses
              send({ type: "sign_in" });
            }}
            onCancel={() => {
              brain.send({ type: "account", action: "cancel_sign_in" });
              send({ type: "sign_in_failed", message: "" });
            }}
            onRetry={() => brain.send({ type: "account", action: "config" })}
            onCode={() => send({ type: "use_code" })}
            onNone={() => send({ type: "no_code" })}
          />
        )}
        {((tour.step === "code" && tour.phase === "without") || (tour.step === "screen" && tour.phase === "demo")) && (
          <Interactive className="ob-own ob-row">
            <button className="ob-btn" autoFocus onClick={() => send({ type: "next" })}>Carry on</button>
          </Interactive>
        )}

        {tour.step === "arrival" && tour.phase === "ask" && <NameBox was={have.first_name ?? ""} onName={(name) => send({ type: "name", name })} />}

        {(tour.step === "talk" || tour.step === "screen") && tour.phase === "wait" && !scribing && (
          <div className={`ob-keys ${tour.keys ? "held" : ""}`}>
            {hold.map((k) => <kbd key={k}>{k}</kbd>)}
            {tour.hint && (
              <Interactive className="ob-own ob-hint">
                {tour.step === "talk" && <span>or double-tap <kbd>Ctrl</kbd> to type</span>}
                <button className="ob-link" onClick={() => send({ type: "next" })}>Next</button>
              </Interactive>
            )}
          </div>
        )}

        {tour.step === "about" && (tour.phase === "look" || tour.phase === "looking") && (
          <LookCard
            busy={tour.phase === "looking"}
            onLook={() => {
              brain.send({ type: "onboarding", action: "look" });
              send({ type: "look" });
            }}
            onMyself={() => send({ type: "next" })}
          />
        )}
        {tour.step === "about" && (tour.phase === "form" || tour.phase === "saving" || tour.phase === "thanks") && (
          <AboutCard name={tour.name} n={jarLights} facts={facts} onFacts={(on) => setFacts((f) => ({ ...f, on }))} about={about} busy={tour.phase !== "form"} onChange={setAbout} onSave={saveAbout} onSkip={skipAbout} />
        )}
        {tour.phase === "underage" && (
          <Interactive className="ob-own ob-row">
            <button className="ob-btn" autoFocus onClick={() => send({ type: "next" })}>Close</button>
          </Interactive>
        )}

        {tour.step === "google" && tour.phase !== "later" && (
          <GoogleCard
            status={google.status}
            note={google.note}
            today={today}
            phase={tour.phase}
            onConnect={() => {
              setGoogle((g) => ({ ...g, note: "" }));
              brain.send({ type: "connect", id: "google" }); // the same sign-in Settings uses
              send({ type: "connect" });
            }}
            onLater={(done) => send({ type: "next", done })}
          />
        )}

        {tour.step === "browser" && (
          <BrowserCard
            phase={tour.phase}
            browsers={browsers}
            adding={adding}
            onAdd={(b) => {
              setAdding({ ...b, code: "" });
              brain.send({ type: "onboarding", action: "browser_add", browser: b.key });
              send({ type: "add_browser" });
            }}
            onNext={() => send({ type: "next" })}
          />
        )}

        {tour.step === "demos" && (
          <Demos
            phase={tour.phase}
            playing={tour.phase === "play" ? tour.demo : null}
            played={tour.played}
            onPlay={(demo) => send({ type: "demo", demo })}
            onAllow={(yes) => send({ type: "allow", yes })}
            onNext={() => send({ type: "next" })}
          />
        )}
      </div>

      {!landing && tour.phase !== "underage" && (
        <Interactive className="ob-own ob-foot">
          {hasKeys && <span className="ob-esc"><kbd>Esc</kbd> skips a step</span>}
          {!tour.only && <button className="ob-link" onClick={skipStep}>Skip step</button>}
          {!plain && (
            <button className="ob-link ob-lights" aria-pressed={tour.up} onClick={() => send({ type: "lights", up: !tour.up })}>{tour.up ? "Lights down" : "Lights up"}</button>
          )}
          <button className="ob-link" onClick={() => send({ type: "skip_tour" })}>{tour.only ? "Not now" : "Skip tour"}</button>
        </Interactive>
      )}
    </div>
  );
}

/** The small line, with the app's name picked out when the line names it. */
function Sub({ line, mark }: { line: Line; mark: string }) {
  const sub = line.sub ?? "";
  const at = line.id === "lights" && mark ? sub.indexOf(mark) : -1;
  if (at < 0) return <>{sub}</>;
  return <>{sub.slice(0, at)}<b>{mark}</b>{sub.slice(at + mark.length)}</>;
}

/** The firefly: the tour's one character, and the only light in the room. */
function Bug() {
  return (
    <span className="ob-fly">
      <svg viewBox="-9.5 -13.2 17 18.6">
        <g transform="rotate(-30)">
          <ellipse className="ob-fly-wing" cx="-2.4" cy="-5" rx="3.8" ry="1.7" transform="rotate(-38 -2.4 -5)" />
          <ellipse className="ob-fly-wing" cx="2.4" cy="-5" rx="3.8" ry="1.7" transform="rotate(38 2.4 -5)" />
          <ellipse className="ob-fly-body" cx="0" cy="-5" rx="2.3" ry="2.6" />
          <circle className="ob-fly-body" cx="0" cy="-8.3" r="1.6" />
          <ellipse className="ob-fly-core" cx="0" cy="0" rx="3" ry="3.7" />
        </g>
      </svg>
    </span>
  );
}

const NAME_FONT = '"Segoe Script", "Ink Free", "Bradley Hand", "Segoe Print", cursive';
let ruler: CanvasRenderingContext2D | null | undefined;
/** How wide a name is when set at 100 px (whatever script it is in: the system finds a font). */
function naturalWidth(name: string): number {
  if (ruler === undefined) ruler = document.createElement("canvas").getContext("2d");
  if (!ruler) return name.length * 55;
  ruler.font = `400 100px ${NAME_FONT}`;
  return ruler.measureText(name).width;
}

/**
 * Their name, written across the dark. A script whose letters stand alone is lit one letter at
 * a time; a joined one (Arabic, Bangla and the like) is one piece of text, uncovered in its own
 * direction, so it is always drawn as it should be. Then it lifts to its place by the lamps.
 */
function NameLight({ name, reveal, lift, view, onSized }: { name: string; reveal: ReturnType<typeof nameReveal>; lift: boolean; view: { w: number; h: number }; onSized: () => void }) {
  const size = useMemo(() => nameSize(naturalWidth(name), view), [name, view]);
  const delays = useMemo(() => unitDelays(reveal), [reveal]);
  const plan = useMemo(() => namePlan(reveal), [reveal]);
  useLayoutEffect(onSized, [size]);
  return (
    <div className={`ob-name-light ${lift ? "lift" : ""} ${reveal.mode}`} aria-hidden="true">
      <span className="ob-name-ink" dir={reveal.rtl ? "rtl" : "ltr"} style={{ fontSize: size, ["--start" as string]: `${plan.start}ms`, ["--sweep" as string]: `${plan.sweep}ms` }}>
        {reveal.mode === "letters" ? reveal.units.map((u, i) => <span key={i} style={{ animationDelay: `${delays[i]}ms` }}>{u}</span>) : name}
      </span>
    </div>
  );
}

/** The form with what is already known in it; anything they typed stays. */
function filled(a: About, have: Have): About {
  const b = a.birthday;
  return { ...a, email: a.email || (have.email ?? ""), birthday: b.day || b.month || b.year ? b : birthdayFromIso(have.date_of_birth), postal: a.postal || (have.postal_code ?? "") };
}

/** `was`: the name their Google sign-in gave (or one saved before): Enter keeps it. */
function NameBox({ was, onName }: { was: string; onName: (name: string) => void }) {
  const [name, setName] = useState(was);
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => {
    bridge.focusOverlay(); // the overlay can't take typing on its own
    const id = window.setTimeout(() => {
      input.current?.focus();
      input.current?.select();
    }, 80);
    return () => window.clearTimeout(id);
  }, []);
  return (
    <Interactive className="ob-own ob-field-wrap">
      <form className="ob-field" onSubmit={(e) => { e.preventDefault(); onName(name); }}>
        <input
          ref={input}
          value={name}
          maxLength={40}
          placeholder="Your name"
          aria-label="What should I call you?"
          autoComplete="off"
          spellCheck={false}
          dir="auto"
          onMouseDown={() => bridge.focusOverlay()}
          onChange={(e) => setName(e.target.value)}
        />
        <button type="submit" className="ob-enter" aria-label="Continue"><kbd>Enter</kbd></button>
      </form>
    </Interactive>
  );
}

/** One box for the invite code (shown in capitals; any case and stray spaces are fine), the
 * beta server's own words when it says no, and a quiet way on without one. */
function CodeBox({ busy, note, onCode, onNone, onSignIn }: { busy: boolean; note: string; onCode: (code: string) => void; onNone: () => void; onSignIn?: () => void }) {
  const [code, setCode] = useState("");
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => {
    bridge.focusOverlay(); // the overlay can't take typing on its own
    const id = window.setTimeout(() => input.current?.focus(), 80);
    return () => window.clearTimeout(id);
  }, []);
  const tidy = code.replace(/\s+/g, "");
  return (
    <Interactive className="ob-own ob-field-wrap">
      <form className="ob-field ob-code" onSubmit={(e) => { e.preventDefault(); if (tidy && !busy) onCode(tidy); }}>
        <input
          ref={input}
          value={code}
          maxLength={60}
          placeholder="FIREFLY-ANNA"
          aria-label="Your invite code"
          autoComplete="off"
          autoCapitalize="characters"
          spellCheck={false}
          onMouseDown={() => bridge.focusOverlay()}
          onChange={(e) => setCode(e.target.value.toUpperCase())}
        />
        <button type="submit" className="ob-enter" aria-label="Join" disabled={busy}><kbd>Enter</kbd></button>
      </form>
      <p className={note ? "ob-wrong" : "ob-fine"} role="status">{busy ? "Checking your code." : note}</p>
      <div className="ob-ways">
        {onSignIn && <button type="button" className="ob-link" disabled={busy} onClick={onSignIn}>Sign in with Google instead</button>}
        <button type="button" className="ob-link" disabled={busy} onClick={onNone}>I don't have one</button>
      </div>
    </Interactive>
  );
}

/** "Continue with Google": one button, why it did not work when it did not (then it reads "Try
 * again"), and the quiet ways on. While Google's page is open in the browser: Cancel. When the
 * server could not be reached at all: plain words and "Try again". */
function SignInBox({ phase, note, codes, onSignIn, onCancel, onRetry, onCode, onNone }: { phase: string; note: string; codes: boolean; onSignIn: () => void; onCancel: () => void; onRetry: () => void; onCode: () => void; onNone: () => void }) {
  const waiting = phase === "browser";
  const offline = phase === "offline";
  const [asking, setAsking] = useState(false); // "Try again" was pressed: the brain is asking the server
  useEffect(() => setAsking(false), [phase, note]);
  useEffect(() => {
    bridge.focusOverlay(); // so Enter and Esc reach the tour
  }, []);
  const retry = () => {
    setAsking(true);
    onRetry();
    window.setTimeout(() => setAsking(false), 8000);
  };
  return (
    <Interactive className="ob-own ob-field-wrap ob-signin">
      <div className="ob-ways">
        {offline ? (
          <button type="button" className="ob-btn lamp" disabled={asking} onClick={retry}>{asking ? "Trying" : "Try again"}</button>
        ) : (
          <button type="button" className="ob-btn lamp" disabled={waiting} onClick={onSignIn}>{waiting ? "Check your browser" : note ? "Try again" : "Continue with Google"}</button>
        )}
        {waiting && <button type="button" className="ob-btn quiet" onClick={onCancel}>Cancel</button>}
      </div>
      <p className={note ? "ob-wrong" : "ob-fine"} role="status">{waiting ? "Waiting for you to finish on Google's page. Google tells me your name, your email address and your picture. Never your password." : note}</p>
      {!waiting && (
        <div className="ob-ways">
          {codes && <button type="button" className="ob-link" onClick={onCode}>I have an invite code</button>}
          <button type="button" className="ob-link" onClick={onNone}>Not now</button>
        </div>
      )}
    </Interactive>
  );
}

const PEEKS: [title: string, what: string][] = [
  ["Your apps", "the ones you use most, and what opens your files"],
  ["Your languages", "the ones Windows is set up with"],
  ["Recent file names", "to guess what you're busy with. The names go to the AI model"],
];

/** "Have a look": what Pyxi would look at, said before they say yes, and lit as it looks. */
function LookCard({ busy, onLook, onMyself }: { busy: boolean; onLook: () => void; onMyself: () => void }) {
  const yes = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    const id = window.setTimeout(() => yes.current?.focus(), 200);
    return () => window.clearTimeout(id);
  }, []);
  return (
    <Interactive className={`ob-own ob-card ob-look ${busy ? "looking" : ""}`}>
      <ul className="ob-peeks">
        {PEEKS.map(([title, what], i) => <li key={title} style={{ ["--i" as string]: i }}><i aria-hidden="true" /><b>{title}</b><span>{what}</span></li>)}
      </ul>
      <p className="ob-promise">I won't open a file, or look at your browsing or mail. Names that look private, like a bank statement, are left out.</p>
      <div className="ob-actions">
        <span className="ob-fine" role="status">{busy ? "This takes a few seconds." : "You see everything first. Nothing is kept until you say so."}</span>
        <button className="ob-btn quiet" disabled={busy} onClick={onMyself}>I'll tell you myself</button>
        <button ref={yes} className="ob-btn lamp" disabled={busy} onClick={trusted(onLook)}>{busy ? "Looking" : "Have a look"}</button>
      </div>
    </Interactive>
  );
}

function AboutCard({ name, n, facts, onFacts, about, busy, onChange, onSave, onSkip }: { name: string; n: number; facts: { all: string[]; on: string[] }; onFacts: (on: string[]) => void; about: About; busy: boolean; onChange: (a: About) => void; onSave: (e?: FormEvent) => void; onSkip: () => void }) {
  const [checked, setChecked] = useState(false); // problems show once they try to go on
  const [leftPostal, setLeftPostal] = useState(false); // the postal code's line shows once they leave the box
  const wrong = problems(about);
  const oddPostal = postalNote(about.postal);
  const [open, setOpen] = useState(false); // the details for forms, folded until wanted (or until one looks wrong)
  const set = (patch: Partial<About>) => onChange({ ...about, ...patch });
  const toggle = (like: string) => set({ likes: about.likes.includes(like) ? about.likes.filter((l) => l !== like) : [...about.likes, like] });
  const saved = [about.email && !wrong.email ? about.email : "", postalCode(about.postal) ?? ""].filter(Boolean).join(", ");
  return (
    <Interactive className="ob-own ob-card ob-about">
      <form onSubmit={(e) => { setChecked(true); if (Object.keys(wrong).length) setOpen(true); onSave(e); }} onMouseDown={() => bridge.focusOverlay()}>
        <div className="ob-fields">
          <div className="ob-col">
            {facts.all.length > 0 && (
              <div className="ob-facts" role="group" aria-label="What I picked up">
                {facts.all.map((f, i) => (
                  <label key={f} style={{ ["--i" as string]: i }}>
                    <input type="checkbox" checked={facts.on.includes(f)} onChange={() => onFacts(facts.on.includes(f) ? facts.on.filter((x) => x !== f) : facts.all.filter((x) => x === f || facts.on.includes(x)))} />
                    <span>{f}</span>
                  </label>
                ))}
              </div>
            )}
            <div className="ob-f">
              <span className="ob-label">What do you mostly use this PC for?</span>
              <div className="ob-chips">
                {USES.map(([id, label]) => (
                  <button type="button" key={id} aria-pressed={about.use === id} onClick={() => set({ use: about.use === id ? "" : id })}>{label}</button>
                ))}
              </div>
            </div>
            <div className="ob-f">
              <span className="ob-label">What are you into?</span>
              <div className="ob-chips">
                {LIKES.map((like) => (
                  <button type="button" key={like} aria-pressed={about.likes.includes(like)} onClick={() => toggle(like)}>{like}</button>
                ))}
              </div>
              <input type="text" autoComplete="off" placeholder="or your own: chess, baking" aria-label="Other things you like" maxLength={120} value={about.own} onChange={(e) => set({ own: e.target.value })} />
            </div>
            <div className={`ob-more ${open ? "open" : ""}`}>
              <button type="button" className="ob-fold" aria-expanded={open} onClick={() => setOpen(!open)}>
                <span>So I can fill in forms for you <em>optional</em></span>
                {!open && saved && <small>{saved}</small>}
              </button>
              {open && (
                <div className="ob-details">
                  <label className="ob-f">
                    <span className="ob-label">Email</span>
                    <input type="text" inputMode="email" autoComplete="off" spellCheck={false} placeholder="you@example.com" value={about.email} onChange={(e) => set({ email: e.target.value })} />
                    {checked && wrong.email && <span className="ob-wrong" role="alert">{wrong.email}</span>}
                  </label>
                  <label className="ob-f">
                    <span className="ob-label">Postal code</span>
                    <input
                      type="text"
                      autoComplete="off"
                      spellCheck={false}
                      placeholder="A1A 1A1"
                      maxLength={12}
                      value={about.postal}
                      onChange={(e) => set({ postal: e.target.value })}
                      onBlur={() => {
                        // Written as it should be once they leave it; an odd one stays as typed, with its line.
                        setLeftPostal(true);
                        const tidy = postalCode(about.postal);
                        if (tidy && tidy !== about.postal) set({ postal: tidy });
                      }}
                    />
                    {/* Never in the way of Continue: an odd value is just not saved. */}
                    {(leftPostal || checked) && oddPostal && <span className="ob-wrong" role="status">{oddPostal}</span>}
                  </label>
                  <div className="ob-f">
                    <span className="ob-label">Date of birth</span>
                    <div className="ob-date">
                      <input aria-label="Day" inputMode="numeric" placeholder="Day" maxLength={2} value={about.birthday.day} onChange={(e) => set({ birthday: { ...about.birthday, day: e.target.value.replace(/\D/g, "") } })} />
                      <select aria-label="Month" value={about.birthday.month} onChange={(e) => set({ birthday: { ...about.birthday, month: e.target.value } })}>
                        <option value="">Month</option>
                        {MONTHS.map((m, i) => <option key={m} value={String(i + 1)}>{m}</option>)}
                      </select>
                      <input aria-label="Year" inputMode="numeric" placeholder="Year" maxLength={4} value={about.birthday.year} onChange={(e) => set({ birthday: { ...about.birthday, year: e.target.value.replace(/\D/g, "") } })} />
                    </div>
                    {checked && wrong.birthday && <span className="ob-wrong" role="alert">{wrong.birthday}</span>}
                  </div>
                </div>
              )}
            </div>
          </div>
          <Jar n={n} />
        </div>
        <div className="ob-actions">
          {/* Saved here and nowhere else; what Pyxi remembers does go with a request to the model (docs/PRIVACY.md). */}
          <span className="ob-fine">Saved only on this PC. You can change or delete it in Settings.</span>
          <button type="button" className="ob-btn quiet" disabled={busy} onClick={onSkip}>Not now</button>
          <button type="submit" className="ob-btn lamp" disabled={busy}>{n > (name ? 1 : 0) ? "Keep these" : "Continue"}</button>
        </div>
      </form>
    </Interactive>
  );
}

/** Where each light sits in the jar (JAR_FULL at most), so a new one always has its own place. */
const SPOTS: [number, number][] = [[70, 132], [48, 104], [92, 96], [60, 70], [86, 150], [46, 150]];

/** The jar: every answer adds a firefly to it, and the room around it gets lighter. */
function Jar({ n }: { n: number }) {
  return (
    <div className="ob-jar" role="status" aria-label={`${n} of ${JAR_FULL} lights in the jar`}>
      <svg width="140" height="190" viewBox="0 0 140 190" aria-hidden="true">
        <defs>
          <radialGradient id="ob-jar-glow"><stop offset="0" stopColor="#ffd27a" stopOpacity=".6" /><stop offset="1" stopColor="#ffc861" stopOpacity="0" /></radialGradient>
        </defs>
        <ellipse className="ob-jar-warm" cx="70" cy="112" rx="60" ry="68" fill="url(#ob-jar-glow)" style={{ opacity: Math.min(1, n * 0.2) }} />
        <rect className="ob-jar-lid" x="42" y="8" width="56" height="13" rx="4" />
        <path className="ob-jar-glass" d="M46 24 h48 v9 c20 7 30 22 30 40 v78 a22 22 0 0 1 -22 22 h-64 a22 22 0 0 1 -22 -22 v-78 c0 -18 10 -33 30 -40 z" />
        <path className="ob-jar-shine" d="M29 82 v62" />
        {SPOTS.slice(0, n).map(([x, y], i) => (
          <g key={i} className="ob-jar-fly" style={{ ["--d" as string]: `${i * 0.7}s` }} transform={`translate(${x} ${y})`}>
            <g className="ob-jar-pop">
              <circle className="h" r="11" />
              <circle className="c" r="3.4" />
            </g>
          </g>
        ))}
      </svg>
      <span>{n === 0 ? "an empty jar" : n === 1 ? "1 light" : `${n} lights`}</span>
    </div>
  );
}

const ROOMS: [title: string, what: string][] = [
  ["Your calendar", "what's coming up, and new events when you ask"],
  ["Docs and Sheets", "make them, fill them in, tidy them up"],
  ["Slides", "turn your notes into a deck, or fix the one you have"],
];
/** What Google's own page will ask, so nothing on it is a surprise. */
const ON_GOOGLE = ["Pick your account.", "Leave the boxes ticked for what you want help with.", "Press Continue, and come back here."];

function dayLine(today: { title: string; time: string }[]): string {
  if (!today.length) return "Nothing else on your calendar today.";
  return today.length === 1 ? "One thing left today:" : `${today.length} things left today:`;
}

/** Three rooms that stay dark until they connect; then each one is lit. */
function GoogleCard({ status, note, today, phase, onConnect, onLater }: { status: ConnectorStatus | null; note: string; today: Today; phase: string; onConnect: () => void; onLater: (done: boolean) => void }) {
  const connected = !!status?.connected && !status.needs;
  const ready = !!status && !status.connected && status.detail.startsWith("Ready");
  const waiting = phase === "connecting";
  const lit = connected || phase === "connected";
  // Google's page may never come back (it refuses an account it has not let in yet).
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    setSlow(false);
    if (!waiting) return undefined;
    const id = window.setTimeout(() => setSlow(true), STUCK_MS);
    return () => window.clearTimeout(id);
  }, [waiting]);
  return (
    <Interactive className={`ob-own ob-card ob-google ${lit ? "ob-lit-card" : ""}`}>
      <ul className={`ob-rooms ${lit ? "lit" : ""}`}>
        {ROOMS.map(([title, what]) => <li key={title}><b>{title}</b><span>{what}</span></li>)}
      </ul>
      {waiting && <ol className="ob-steps">{ON_GOOGLE.map((s) => <li key={s}><span>{s}</span></li>)}</ol>}
      {lit && today && (
        <div className="ob-today" role="status">
          <b>{dayLine(today)}</b>
          {today.slice(0, 3).map((e, i) => <span key={i}>{e.time && <i>{e.time}</i>}{e.title}</span>)}
          {today.length > 3 && <small>and {today.length - 3} more</small>}
        </div>
      )}
      <p className="ob-promise">{lit ? "Lit." : "Three dark rooms, until you connect."} And it never sends, deletes or pays without your <span className="ob-hl">Allow</span>.</p>
      {note && <p className="ob-wrong" role="alert">{note}</p>}
      <div className="ob-actions">
        <span className="ob-fine">
          {connected ? `Already connected${status?.detail && status.detail !== "Connected" ? ` as ${status.detail}` : ""}.`
            : waiting ? (slow ? STUCK_WORDS : "Finish signing in in your browser. It opened on this PC, and I've put the lights back on for it.")
            : status && !ready ? "Google isn't set up on this PC yet. Settings, Connected accounts, shows how."
            : "You can connect it any time from Settings."}
        </span>
        {lit ? (
          <button className="ob-btn lamp" onClick={() => onLater(true)}>Continue</button>
        ) : (
          <>
            <button className="ob-btn quiet" onClick={() => onLater(false)}>Maybe later</button>
            {ready && <button className="ob-btn lamp" disabled={waiting} onClick={onConnect}>{waiting ? "Check your browser" : "Connect Google"}</button>}
          </>
        )}
      </div>
    </Interactive>
  );
}

/**
 * Adding Pyxi to their browser. One press opens its page there; the code that pairs the two is
 * already copied, so what is left is two presses and a paste, shown here as they go. Pyxi sees
 * the browser connect by itself.
 */
function BrowserCard({ phase, browsers, adding, onAdd, onNext }: { phase: string; browsers: Browsers; adding: { key: string; name: string; code: string }; onAdd: (b: { key: string; name: string }) => void; onNext: () => void }) {
  const first = browsers?.[0];
  const [copied, setCopied] = useState(false);
  useEffect(() => setCopied(false), [adding.code]);
  if (phase === "paired")
    return (
      <Interactive className="ob-own ob-card ob-browser ob-lit-card">
        <BrowserArt on />
        <div className="ob-actions"><span className="ob-fine">I ask before I act on a site, and never type passwords or card numbers.</span><button className="ob-btn lamp" autoFocus onClick={onNext}>Continue</button></div>
      </Interactive>
    );
  if (phase === "adding" && browsers?.length !== 0) {
    const firefox = adding.key === "firefox";
    return (
      <Interactive className="ob-own ob-card ob-browser">
        <ol className="ob-steps big">
          <li><span>{firefox ? <>Firefox asks about Pyxi. Press <b>Add</b>.</> : <>Press <b>{adding.key === "edge" ? "Get" : "Add to Chrome"}</b>, then <b>Add extension</b>.</>}{adding.key === "edge" && <small>Edge may first ask to allow extensions from other stores. Press Allow.</small>}</span></li>
          <li><span>Press the <Puzzle /> at the top right, then <b>Pyxi in your browser</b>.</span></li>
          <li><span>Paste with <kbd>Ctrl</kbd> <kbd>V</kbd>, and press <b>Connect</b>.{adding.code && <small className="ob-code-line">Your code: <b>{adding.code}</b> <button type="button" className="ob-link" onClick={() => { bridge.runAction("copy", adding.code); setCopied(true); }}>{copied ? "Copied" : "Copy again"}</button></small>}</span></li>
        </ol>
        <div className="ob-actions">
          <span className="ob-fine" role="status">I'll see it the moment it connects.</span>
          <button className="ob-btn quiet" onClick={onNext}>Later</button>
          <button className="ob-btn quiet" onClick={() => onAdd(adding)}>Open again</button>
        </div>
      </Interactive>
    );
  }
  return (
    <Interactive className="ob-own ob-card ob-browser">
      <BrowserArt />
      <p className="ob-promise">I ask before I act on a site, and never type passwords or card numbers.</p>
      <div className="ob-actions">
        <span className="ob-fine">
          {browsers === null ? "Looking for your browser."
            : !first ? "I couldn't find Chrome, Edge, Brave or Firefox here. When you have one, it's in Settings, Connect your browser."
            : browsers.length > 1 ? <>Not {first.name}? {browsers.slice(1, 4).map((b) => <button key={b.key} type="button" className="ob-link ob-other" onClick={() => onAdd(b)}>{b.name}</button>)}</>
            : "It's free, and takes about half a minute."}
        </span>
        <button className="ob-btn quiet" onClick={onNext}>{browsers && !first ? "Carry on" : "Maybe later"}</button>
        {first && <button className="ob-btn lamp" autoFocus onClick={() => onAdd(first)}>Add to {first.name}</button>}
      </div>
    </Interactive>
  );
}

function Puzzle() {
  return (
    <svg className="ob-puzzle" viewBox="0 0 24 24" role="img" aria-label="puzzle piece">
      <path d="M20.5 11H19V7a2 2 0 0 0-2-2h-4V3.500a2.500 2.500 0 0 0-5 0V5H4a2 2 0 0 0-2 2v3.800h1.500a2.700 2.700 0 0 1 0 5.400H2V20a2 2 0 0 0 2 2h3.800v-1.500a2.700 2.700 0 0 1 5.400 0V22H17a2 2 0 0 0 2-2v-4h1.500a2.500 2.500 0 0 0 0-5z" />
    </svg>
  );
}

/** A little browser with the firefly at work in it: a form that fills itself in. */
function BrowserArt({ on = false }: { on?: boolean }) {
  return (
    <div className={`ob-window ${on ? "on" : ""}`} aria-hidden="true">
      <span className="bar"><i /><i /><i /><u /><Puzzle /></span>
      <span className="page">
        <span className="left"><i style={{ width: "72%" }} /><i style={{ width: "94%" }} /><i style={{ width: "86%" }} /><i style={{ width: "58%" }} /></span>
        <span className="form"><b><em>Sam Rivera</em></b><b><em>sam@example.com</em></b><b><em>Two seats, Friday</em></b></span>
        <span className="glow" />
      </span>
    </div>
  );
}

const DEMO_TITLES: Record<Demo, [title: string, ask: string, mode: string]> = {
  explain: ["Explain it", "\"What's this about?\"", "Tells"],
  draw: ["Draw it", "\"Draw a 3D chess board.\"", "Draws"],
  build: ["Build it in 3D", "\"Show me how a wind turbine works.\"", "Shows"],
  tidy: ["Do it for me", "\"Tidy my desktop.\"", "Does"],
};
/** The drawn files in the "Tidy my desktop" tile, by the folder each would go to. They are
 * made up: a real desktop's icons are never read or lit, and nothing on the PC is touched. */
const TIDY: [folder: string, files: string[]][] = [
  ["Photos", ["Beach.jpg", "Garden.jpg", "Picnic.jpg"]],
  ["Papers", ["Invoice 118.pdf", "Notes.txt", "Receipt.pdf"]],
];

/** Four tiny demos, drawn here with made-up content; a tap plays one. "Tidy my desktop" asks
 * first, as Pyxi always does before it changes anything: the card lists exactly what it would
 * touch (lighting real desktop icons would mean guessing where they are). */
function Demos({ phase, playing, played, onPlay, onAllow, onNext }: { phase: string; playing: Demo | null; played: Demo[]; onPlay: (d: Demo) => void; onAllow: (yes: boolean) => void; onNext: () => void }) {
  const allow = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (phase === "allow") allow.current?.focus();
  }, [phase]);
  if (phase === "allow")
    return (
      <Interactive className="ob-own ob-card ob-allow ob-lit-card">
        <span className="ob-who"><i />Pixel wants to tidy</span>
        <h3>Move 6 files into 2 folders?</h3>
        <ul className="ob-touch">
          {TIDY.map(([folder, files]) => <li key={folder}><b>{folder}</b><span>{files.join(", ")}</span></li>)}
        </ul>
        <p className="ob-fine">A rehearsal: these six are drawn, not yours. Nothing on your PC is touched. The real one lists your own files like this, deletes nothing, and can be undone.</p>
        <div className="ob-ways">
          <button ref={allow} className="ob-btn lamp" onClick={() => onAllow(true)}>Allow</button>
          <button className="ob-btn" onClick={() => onAllow(false)}>Don't</button>
        </div>
      </Interactive>
    );
  return (
    <Interactive className={`ob-own ob-card ob-demos ${playing === "tidy" ? "ob-lit-card" : ""}`}>
      <div className="ob-tiles">
        {DEMOS.map((d) => (
          <button key={d} className={`ob-tile demo-${d} ${playing === d ? "playing" : ""} ${played.includes(d) ? "played" : ""}`} onClick={() => onPlay(d)}>
            <span className="ob-screen">
              {d === "explain" && <ExplainDemo />}
              {d === "draw" && <DrawDemo />}
              {d === "build" && <BuildDemo />}
              {d === "tidy" && <TidyDemo />}
            </span>
            <b><span className="ob-mode">{DEMO_TITLES[d][2]}</span>{DEMO_TITLES[d][0]}</b>
            <span className="ob-ask">{DEMO_TITLES[d][1]}</span>
          </button>
        ))}
      </div>
      <div className="ob-actions">
        <span className="ob-fine strong">Ask me anything, any time.</span>
        <button className={`ob-btn ${played.length ? "lamp" : ""}`} onClick={onNext}>Carry on</button>
      </div>
    </Interactive>
  );
}

function ExplainDemo() {
  return (
    <>
      <span className="d-page">{[92, 78, 88, 60, 84, 70].map((w, i) => <i key={i} className={i === 2 ? "hit" : ""} style={{ width: `${w}%` }} />)}</span>
      <span className="d-thread" />
      <span className="d-note"><u>The gist</u><i style={{ width: "86%" }} /><i style={{ width: "64%" }} /><i style={{ width: "74%" }} /></span>
    </>
  );
}

/** A chess board in 3D, square by square, then its pieces: what "draw me a chess board" does. */
const BOARD = Array.from({ length: 16 }, (_, i) => [i % 4, Math.floor(i / 4)] as const);
const PIECES: [x: number, y: number, tall: number, dark: boolean][] = [[0, 0, 15, true], [2, 1, 10, true], [1, 2, 10, false], [3, 3, 17, false]];
const onBoard = (x: number, y: number): [number, number] => [80 + (x - y) * 15, 30 + (x + y) * 7.5];
function DrawDemo() {
  return (
    <svg className="d-draw" viewBox="0 0 160 104" aria-hidden="true">
      <path className="d-edge" d="M20 60 L80 90 L140 60 L140 66 L80 97 L20 66 Z" />
      {BOARD.map(([x, y], i) => {
        const at = [onBoard(x, y), onBoard(x + 1, y), onBoard(x + 1, y + 1), onBoard(x, y + 1)];
        return <polygon key={i} className={(x + y) % 2 ? "dark" : ""} points={at.map((p) => p.join(",")).join(" ")} style={{ ["--i" as string]: i }} />;
      })}
      {PIECES.map(([x, y, tall, dark], i) => {
        const [cx, cy] = onBoard(x + 0.5, y + 0.5);
        return (
          <g key={i} className={`d-piece ${dark ? "dark" : ""}`} style={{ ["--i" as string]: i }}>
            <ellipse cx={cx} cy={cy} rx="6" ry="3" />
            <path d={`M${cx - 4.4} ${cy} L${cx - 1.8} ${cy - tall} L${cx + 1.8} ${cy - tall} L${cx + 4.4} ${cy} Z`} />
            <circle cx={cx} cy={cy - tall - 2.4} r="3.4" />
          </g>
        );
      })}
    </svg>
  );
}

function BuildDemo() {
  return (
    <span className="d-model">
      <span className="d-tower" />
      <span className="d-hub">{[0, 1, 2].map((i) => <i key={i} style={{ transform: `rotate(${i * 120}deg)` }} />)}</span>
      <span className="d-ground" />
    </span>
  );
}

function TidyDemo() {
  return (
    <>
      {[0, 1, 2, 3, 4, 5].map((i) => <span key={i} className={`d-file f${i}`} />)}
      <span className="d-folder a"><u>Photos</u></span>
      <span className="d-folder b"><u>Papers</u></span>
    </>
  );
}
