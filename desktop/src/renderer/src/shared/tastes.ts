/**
 * The tastes, as the windows live them: which offer cards are waiting and which one is up, what
 * the app remembers about its offers (once a day, "Not now"), and what each card needs to sell
 * with what the person just did: the last line spoken in a Google voice, the model they built,
 * their routine's runs, their connection.
 *
 * It listens to the brain and to the account (shared/account.ts). The rules themselves are the
 * plain functions in shared/offers.ts; this only feeds them and keeps what they decide. The
 * card is drawn by overlay/OfferCard.tsx on the main screen, which also says when Pyxi is quiet.
 *
 * The brain's `taste` event (shared/protocol.ts) moves the count at once and says what was
 * done. An older brain sends none, and it is not needed for any of it: a taste running out is seen in the account's own `features` the next time the
 * account is fetched, which the app asks for after every turn and every finished job.
 */
import { create } from "zustand";
import { trialDaysLeft, useAccount } from "./account";
import { accessOf, standingOf } from "./features";
import { afterDeclined, afterShown, nextOffer, NO_MEMORY, offerable, type OfferKind, type OfferMemory, ranOut, readMemory, trialMoment, usedUp } from "./offers";
import type { AccountState, BrainEvent, FeatureId, ObjectScene, RoutineInfo } from "./protocol";
import { brain } from "./socket";

/** One run of the routine the taste is for, as this app saw it. */
export interface RoutineRun {
  /** When (ms). */
  at: number;
  /** What it did, if the brain said. */
  did: string;
}

export interface TasteStore {
  waiting: OfferKind[];
  showing: { kind: OfferKind; at: number; moment: "day5" | "last" | null } | null;
  memory: OfferMemory;
  /** Something has finished since the last card: a card only ever follows a finished thing. */
  finished: boolean;
  /** Counts the things that finish: the quiet before a card is counted from the latest one. */
  finishes: number;
  /** The last line spoken in a Google voice, with its sound: "Hear the difference" plays it. */
  voiceClip: { text: string; audio: string } | null;
  /** The built-in voice's reading of a sentence, when the brain has made one for the card. */
  localClip: { text: string; audio: string | null; asked: string } | null;
  /** The model built with the taste, kept on this PC. */
  model: { spec: ObjectScene; at: number } | null;
  /** The routine the taste is for (the app's best knowledge), and its runs. */
  routine: { id: string; task: string; next_run: number | null } | null;
  runs: RoutineRun[];
  /** The connection the taste is for, and what Pyxi did with it (when the brain said). */
  integration: { id: string; name: string; did: string[] } | null;
  /** The server's own sentence from the last refusal of each feature. */
  refused: Partial<Record<FeatureId, string>>;
}

const KEY = "pyxi.tastes.v1";
const MODEL_KEY = "pyxi.tastes.model.v1";
const MODEL_MAX = 1_500_000; // a model bigger than this (a photo inside it) is kept without its photo

function load<T>(key: string): T | null {
  try {
    const raw = typeof localStorage === "undefined" ? null : localStorage.getItem(key);
    return raw ? (JSON.parse(raw) as T) : null;
  } catch {
    return null;
  }
}
function save(key: string, value: unknown): void {
  try {
    if (typeof localStorage === "undefined") return;
    if (value === null) localStorage.removeItem(key);
    else localStorage.setItem(key, JSON.stringify(value));
  } catch {
    /* a full or closed store loses the memory, never the app */
  }
}

interface Kept {
  memory?: unknown;
  routine?: TasteStore["routine"];
  runs?: RoutineRun[];
  integration?: TasteStore["integration"];
}

export const useTastes = create<TasteStore>(() => ({
  waiting: [],
  showing: null,
  memory: NO_MEMORY,
  finished: false,
  finishes: 0,
  voiceClip: null,
  localClip: null,
  model: null,
  routine: null,
  runs: [],
  integration: null,
  refused: {},
}));

function keep(): void {
  const s = useTastes.getState();
  if (!s.memory.who) return;
  save(KEY, { memory: s.memory, routine: s.routine, runs: s.runs, integration: s.integration } satisfies Kept);
}

function keepModel(spec: ObjectScene): void {
  const model = { spec, at: Date.now() };
  useTastes.setState({ model });
  let text = JSON.stringify(model);
  if (text.length > MODEL_MAX) text = JSON.stringify({ ...model, spec: { ...spec, photo: null } });
  if (text.length <= MODEL_MAX * 2) save(MODEL_KEY, { who: useTastes.getState().memory.who, ...JSON.parse(text) });
}

/** Whose account this is now: its memory is read back (a second account starts clean). */
function own(account: AccountState | null): void {
  const who = account?.signed_in ? account.email || "account" : "";
  if (who === useTastes.getState().memory.who) return;
  if (!who) {
    useTastes.setState({ memory: NO_MEMORY, waiting: [], showing: null });
    return;
  }
  const kept = load<Kept>(KEY);
  const memory = readMemory(kept?.memory, who);
  const mine = (kept?.memory as { who?: string } | undefined)?.who === who;
  const model = load<{ who?: string; spec?: ObjectScene; at?: number }>(MODEL_KEY);
  useTastes.setState({
    memory,
    routine: mine && kept?.routine ? kept.routine : null,
    runs: mine && Array.isArray(kept?.runs) ? kept.runs.slice(-3) : [],
    integration: mine && kept?.integration ? kept.integration : null,
    model: model?.who === who && model.spec ? { spec: model.spec, at: Number(model.at) || 0 } : null,
  });
}

function wait(kind: OfferKind): void {
  useTastes.setState((s) => (s.waiting.includes(kind) || s.showing?.kind === kind ? s : { waiting: [...s.waiting, kind] }));
}

// The Google voice being used, and how many of its lines were heard since the account was last
// read: a line counts as a Google one only while the taste still had lines for it.
let engine = "kokoro";
let saidSince = 0;
// The last model that came up, and whether the next one is the taste's own.
let lastModel: { spec: ObjectScene; at: number } | null = null;
let modelDue = false;
let routinesNow: RoutineInfo[] = [];

function tasteRoutine(): RoutineInfo | null {
  if (routinesNow.length === 1) return routinesNow[0];
  const known = useTastes.getState().routine;
  const same = known && routinesNow.find((r) => r.id === known.id);
  if (same) return same;
  // The one that ran most recently is the one a run was just counted for.
  return [...routinesNow].filter((r) => r.last_run).sort((a, b) => (b.last_run ?? 0) - (a.last_run ?? 0))[0] ?? null;
}

/** The account changed: what ran out, what was used. */
function accountChanged(before: AccountState | null, after: AccountState | null): void {
  own(after);
  if (before?.features !== after?.features) saidSince = 0;
  if (!offerable(after)) {
    // Pro, Max, a tester, signed out: nothing waits and nothing stays up.
    if (useTastes.getState().waiting.length || useTastes.getState().showing) useTastes.setState({ waiting: [], showing: null });
    return;
  }
  // A run of the routine came off the taste.
  const was = accessOf(before, "routines");
  const now = accessOf(after, "routines");
  const leftWas = was.access === "taste" ? was.left : null;
  const leftNow = now.access === "taste" ? now.left : standingOf(now) === "spent" ? 0 : null;
  if (leftWas !== null && leftNow !== null && leftNow < leftWas) noteRun("");
  for (const f of ranOut(before, after)) {
    if (useTastes.getState().memory.ran_out.includes(f)) continue;
    if (f === "models_3d") {
      if (lastModel && Date.now() - lastModel.at < 600_000) keepModel(lastModel.spec);
      else modelDue = true;
    }
    wait(f);
  }
}

let lastRunNoted = 0;
function noteRun(did: string, name = "", nextRun: number | null = null, id = ""): void {
  const at = Date.now();
  const r = tasteRoutine();
  useTastes.setState((s) => {
    // The brain's own word about a run and the count going down are the same run.
    const runs = at - lastRunNoted < 20_000 && s.runs.length ? [...s.runs.slice(0, -1), { at: s.runs[s.runs.length - 1].at, did: did || s.runs[s.runs.length - 1].did }] : [...s.runs, { at, did }].slice(-3);
    const routine = name || r ? { id: id || r?.id || s.routine?.id || "", task: name || r?.task || s.routine?.task || "", next_run: nextRun ?? r?.next_run ?? s.routine?.next_run ?? null } : s.routine;
    return { runs, routine };
  });
  lastRunNoted = at;
  keep();
}

useAccount.subscribe((s, before) => {
  if (s.account !== before.account) accountChanged(before.account, s.account);
});

brain.on((e: BrainEvent) => {
  switch (e.type) {
    case "hello":
    case "settings":
      if (e.voice) engine = e.voice.engine;
      break;
    case "voice_catalog":
      engine = e.voice.engine;
      break;
    case "say": {
      const account = useAccount.getState().account;
      const a = accessOf(account, "cloud_voice");
      if (!e.audio || !e.text.trim() || engine === "kokoro" || !offerable(account) || a.access !== "taste") break;
      if (saidSince < a.left) useTastes.setState({ voiceClip: { text: e.text, audio: e.audio }, localClip: null });
      saidSince += 1;
      break;
    }
    case "voice_preview": {
      // The built-in voice's reading, asked for by the "Hear the difference" card (askLocalClip).
      if (asking && e.engine === "kokoro") {
        useTastes.setState({ localClip: { text: e.text, audio: e.audio, asked: asking } });
        asking = "";
      }
      break;
    }
    case "object": {
      const account = useAccount.getState().account;
      if (!offerable(account)) break;
      const kept = useTastes.getState().model;
      lastModel = { spec: e.scene, at: Date.now() };
      // The taste's own model: the one that was due, or the same one edited since.
      if (modelDue || kept?.spec.id === e.scene.id) {
        modelDue = false;
        keepModel(e.scene);
      }
      break;
    }
    case "routines":
      routinesNow = e.routines;
      if (useTastes.getState().routine || accessOf(useAccount.getState().account, "routines").access === "taste") {
        const r = tasteRoutine();
        const known = useTastes.getState().routine;
        if (r && (!known || known.id === r.id || !known.id) && accessOf(useAccount.getState().account, "routines").access !== "yes") {
          useTastes.setState({ routine: { id: r.id, task: r.task, next_run: r.enabled ? r.next_run : null } });
          keep();
        }
      }
      break;
    case "connectors": {
      const a = accessOf(useAccount.getState().account, "integrations");
      const known = useTastes.getState().integration;
      const beyond = e.connectors.filter((c) => c.id !== "google" && c.connected);
      // One connection beyond Google while the taste's clock runs: that is the one.
      if (!known && a.access === "taste" && a.bound && beyond.length === 1) {
        useTastes.setState({ integration: { id: beyond[0].id, name: beyond[0].name, did: [] } });
        keep();
      }
      break;
    }
    case "taste": {
      const account = useAccount.getState().account;
      if (!account) break;
      if (e.what === "refused" && e.message) useTastes.setState((s) => ({ refused: { ...s.refused, [e.feature]: e.message } }));
      if (e.feature === "routines" && e.what === "spent") noteRun(e.did ?? "", e.item?.name ?? "", e.next_run ?? null, e.item?.id ?? "");
      if (e.feature === "integrations" && e.item) {
        const item = e.item;
        useTastes.setState((s) => ({ integration: { id: item.id, name: item.name, did: [...(s.integration?.id === item.id ? s.integration.did : []), ...(e.did ? [e.did] : [])].slice(-6) } }));
        keep();
      }
      if (e.feature === "models_3d" && e.what === "spent") modelDue = true;
      // The server's reply carries the features as they now stand: the count moves at once.
      if (e.features) useAccount.setState({ account: { ...account, features: e.features } });
      // Their own try at something whose taste is gone: the card may come back (its own rules
      // decide: not twice in a day, not while a "Not now" is kept). A second routine while the
      // first still has runs is not that: nothing is offered for a taste that is not used up.
      if (e.what === "refused" && usedUp(useAccount.getState().account, e.feature)) wait(e.feature);
      useTastes.setState((s) => ({ finished: true, finishes: s.finishes + 1 }));
      break;
    }
    case "turn_done":
    case "job_ready":
      useTastes.setState((s) => ({ finished: true, finishes: s.finishes + 1 }));
      break;
  }
});

// ---------------------------------------------------------------------------- the card's side
let asking = "";

/** Ask the brain for a sentence in the built-in voice (its answer lands in `localClip`). With a
 * brain that does not take `text` yet, the voice's own sample line comes back instead, and the
 * card says which sentence it is playing. */
export function askLocalClip(text: string, voice: string, speed?: number): void {
  asking = text;
  useTastes.setState({ localClip: null });
  brain.send({ type: "voice_preview", engine: "kokoro", voice, text, ...(speed ? { speed } : {}) });
}
/** Is a built-in reading being waited for? (The Voice area must not play it too.) */
export function comparing(): boolean {
  return asking !== "" || useTastes.getState().showing?.kind === "cloud_voice";
}

/**
 * Called by the card's own clock on the main screen: `quietFor` is how long Pyxi has had
 * nothing under way. Puts the trial's card in line on its two days, and brings up the next
 * card when the rules allow one (shared/offers.ts nextOffer).
 */
export function pump(quietFor: number, now: number = Date.now()): void {
  const account = useAccount.getState().account;
  const s = useTastes.getState();
  if (!offerable(account)) return;
  const moment = account ? trialMoment(account, trialDaysLeft(account, now)) : null;
  if (moment && !s.memory.trial.includes(moment) && !s.waiting.includes("trial") && s.showing?.kind !== "trial") wait("trial");
  const state = useTastes.getState();
  const kind = nextOffer({ waiting: state.waiting, memory: state.memory, account, quietFor, finished: state.finished, showing: !!state.showing, now });
  if (!kind) return;
  useTastes.setState({
    showing: { kind, at: now, moment: kind === "trial" ? moment : null },
    waiting: state.waiting.filter((k) => k !== kind),
    memory: afterShown(state.memory, kind, now, kind === "trial" ? (moment ?? undefined) : undefined),
    finished: false,
  });
  keep();
}

/** The card's button: it has done its work (the plans open; shared/account.ts showPlans). */
export function accepted(): void {
  useTastes.setState({ showing: null });
}

/** "Not now", or the card's own cross: one press, remembered, and nothing more is said. */
export function declined(now: number = Date.now()): void {
  const s = useTastes.getState();
  if (!s.showing) return;
  useTastes.setState({ showing: null, memory: afterDeclined(s.memory, s.showing.kind, now), waiting: s.waiting.filter((k) => k !== s.showing!.kind) });
  keep();
}

/** The card left by itself, unanswered: it is not a "Not now", and it does not come back today. */
export function leftAlone(): void {
  useTastes.setState({ showing: null });
}

/** "Show it again" for the kept model: the overlay on the main screen puts it back up. */
const showers = new Set<(spec: ObjectScene) => void>();
export function onShowModel(fn: (spec: ObjectScene) => void): () => void {
  showers.add(fn);
  return () => showers.delete(fn);
}
export function canShowModel(): boolean {
  return showers.size > 0;
}
export function showModel(): void {
  const m = useTastes.getState().model;
  if (m) showers.forEach((fn) => fn(m.spec));
}

// Browser previews and tests: put a card up by hand (never in the installed app).
if (typeof window !== "undefined" && (!window.pyxiBridge || import.meta.env.DEV)) (window as unknown as { __tastes: unknown }).__tastes = { useTastes, pump, wait, keepModel };
