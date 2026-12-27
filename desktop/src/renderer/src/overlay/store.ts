// Overlay state. Every overlay window (one per display) receives every brain event; only the
// primary display's overlay plays audio and records the microphone, so nothing doubles up.
import { useEffect } from "react";
import { type PlanStep, planSteps } from "./jobPlan";
import { create } from "zustand";
import { AudioQueue, RemoteVoice, type Voice } from "../shared/audio";
import { bridge, currentDisplay, onThisDisplay, toLocal } from "../shared/bridge";
import type { Annotation, AnswerCard, BookingCard, BrainEvent, BrainState, DiningCard, FormField, Job, NoteCard, ObjectScene, Pin, PlacesCard, ProductsCard, QuizCard, SceneSpec, Sketchboard, TimelineMoment, Walkthrough, RepairPlan } from "../shared/protocol";
import { detailOf, isWorked } from "./resultText";
import { startChime } from "../shared/chime";
import { brain } from "../shared/socket";
import { type AddressItem, spoken } from "./addressParts";
import { type DictationView, takesOver } from "./dictationText";
import { type PairCodeView, pairCodeAfter } from "./pairCode";

export const display = currentDisplay();
export const isPrimary = display.primary;
// One voice: only the main screen's overlay plays sound. Other monitors' overlays hand their
// clips (a model's narration, a drawing's steps) to it, so everything Pyxi says is one queue.
export const voice: Voice = isPrimary ? new AudioQueue() : new RemoteVoice();
if (isPrimary) {
  bridge.onVoicePlay((c) => {
    const done = (kind: "end" | "cancel") => {
      bridge.voiceEvent({ id: c.id, from: c.from, kind });
    };
    voice.enqueue({
      b64: c.b64,
      text: c.text,
      owner: `remote:${c.id}`,
      onStart: () => bridge.voiceEvent({ id: c.id, from: c.from, kind: "start" }),
      onEnd: () => done("end"),
      onCancel: () => done("cancel"),
    });
  });
  bridge.onVoiceStop((m) => {
    if (!m.ids) voice.stop();
    else m.ids.forEach((id) => voice.stop(`remote:${id}`));
  });
}
// Lines the main screen is saying, kept here until it starts each one (to reveal points in sync).
const pendingSays = new Map<string, { notes?: number[]; turn?: string; annotations: Annotation[] }>();
const sayKey = (e: { index: number; total: number; text: string }) => `${e.index}/${e.total}:${e.text.slice(0, 60)}`;
if (!isPrimary) {
  bridge.onSayStarted((key) => {
    const e = pendingSays.get(key);
    if (!e) return;
    pendingSays.delete(key);
    addAnnotations(e.annotations);
    reveal(e.notes, e.turn);
  });
}

// Answer cards they closed (or that faded). The picture for a card arrives seconds after the
// card, as the same card sent again: it must not bring back one that was closed.
const closedAnswers = new Set<string>();
function answerClosed(card: AnswerCard | null): void {
  if (card) closedAnswers.add(card.id);
}
// The same for the places card: its pictures can arrive after it, as the card sent again.
const closedPlaces = new Set<string>();
const closedProducts = new Set<string>();
const closedQuizzes = new Set<string>();
const closedDining = new Set<string>();
const closedBooking = new Set<string>();

/** A spoken sentence has started: the places it belongs to light up (PlacesCard.tsx). */
function saidSentence(index: number): void {
  const p = useOverlay.getState().places;
  if (p && !p.said.includes(index)) useOverlay.setState({ places: { ...p, said: [...p.said, index] } });
}

export interface LiveAnnotation extends Annotation {
  bornAt: number;
  /** How far the page has carried it from where it was drawn (physical px). */
  off?: [number, number];
  /** What it marks has scrolled out of view. */
  hidden?: boolean;
}

// A mark sent with a spoken line is drawn when the line is said. The page may have scrolled
// by then, so the latest move for each mark is kept and applied when it is drawn.
const shifts = new Map<string, { off: [number, number]; hidden: boolean }>();

interface Clip {
  audio: string | null;
  text: string;
}

export interface ChatLine {
  id: number;
  who: "user" | "agent" | "system";
  agent?: string;
  text: string;
}

interface Request {
  kind: "confirm" | "ask" | "address";
  /** "Is this the address you meant?": the addresses to check, and whether they were heard. */
  addresses?: AddressItem[];
  voice?: boolean;
  handover?: boolean; // their turn in the browser (paying): a Done button, no text box
  secret?: boolean; // a password: typed into a masked box, sent straight to the teammate
  request_id: string;
  agent: string;
  action?: string;
  reason?: string;
  question?: string;
  /** A third button, e.g. "Always allow" (answers "always"). */
  always?: string;
  /** A repair on their PC, laid out: how it stands, what it does, what it can cost, the way back. */
  plan?: RepairPlan;
  /** A PDF form's questions: answered together on one card (FormAsk). */
  fields?: FormField[];
  /** "facts": what Pyxi picked up about them, to tick or leave out. */
  style?: "facts";
}

interface OverlayState {
  connected: boolean;
  state: BrainState;
  paused: boolean;
  /** Background watching is on (the Memory Palace): a steady dot on the notch says so. */
  watching: boolean;
  /** Pyxi is taking its own screenshot: everything it draws (the firefly too) steps aside. */
  capturing: boolean;
  /** The line being spoken. `at` (this window's clock) and `ms` say when it began and how
   * long it is, so the caption can light its words as they are said. */
  caption: { text: string; agent: string; at?: number; ms?: number } | null;
  annotations: LiveAnnotation[];
  flyTo: { x: number; y: number; label: string | null; until: number } | null;
  scene: { spec: SceneSpec; step: number; playing: boolean; hologram: boolean; place: [number, number, number, number] | null } | null;
  palace: { snapshotId: number; timeline: TimelineMoment[] } | null;
  /** A model built from parts. `audioKey` changes when the narration does; `version` on every edit. */
  sketch: { board: Sketchboard; audioKey: string; place: [number, number, number, number] | null } | null;
  /** Where a 3D model or scene is playing (the left edge and width), so cards keep off it. */
  stage: { x: number; w: number } | null;
  object: { spec: ObjectScene; audioKey: string; version: number; restart: boolean; place: [number, number, number, number] | null } | null;
  sceneAudio: Record<string, Record<number, Clip>>;
  walkthrough: { walk: Walkthrough; step: number; playing: boolean } | null;
  walkAudio: Record<number, Clip>;
  jobs: Record<string, Job>;
  jobStatus: Record<string, string>;
  jobFrames: Record<string, string>; // the latest look at each teammate's browser
  jobPlans: Record<string, PlanStep[]>; // each teammate's plan, ticked off as it goes
  handoff: { source: string; target: string; at: number } | null;
  requests: Request[];
  pins: Pin[];
  captureFlash: number;
  listening: boolean;
  /** Dictation's sign (main screen): listening, being written down, or what became of it. */
  dictation: DictationView | null;
  /** The notch's short conversation: the last few exchanges, sentences of one reply merged. */
  chat: ChatLine[];
  notice: { text: string; at: number } | null;
  /** The app Pyxi last looked at ("Chrome"), shown while it reads the screen. */
  seeing: string;
  /** Show Pyxi's words in the notch while it talks (voice settings). */
  captions: boolean;
  /** After a spoken answer the microphone opens again briefly for a follow-up (Voice settings). */
  keepListening: boolean;
  /** A hands-free session: the microphone stays open between turns, with no key. */
  handsFree: boolean;
  /** The note card on screen; `revealed` holds the point numbers written so far. */
  notes: { card: NoteCard; revealed: number[]; markers: boolean; at: number; past?: boolean; turn?: string } | null;
  /** The answer card (a pick, or a teammate's result). Not tied to a window: it stays when the page changes. */
  answerCard: AnswerCard | null;
  /** The places card (where to go and what to get). `said` holds the spoken sentences started so
   * far, which light its places; `tied` is false once the page it pointed at has gone. */
  places: { card: PlacesCard; said: number[]; tied: boolean; at: number } | null;
  /** Things to buy that Pyxi found in the background, on small picture cards at the side. */
  products: ProductsCard | null;
  quiz: QuizCard | null;
  dining: DiningCard | null;
  /** Where to book what they asked for: the places to choose from (BookingCard.tsx). */
  booking: BookingCard | null;
  /** A worked answer (a sheet's breakdown, a split bill): shown whole on the result sheet
   * instead of as a one-line notice in the notch. */
  worked: OverlayState["toasts"][number] | null;
  guide: { step: number; total: number | null; goal: string; label: string; action: string } | null;
  /** The pairing code on Pyxi's own card while the browser add-on is being added (pairCode.ts). */
  pairCode: PairCodeView | null;
  /** What Pyxi's hands are doing right now ("Clicking Save"), while she has the mouse. */
  driving: string | null;
  /** A guide they finished themselves: a brief moment of light where they made the last move. */
  cheer: { x: number; y: number; at: number } | null;
  /** Finished background jobs, shown quietly as cards (newest first). */
  toasts: { job_id: string; agent: string; ok: boolean; title: string; body: string; link?: string | null; files: string[]; changes: string[]; notes: string[]; actions: string[]; calendar?: string | null; retry?: string | null }[];
  /** The first-run tour is playing on some screen (overlay/onboarding): the notch keeps its own hint back. */
  touring: boolean;
  /** The brain said the tour has not been seen yet (or broke off last time). */
  tourDue: boolean;
  /** From the brain's hello, for the tour: could they join the beta, and is the brain scripted (demo mode)? */
  beta: { joined: boolean; can_join: boolean; own_key?: boolean } | null;
  demo: boolean;
  /** The tour is drawing its own firefly, so the one beside the cursor steps aside. */
  tourFirefly: boolean;
  /** When the tour's firefly landed in the notch: it glows once. */
  notchGlow: number;
  dismissToast(id: string): void;
  closeNotes(): void;
  closeAnswer(): void;
  closePlaces(): void;
  closeProducts(): void;
  closeQuiz(): void;
  closeDining(): void;
  closeBooking: () => void;
  closeWorked(): void;
  setStep(step: number): void;
  setPlaying(p: boolean): void;
  closeScene(): void;
  closeObject(): void;
  closeSketch(): void;
  toggleHologram(): void;
  setWalkStep(step: number): void;
  closeWalkthrough(): void;
  answer(id: string, value: unknown): void;
  dismissAll(): void;
}

/** A 3D panel says where it stands while it is up; the cards at the side read it (cardPlace.ts). */
export function useStage(up: boolean, x: number, w: number): void {
  useEffect(() => {
    if (!up) return;
    const mine = { x, w };
    useOverlay.setState({ stage: mine });
    return () => useOverlay.setState((s) => (s.stage === mine ? { stage: null } : {}));
  }, [up, x, w]);
}

export const useOverlay = create<OverlayState>((set, get) => ({
  // What the socket really is: a store made again under a live one (a hot reload in dev) said
  // "Can't reach Pyxi's brain" for as long as the brain answered.
  connected: !!brain.connected,
  state: "idle",
  paused: false,
  watching: false,
  capturing: false,
  caption: null,
  annotations: [],
  flyTo: null,
  scene: null,
  palace: null,
  stage: null,
  object: null,
  sketch: null,
  sceneAudio: {},
  walkthrough: null,
  walkAudio: {},
  jobs: {},
  jobStatus: {},
  jobFrames: {},
  jobPlans: {},
  handoff: null,
  requests: [],
  pins: [],
  captureFlash: 0,
  listening: false,
  dictation: null,
  chat: [],
  notice: null,
  seeing: "",
  captions: true,
  keepListening: false,
  handsFree: false,
  notes: null,
  answerCard: null,
  places: null,
  products: null,
  quiz: null,
  dining: null,
  booking: null,
  worked: null,
  guide: null,
  pairCode: null,
  driving: null,
  cheer: null,
  toasts: [],
  touring: false,
  tourDue: false,
  beta: null,
  demo: false,
  tourFirefly: false,
  notchGlow: 0,
  dismissToast: (id) => set({ toasts: get().toasts.filter((t) => t.job_id !== id) }),
  closeNotes: () => set({ notes: null }),
  closeAnswer: () => {
    answerClosed(get().answerCard);
    set({ answerCard: null });
  },
  closeDining: () => {
    const d = get().dining;
    if (d) closedDining.add(d.id);
    set({ dining: null });
  },
  closeBooking: () => {
    const b = get().booking;
    if (b) closedBooking.add(b.id);
    set({ booking: null });
  },
  closeProducts: () => {
    const p = get().products;
    if (p) closedProducts.add(p.id);
    set({ products: null });
  },
  closeQuiz: () => {
    const q = get().quiz;
    if (!q) return;
    closedQuizzes.add(q.id);
    brain.send({ type: "quiz", id: q.id, action: "close" });
    set({ quiz: null });
  },
  closePlaces: () => {
    const p = get().places;
    if (p) closedPlaces.add(p.card.id);
    set({ places: null });
  },
  closeWorked: () => set({ worked: null }),
  setStep: (step) => {
    const s = get().scene;
    if (!s) return;
    const clamped = Math.max(0, Math.min(step, s.spec.steps.length - 1));
    set({ scene: { ...s, step: clamped } });
  },
  setPlaying: (playing) => {
    const s = get().scene;
    if (s) set({ scene: { ...s, playing } });
  },
  closeScene: () => {
    voice.stop("scene");
    set({ scene: null, palace: null });
  },
  closeSketch: () => {
    voice.stop("sketch");
    set({ sketch: null });
  },
  closeObject: () => {
    voice.stop("object");
    set({ object: null });
  },
  toggleHologram: () => {
    const s = get().scene;
    if (s) set({ scene: { ...s, hologram: !s.hologram } });
  },
  setWalkStep: (step) => {
    const w = get().walkthrough;
    if (w) set({ walkthrough: { ...w, step: Math.max(0, Math.min(step, w.walk.steps.length - 1)) } });
  },
  closeWalkthrough: () => {
    voice.stop();
    set({ walkthrough: null });
  },
  answer: (id, value) => {
    brain.send({ type: "answer", request_id: id, value });
    set({ requests: get().requests.filter((r) => r.request_id !== id) });
  },
  dismissAll: () => {
    voice.stop();
    brain.send({ type: "interrupt" });
    if (get().guide) brain.send({ type: "guide_cancel" });
    answerClosed(get().answerCard);
    const p = get().places;
    if (p) closedPlaces.add(p.card.id);
    get().closeProducts();
    get().closeQuiz();
    get().closeDining();
    get().closeBooking();
    set({ annotations: [], scene: null, palace: null, object: null, sketch: null, notes: null, answerCard: null, places: null, worked: null, guide: null, walkthrough: null, caption: null, flyTo: null, pins: [] });
  },
}));

/** "chrome.exe" -> "Chrome", "WINWORD" -> "Word". */
const APP_NAMES: Record<string, string> = { winword: "Word", excel: "Excel", powerpnt: "PowerPoint", msedge: "Edge", code: "VS Code", explorer: "File Explorer" };
export function prettyApp(app: string): string {
  const base = app.replace(/\.exe$/i, "").trim();
  const known = APP_NAMES[base.toLowerCase()];
  if (known) return known;
  return base ? base[0].toUpperCase() + base.slice(1) : "";
}

/** Write the next note point(s): the ones the sentence names, or (without markers) the next one. */
// Pyxi starts talking before the cue card has finished arriving: points named in a sentence
// that's already playing are remembered and shown the moment the card lands.
let earlyNotes: number[] = [];
let earlyTurn: string | undefined;

/** Clear the spoken caption once Pyxi has really finished talking (not at a fixed moment, which
 * left it stuck on screen whenever audio was still playing then). */
let captionTimer: number | undefined;
function clearCaptionWhenQuiet(): void {
  window.clearTimeout(captionTimer);
  const check = () => {
    const { state } = useOverlay.getState();
    if (voice.busy || (state !== "idle" && state !== "listening")) captionTimer = window.setTimeout(check, 600);
    else {
      const shown = useOverlay.getState().caption;
      captionTimer = window.setTimeout(() => {
        // Only the caption we were waiting on: a new line may have started meanwhile.
        if (!voice.busy && useOverlay.getState().caption === shown) useOverlay.setState({ caption: null });
      }, 2500);
    }
  };
  check();
}

/** `turn`: the answer the spoken line belongs to. The last lines of one answer can still be
 *  playing when the next one's card is up: its point 3 is not this card's point 3. */
function reveal(numbers: number[] | undefined, turn?: string): void {
  const n = useOverlay.getState().notes;
  if (n?.turn && turn && n.turn !== turn) return;
  if (!n) {
    if (turn !== earlyTurn) earlyNotes = [];
    earlyTurn = turn;
    if (numbers?.length) earlyNotes = [...new Set([...earlyNotes, ...numbers])];
    return;
  }
  const markers = n.markers || !!numbers?.length;
  let next = numbers?.length ? numbers : [];
  if (!markers) {
    const pending = n.card.items.map((i) => i.n).filter((x) => !n.revealed.includes(x));
    next = pending.slice(0, 1);
  }
  if (!next.length && n.markers === markers) return;
  useOverlay.setState({ notes: { ...n, markers, revealed: [...new Set([...n.revealed, ...next])] } });
}

function onDisplay(a: Annotation): boolean {
  const p = a.at ?? (a.rect ? [a.rect[0] + a.rect[2] / 2, a.rect[1] + a.rect[3] / 2] : null);
  return !!p && onThisDisplay(p[0], p[1]);
}

function addAnnotations(list: Annotation[]): void {
    const now = performance.now();
  const mine = list.filter(onDisplay).map((a) => ({ ...a, bornAt: now, ...shifts.get(a.id) }));
  // A new click target replaces the old one.
  if (mine.some((a) => a.guide)) useOverlay.setState((s) => ({ annotations: s.annotations.filter((a) => !a.guide) }));
  if (!mine.length) return;
  const point = mine.find((a) => a.kind === "point" && a.at);
  useOverlay.setState((s) => ({
    annotations: [...s.annotations.filter((a) => now - a.bornAt < a.ttl_s * 1000), ...mine],
    flyTo: point?.at ? { x: point.at[0], y: point.at[1], label: point.label, until: now + 3400 } : s.flyTo,
  }));
}

/** Is a brain-placed rect on this overlay's display? Unplaced things go to the main screen. */
function placedHere(place: [number, number, number, number] | null | undefined): boolean {
  return place ? onThisDisplay(place[0] + place[2] / 2, place[1] + place[3] / 2) : isPrimary;
}

function sceneOnThisDisplay(spec: SceneSpec, place?: [number, number, number, number] | null): boolean {
  if (place) return placedHere(place);
  const r = spec.anchor?.rect;
  if (r) return onThisDisplay(r[0] + r[2] / 2, r[1] + r[3] / 2);
  const rects = spec.nodes.map((n) => n.screen_rect).filter(Boolean) as number[][];
  if (rects.length) return onThisDisplay(rects[0][0] + rects[0][2] / 2, rects[0][1] + rects[0][3] / 2);
  return isPrimary;
}

brain.onStatus((up) => {
  useOverlay.setState({ connected: up });
  if (!up) {
    document.documentElement.classList.remove("capturing");
    // (A tour that was playing ends with the brain: the cursor's firefly must not stay hidden.)
    useOverlay.setState({ capturing: false, touring: false, tourFirefly: false });
  }
});

let lineId = 0;
let replyOpen = false; // later sentences of the same reply join the open line
function pushLine(line: Omit<ChatLine, "id">): void {
  useOverlay.setState((s) => {
    const last = s.chat[s.chat.length - 1];
    if (line.who === "agent" && replyOpen && last?.who === "agent" && last.agent === line.agent) {
      return { chat: [...s.chat.slice(0, -1), { ...last, text: `${last.text} ${line.text}` }] };
    }
    return { chat: [...s.chat.slice(-11), { ...line, id: ++lineId }] };
  });
  replyOpen = line.who === "agent";
}

// A new version downloaded in the background: offer it in the notch, like a finished job.
if (isPrimary)
  bridge.onUpdateReady(({ version }) =>
    useOverlay.setState((s) => ({
      toasts: [
        {
          job_id: "update",
          agent: "Pyxi",
          ok: true,
          title: `Pyxi ${version} is ready`,
          body: "Restart to update. It takes about a minute, and Pyxi opens again by itself. Or keep going: it updates next time you quit.",
          files: [],
          changes: [],
          notes: [],
          actions: ["update"],
        },
        ...s.toasts.filter((t) => t.job_id !== "update"),
      ].slice(0, 3),
    })),
  );

brain.on((e: BrainEvent) => {
  switch (e.type) {
    case "hello":
    case "settings":
      // The first-run tour is due (only "hello" says so): the main screen asks for it (overlay/onboarding).
      if (e.onboarding) useOverlay.setState({ tourDue: e.onboarding.due || e.onboarding.active });
      if (e.type === "hello") useOverlay.setState({ beta: e.beta ?? null, demo: !!e.demo });
      useOverlay.setState({ state: e.state, paused: e.privacy_paused, watching: !!e.ambient_memory && !e.privacy_paused, captions: e.voice?.captions ?? true, keepListening: !!e.voice?.keep_listening, jobs: Object.fromEntries(e.jobs.map((j) => [j.id, j])) });
      break;
    case "state":
      useOverlay.setState({ state: e.state });
      if (e.state === "idle") clearCaptionWhenQuiet();
      break;
    case "user":
      replyOpen = false;
      earlyNotes = [];
      pendingSays.clear();
      pushLine({ who: "user", text: e.text });
      // The card on screen now belongs to an earlier question. It stays for this one ("what does
      // point 2 mean?") and goes when this one is answered.
      useOverlay.setState((s) => (s.notes ? { notes: { ...s.notes, past: true } } : {}));
      break;
    case "turn_done":
      replyOpen = false;
      if (useOverlay.getState().notes?.past) useOverlay.setState({ notes: null });
      break;
    case "notice": // a heads-up (a private window, the voice is ready): shown, the reply goes on
      useOverlay.setState({ notice: { text: e.message, at: performance.now() } });
      break;
    case "error":
      replyOpen = false;
      pushLine({ who: "system", text: e.message });
      useOverlay.setState({ notice: { text: e.message, at: performance.now() } });
      break;
    case "say":
      if (e.text) pushLine({ who: "agent", agent: e.agent, text: e.text });
      if (isPrimary) {
        voice.enqueue({
          b64: e.audio,
          text: e.text,
          onStart: () => {
            useOverlay.setState({ caption: { text: e.text, agent: e.agent, at: performance.now(), ms: e.duration_s * 1000 } });
            addAnnotations(e.annotations);
            reveal(e.notes, e.turn);
            saidSentence(e.index);
            bridge.sayStarted(sayKey(e)); // other monitors reveal their points now too
          },
        });
      } else pendingSays.set(sayKey(e), { notes: e.notes, turn: e.turn, annotations: e.annotations });
      break;
    case "stop_audio":
      voice.stop(); // every window: the main screen's player, and anything queued from here
      pendingSays.clear();
      break;
    case "annotate":
      addAnnotations(e.annotations);
      break;
    case "clear":
      // The screen moved on (another window, or Pyxi was asked to clear): drop everything that
      // points at specific pixels.
      useOverlay.setState((s) => ({
        annotations: [],
        flyTo: null,
        notes: null,
        sketch: null,
        // The places card stays (its buttons are what it is for), but it no longer points at
        // a page that has gone.
        places: s.places ? { ...s.places, tied: false } : null,
      }));
      break;
    case "shift": {
      for (const m of e.moves) shifts.set(m.id, { off: [m.dx, m.dy], hidden: m.hidden });
      if (shifts.size > 200) for (const id of [...shifts.keys()].slice(0, 100)) shifts.delete(id);
      useOverlay.setState((s) => ({
        annotations: s.annotations.map((a) => (shifts.has(a.id) ? { ...a, ...shifts.get(a.id) } : a)),
      }));
      break;
    }
    case "capture_hide":
      document.documentElement.classList.add("capturing");
      useOverlay.setState({ capturing: true });
      // Never stay invisible if the "show" is lost (a reconnect mid-capture).
      window.setTimeout(() => {
        document.documentElement.classList.remove("capturing");
        useOverlay.setState({ capturing: false });
      }, 1500);
      break;
    case "capture_show":
      document.documentElement.classList.remove("capturing");
      useOverlay.setState({ capturing: false });
      break;
    case "capture":
      useOverlay.setState({ captureFlash: performance.now(), seeing: e.excluded ? "" : prettyApp(e.app) });
      break;
    case "scene":
      if (!sceneOnThisDisplay(e.scene, e.place)) {
        useOverlay.setState({ scene: null, object: null }); // the new one opens on another screen
        break;
      }
      useOverlay.setState({ scene: { spec: e.scene, step: 0, playing: e.scene.auto_play, hologram: e.scene.mode === "hologram", place: e.place ?? null }, palace: null, object: null });
      break;
    case "object":
      // Models open on the screen the brain placed them on (the one you're looking at); an edit
      // keeps the same id so the view keeps its camera.
      if (!placedHere(e.place)) {
        useOverlay.setState({ object: null, scene: null }); // the new model opens on another screen
        break;
      }
      useOverlay.setState((s) => ({
          object: { spec: e.scene, audioKey: e.audio_key, restart: e.restart, place: e.place ?? null, version: (s.object?.spec.id === e.scene.id ? s.object.version : 0) + 1 },
          scene: null,
          palace: null,
        }));
      break;
    case "palace":
      if (isPrimary || sceneOnThisDisplay(e.scene))
        useOverlay.setState({
          scene: { spec: e.scene, step: 0, playing: false, hologram: true, place: null },
          palace: { snapshotId: e.snapshot_id, timeline: e.timeline },
        });
      break;
    case "sketch":
      // A new drawing replaces the old one, on the screen you're looking at.
      useOverlay.setState({
        sketch: placedHere(e.place) ? { board: e.board, audioKey: e.audio_key, place: e.place ?? null } : null,
      });
      break;
    case "scene_audio":
      useOverlay.setState((s) => ({
        sceneAudio: { ...s.sceneAudio, [e.scene_id]: { ...(s.sceneAudio[e.scene_id] ?? {}), [e.step]: { audio: e.audio, text: e.text } } },
      }));
      break;
    case "walkthrough":
      if (isPrimary) useOverlay.setState({ walkthrough: { walk: e.walkthrough, step: 0, playing: true }, walkAudio: {} });
      break;
    case "walkthrough_audio":
      useOverlay.setState((s) => ({ walkAudio: { ...s.walkAudio, [e.step]: { audio: e.audio, text: e.text } } }));
      break;
    case "job":
      useOverlay.setState((s) => ({ jobs: { ...s.jobs, [e.job.id]: e.job } }));
      break;
    case "job_event":
      if (e.event === "status" && typeof e.data.message === "string")
        useOverlay.setState((s) => ({ jobStatus: { ...s.jobStatus, [e.job_id]: e.data.message as string } }));
      else if (e.event === "plan" && Array.isArray(e.data.steps))
        useOverlay.setState((s) => ({ jobPlans: { ...s.jobPlans, [e.job_id]: planSteps(e.data.steps as unknown[]) } }));
      break;
    case "job_frame":
      useOverlay.setState((s) => ({ jobFrames: { ...s.jobFrames, [e.job_id]: e.image } }));
      break;
    case "handoff":
      useOverlay.setState({ handoff: { source: e.source, target: e.target, at: performance.now() } });
      break;
    case "driving":
      useOverlay.setState({ driving: e.doing ?? null });
      break;
    case "hands_free":
      useOverlay.setState({ handsFree: e.on });
      break;
    case "request_closed":
      useOverlay.setState((s) => ({ requests: s.requests.filter((r) => r.request_id !== e.request_id) }));
      break;
    case "confirm":
      if (isPrimary) useOverlay.setState((s) => ({ requests: [...s.requests, { kind: "confirm", ...e }] }));
      break;
    case "ask":
      if (isPrimary) useOverlay.setState((s) => ({ requests: [...s.requests, { kind: "ask", ...e }] }));
      break;
    case "check_address":
      if (isPrimary) useOverlay.setState((s) => ({ requests: [...s.requests, { kind: "address", ...e }] }));
      break;
    case "address_voice":
      if (isPrimary) spoken(e);
      break;
    case "notes": {
      const r = e.card.region;
      const mine = r ? onThisDisplay(r[0] + r[2] / 2, r[1] + r[3] / 2) : isPrimary;
      const cur = useOverlay.getState().notes;
      if (cur && cur.card.id === e.card.id) {
        // The same card, filling in point by point: keep what's already been revealed.
        if (mine) useOverlay.setState({ notes: { ...cur, card: e.card, past: false } });
        break;
      }
      const early = (earlyTurn && e.turn && earlyTurn !== e.turn ? [] : earlyNotes).filter((x) => e.card.items.some((i: { n: number }) => i.n === x));
      earlyNotes = [];
      if (mine) useOverlay.setState({ notes: { card: e.card, revealed: early, markers: early.length > 0, at: performance.now(), turn: e.turn } });
      break;
    }
    case "answer":
      if (e.again) closedAnswers.delete(e.card.id); // asked for again (Chat's Recent): closed or not
      // On the main screen, and it survives "clear": opening the shop is what its button is for.
      if (isPrimary && !closedAnswers.has(e.card.id)) useOverlay.setState({ answerCard: e.card });
      break;
    case "answer_gone": {
      // They moved on to another page and asked something else: the pick's card goes.
      closedAnswers.add(e.id);
      if (useOverlay.getState().answerCard?.id === e.id) useOverlay.setState({ answerCard: null });
      break;
    }
    case "products":
      if (e.again) closedProducts.delete(e.card.id);
      // On the main screen, whatever they are doing there; it stays through "clear" of marks.
      if (isPrimary && !closedProducts.has(e.card.id)) useOverlay.setState({ products: e.card });
      break;
    case "quiz":
      if (e.again) closedQuizzes.delete(e.card.id);
      if (isPrimary && !closedQuizzes.has(e.card.id)) useOverlay.setState({ quiz: e.card });
      break;
    case "quiz_gone":
      closedQuizzes.add(e.id);
      if (useOverlay.getState().quiz?.id === e.id) useOverlay.setState({ quiz: null });
      break;
    case "booking":
      if (e.again) closedBooking.delete(e.card.id);
      if (isPrimary && !closedBooking.has(e.card.id)) useOverlay.setState({ booking: e.card });
      break;
    case "dining":
      if (e.again) closedDining.delete(e.card.id);
      if (isPrimary && !closedDining.has(e.card.id)) useOverlay.setState({ dining: e.card });
      break;
    case "places": {
      // On the main screen, like the answer card: it is a card to act on, and it survives
      // "clear". The same card sent again (a picture arrived) keeps what has been said.
      if (e.again) closedPlaces.delete(e.card.id);
      if (!isPrimary || closedPlaces.has(e.card.id)) break;
      const cur = useOverlay.getState().places;
      const same = cur && cur.card.id === e.card.id;
      useOverlay.setState({ places: { card: e.card, said: same ? cur.said : [], tied: same ? cur.tied : true, at: same ? cur.at : performance.now() } });
      break;
    }
    case "guide":
      useOverlay.setState({
        guide: e.active ? { step: e.step ?? 1, total: e.total ?? null, goal: e.goal ?? "", label: e.label ?? "", action: e.action ?? "click" } : null,
      });
      if (!e.active) useOverlay.setState((s) => ({ annotations: s.annotations.filter((a) => !a.guide) }));
      if (!e.active && e.finished && e.at && onThisDisplay(e.at[0], e.at[1])) {
        const [x, y] = toLocal(e.at[0], e.at[1]);
        useOverlay.setState({ cheer: { x, y, at: performance.now() } });
        setTimeout(() => useOverlay.setState({ cheer: null }), 2600);
      }
      break;
    case "alarm":
      if (isPrimary) startChime(); // the card and the spoken line come with it
      break;
    case "job_ready":
      if (isPrimary) {
        const { type: _type, ...told } = e;
        // The detail never repeats the headline (resultText.ts): live, a finished notice read
        // the same sentence twice.
        const toast = { ...told, body: detailOf(told.title, told.body) };
        if (isWorked(toast)) {
          // A worked answer (a sheet's breakdown, a split bill) gets the result sheet, and only
          // that: the same result is never on two surfaces.
          useOverlay.setState((s) => ({ worked: toast, toasts: s.toasts.filter((t) => t.job_id !== e.job_id) }));
          break;
        }
        // Results drop down from the notch, one at a time (newest first).
        useOverlay.setState((s) => ({ toasts: [toast, ...s.toasts.filter((t) => t.job_id !== e.job_id)].slice(0, 3) }));
      }
      break;
    case "browser": // a browser add-on being paired: the code on Pyxi's own card (pairCode.ts)
      if (isPrimary) useOverlay.setState((s) => ({ pairCode: pairCodeAfter(s.pairCode, e, performance.now()) }));
      break;
    case "action":
      if (isPrimary) bridge.runAction(e.kind, e.value);
      break;
    case "dictated":
      // The sign on the main screen says what became of the words (overlay/DictationSign.tsx).
      if (isPrimary && takesOver(useOverlay.getState().dictation, e.how))
        useOverlay.setState({ dictation: { phase: "done", how: e.how, text: e.text, note: e.note, at: performance.now() } });
      break;
    case "pins":
      useOverlay.setState({ pins: e.pins.filter((p) => onThisDisplay(p.rect[0], p.rect[1])) });
      break;
    case "onboarding":
      // Every screen knows the tour is on (it plays on one of them); see overlay/onboarding.
      if (e.event === "start") useOverlay.setState({ touring: true, tourFirefly: true });
      // The tour draws its own firefly, except while they talk and point (the cursor's own does that).
      else if (e.event === "step") useOverlay.setState({ touring: true, tourFirefly: e.step !== "talk" && e.step !== "screen" });
      else if (e.event === "ended") {
        useOverlay.setState({ touring: false, tourFirefly: false });
        // Played on another screen: the notch (here, on the main one) still glows at its end.
        const last = useOverlay.getState().notchGlow;
        if (isPrimary && e.how === "finished" && performance.now() - last > 10000) useOverlay.setState({ notchGlow: performance.now() });
      }
      break;
  }
});

