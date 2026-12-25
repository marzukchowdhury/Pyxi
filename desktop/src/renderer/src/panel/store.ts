import { create } from "zustand";
import { brainUrl } from "../shared/bridge";
import type { Agent, BrainEvent, BrainState, ConnectorStatus, Hello, Job, RecentItem, RoutineInfo, VoiceInfo, VoicePack, VoicePublic } from "../shared/protocol";
import { brain } from "../shared/socket";

export interface ChatLine {
  id: string;
  who: "user" | "agent" | "system" | "card";
  /** For "card": something Pyxi put up, to open again. */
  item?: RecentItem;
  agent?: string;
  text: string;
  ts: number;
}

interface Request {
  request_id: string;
  kind: "confirm" | "ask";
  agent: string;
  text: string;
  /** For a card: exactly what will happen, in full (shown in a scrolling box). */
  detail?: string;
}

interface PanelState {
  connected: boolean;
  hello: Hello | null;
  state: BrainState;
  chat: ChatLine[];
  agents: Agent[];
  jobs: Record<string, Job>;
  frames: Record<string, string>;
  jobLog: Record<string, string[]>;
  requests: Request[];
  spentToday: number;
  lastTurnCost: number;
  voice: VoicePublic | null;
  voiceCatalog: Record<string, VoiceInfo[]> | null;
  // failed: the cloud voice pressed could not speak; nothing is played in its place.
  voicePreview: { audio: string | null; text: string; at: number; failed?: boolean } | null;
  voicePack: VoicePack | null;
  voiceKey: { engine: string; ok: boolean; message: string } | null;
  /** The part of Settings to bring into view next ("Open Settings" on a card): files, accounts, budget. */
  settingsSection: string | null;
  /** An area to turn to next, asked for from inside another one (Settings' "Open Integrations"). */
  goTo: string | null;
  connectors: ConnectorStatus[] | null;
  connectorMessage: string | null;
  routines: RoutineInfo[] | null;
  /** Cards and files Pyxi gave lately, newest first. */
  recent: RecentItem[];
}

export const usePanel = create<PanelState>(() => ({
  connected: false,
  hello: null,
  state: "idle",
  chat: [],
  agents: [],
  jobs: {},
  frames: {},
  jobLog: {},
  requests: [],
  spentToday: 0,
  lastTurnCost: 0,
  voice: null,
  voiceCatalog: null,
  voicePreview: null,
  voicePack: null,
  voiceKey: null,
  settingsSection: null,
  goTo: null,
  connectors: null,
  connectorMessage: null,
  routines: null,
  recent: [],
}));

let seq = 0;
function push(line: Omit<ChatLine, "id" | "ts">): void {
  usePanel.setState((s) => {
    const last = s.chat[s.chat.length - 1];
    // Merge consecutive sentences from the same speaker into one bubble.
    if (last && line.who === "agent" && last.who === "agent" && last.agent === line.agent && Date.now() - last.ts < 8000) {
      return { chat: [...s.chat.slice(0, -1), { ...last, text: `${last.text} ${line.text}`, ts: Date.now() }] };
    }
    return { chat: [...s.chat.slice(-199), { ...line, id: `c${seq++}`, ts: Date.now() }] };
  });
}

/** The list as it is now: each new card or file also takes its place in the conversation. */
function recents(items: RecentItem[]): void {
  usePanel.setState((s) => {
    const now = new Map(items.map((i) => [i.id, i]));
    const chat = s.chat.map((l) => (l.item && now.has(l.item.id) ? { ...l, item: now.get(l.item.id) } : l));
    const there = new Set(chat.map((l) => l.item?.id));
    const added = [...items].reverse().filter((i) => !there.has(i.id)).map((i): ChatLine => ({ id: `r${i.id}`, who: "card", text: i.title, item: i, ts: i.at * 1000 }));
    return { recent: items, chat: [...chat, ...added].slice(-200) };
  });
}

brain.onStatus((up) => usePanel.setState({ connected: up }));
brain.on((e: BrainEvent) => {
  switch (e.type) {
    case "hello":
    case "settings":
      // "settings" carries only the brain's live state: merge it into the hello, or the version,
      // the beta card and the gallery would vanish the first time a setting changes.
      usePanel.setState({ hello: { ...(usePanel.getState().hello ?? {}), ...e } as Hello, state: e.state, agents: e.agents, spentToday: e.spent_today, voice: e.voice,
        jobs: { ...usePanel.getState().jobs, ...Object.fromEntries(e.jobs.map((j) => [j.id, j])) } });
      if (e.type === "hello" && e.recent) recents(e.recent);
      break;
    case "state":
      usePanel.setState({ state: e.state });
      break;
    case "user":
      push({ who: "user", text: e.text });
      break;
    case "say":
      if (e.text) push({ who: "agent", agent: e.agent, text: e.text });
      break;
    case "handoff":
      push({ who: "system", text: `${e.source} handed off to ${e.target}: ${e.task}` });
      break;
    case "error":
      push({ who: "system", text: e.message });
      break;
    case "agents":
      usePanel.setState({ agents: e.agents });
      break;
    case "job":
      usePanel.setState((s) => ({ jobs: { ...s.jobs, [e.job.id]: e.job } }));
      break;
    case "job_frame":
      usePanel.setState((s) => ({ frames: { ...s.frames, [e.job_id]: e.image } }));
      break;
    case "job_event":
      if (e.event === "status" || e.event === "action") {
        const text = e.event === "status" ? String(e.data.message) : `${e.data.ok ? "✓" : "✗"} ${e.data.tool}: ${String(e.data.message).slice(0, 120)}`;
        usePanel.setState((s) => ({ jobLog: { ...s.jobLog, [e.job_id]: [...(s.jobLog[e.job_id] ?? []).slice(-40), text] } }));
      }
      break;
    case "confirm":
      usePanel.setState((s) => ({ requests: [...s.requests, { request_id: e.request_id, kind: "confirm", agent: e.agent, text: e.action, detail: e.reason }] }));
      break;
    case "ask":
      if (e.fields) break; // a form's questions are answered on the card on screen, not in a prompt box
      usePanel.setState((s) => ({ requests: [...s.requests, { request_id: e.request_id, kind: "ask", agent: e.agent, text: e.question }] }));
      break;
    case "request_closed":
      usePanel.setState((s) => ({ requests: s.requests.filter((r) => r.request_id !== e.request_id) }));
      break;
    case "recent":
      recents(e.items);
      break;
    case "routines":
      usePanel.setState({ routines: e.routines });
      break;
    case "connectors":
      usePanel.setState((s) => ({ connectors: e.connectors, connectorMessage: e.message ?? s.connectorMessage }));
      break;
    case "voice_catalog":
      usePanel.setState({ voiceCatalog: e.catalog, voice: e.voice });
      break;
    case "voice_preview":
      usePanel.setState({ voicePreview: { audio: e.audio, text: e.text, at: Date.now(), failed: !!e.error && e.engine !== "kokoro" } });
      if (e.error) usePanel.setState((s) => ({ voice: s.voice ? { ...s.voice, error: e.error } : s.voice }));
      break;
    case "voice_pack":
      usePanel.setState({ voicePack: { state: e.state, percent: e.percent, message: e.message } });
      break;
    case "voice_key":
      usePanel.setState({ voiceKey: { engine: e.engine, ok: e.ok, message: e.message } });
      break;
    case "turn_done":
      usePanel.setState({ spentToday: e.spent_today, lastTurnCost: e.cost_usd });
      break;
  }
});

export function answer(request_id: string, value: unknown): void {
  brain.send({ type: "answer", request_id, value });
  usePanel.setState((s) => ({ requests: s.requests.filter((r) => r.request_id !== request_id) }));
}

export async function getJson<T>(path: string): Promise<T> {
  const res = await fetch(brainUrl(path));
  return (await res.json()) as T;
}
