import { RecentBar, RecentRow } from "./Recent";
import { useEffect, useRef, useState } from "react";
import { bridge, type DictationPrefs, keysOf } from "../shared/bridge";
import { trusted } from "../shared/trusted";
import { useAccount } from "../shared/account";
import { AccountCard } from "./Account";
import { Activity } from "./Activity";
import { Grants } from "./Grants";
import { BrowserConnect } from "./BrowserConnect";
import { Memories } from "./Memories";
import { PrivateApps } from "./PrivateApps";
import { Close, Compass, Cube, Feather, FileStack, Grid, Mark, Mic, Minus, Plus, Replay, Send, Spark, Thread } from "../shared/icons";
import { PICTURE_ALONE, useChatPicture } from "../shared/pictureInput";
import type { Agent, Job } from "../shared/protocol";
import { brain } from "../shared/socket";
import { answer, getJson, usePanel } from "./store";
import { Routines } from "./Connections";
import { Integrations } from "./Integrations";
import { useMoodChoice } from "../shared/mood";
import { MOOD_CHOICES, type MoodChoice } from "../shared/moodChoice";
import { FileAccess } from "./FileAccess";
import { Files } from "./Files";
import { KeptModel } from "./KeptModel";
import { PlanNote } from "./PlanNote";
import { PriceChecks } from "./PriceChecks";
import { VoiceStudio } from "./VoiceStudio";
import { offlineLabel } from "../shared/waking";

export type Tab = "chat" | "team" | "files" | "routines" | "palace" | "activity" | "gallery" | "voice" | "integrations" | "settings";
export const TABS: [Tab, string][] = [["chat", "Chat"], ["team", "Team"], ["files", "Files"], ["routines", "Routines"], ["palace", "Memory"], ["activity", "Activity"], ["gallery", "3D"], ["voice", "Voice"], ["integrations", "Integrations"], ["settings", "Settings"]];
export const isTab = (id: unknown): id is Tab => TABS.some(([t]) => t === id);

/** An area asked for from inside another one (Settings' "Open Integrations"): turn to it, once. */
export function useGoTo(go: (tab: Tab) => void): void {
  const goTo = usePanel((s) => s.goTo);
  useEffect(() => {
    if (!goTo) return;
    usePanel.setState({ goTo: null });
    if (isTab(goTo)) go(goTo);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [goTo]);
}
const STATE_LABEL: Record<string, string> = {
  idle: "Ready when you are", listening: "Listening…", transcribing: "Catching that…", looking: "Taking a look…",
  thinking: "Thinking…", speaking: "Talking",
};

export function Panel() {
  const [tab, setTab] = useState<Tab>("chat");
  const { connected, hello, state, spentToday, requests } = usePanel();
  const account = useAccount((s) => s.account) ?? hello?.account ?? null;
  // The server may not have answered yet when Pyxi said hello: the account's own news is newer.
  const signInOffered = !!account?.offered || (account != null && !account.invite_codes);
  useGoTo(setTab);
  return (
    <div className="panel">
      <header className="titlebar">
        <div className={`mark state-${state}`}><Mark size={22} /></div>
        <div className="who">
          <div className="name">Pyxi</div>
          <div className="status">{connected ? STATE_LABEL[state] ?? state : offlineLabel(import.meta.env.DEV)}</div>
        </div>
        <div className="spacer" />
        {hello && !account?.signed_in && (
          <div className="meter" title="Model spend today (all turns and agent jobs)">
            <span>${spentToday.toFixed(3)}</span>
            <i style={{ width: `${Math.min(100, (spentToday / hello.daily_budget) * 100)}%` }} />
          </div>
        )}
        <button className="win" onClick={() => bridge.togglePanel()} title="Hide (Ctrl+Alt+W)"><Minus /></button>
      </header>
      {hello?.demo && (
        <div className="demo-banner">
          {hello.beta?.can_join
            ? signInOffered
              ? account?.left
                ? <>You're signed out, so Pyxi can only give practice answers. Sign in from <b>Settings</b> to carry on.</>
                : <>Pyxi can only give practice answers until you sign in. Start your 7-day trial from <b>Settings</b>.</>
              : <>Demo mode: Pyxi is using a scripted brain. Have an invite code? Type it in <b>Settings</b>.</>
            : <>Demo mode: no API key found, so Pyxi uses a scripted brain. Add OPENROUTER_API_KEY (or ANTHROPIC_API_KEY) to <code>.env</code>, or run <code>pyxi serve --local</code>.</>}
        </div>
      )}
      {requests.map((r) => (
        <div key={r.request_id} className="approval">
          <b>{r.agent}</b> {r.kind === "confirm" ? "wants to" : "asks"}: {r.text}
          {r.detail && <p className="approval-detail">{r.detail}</p>}
          <div>
            <button className="primary" onClick={trusted(() => answer(r.request_id, r.kind === "confirm" ? true : prompt(r.text) ?? ""))}>{r.kind === "confirm" ? "Allow" : "Answer"}</button>
            <button onClick={trusted(() => answer(r.request_id, r.kind === "confirm" ? false : null))}>{r.kind === "confirm" ? "Don't" : "Skip"}</button>
          </div>
        </div>
      ))}
      <nav className="tabs">
        {TABS.map(([id, label]) => (
          <button key={id} className={tab === id ? "on" : ""} onClick={() => setTab(id)}>{label}</button>
        ))}
      </nav>
      <main className="body">
        {tab === "chat" && <Chat />}
        {tab === "team" && <Team />}
        {tab === "files" && <Files />}
        {tab === "routines" && <Routines />}
        {tab === "palace" && <Palace />}
        {tab === "activity" && <Activity />}
        {tab === "gallery" && <Gallery />}
        {tab === "voice" && <VoiceStudio />}
        {tab === "integrations" && <Integrations />}
        {tab === "settings" && <Settings />}
      </main>
    </div>
  );
}

// ---------------------------------------------------------------------------- chat
const SUGGESTIONS = ["How does HTTPS work?", "What am I looking at?", "Remind me to stretch in 20 minutes", "Tidy my Downloads folder", "What can you do?"];

/** The talk gesture: hold Ctrl + Alt when the keyboard hook is running, else the shortcut. */
function useTalkKeys(): { verb: string; keys: string[] } {
  const [talk, setTalk] = useState({ verb: "Hold", keys: ["Ctrl", "Alt"] });
  useEffect(() => {
    void bridge.hotkeys().then((h) => setTalk(h.hold ? { verb: "Hold", keys: keysOf(h.hold) } : { verb: "Press", keys: keysOf(h.talk) }));
  }, []);
  return talk;
}

export function Chat() {
  const { chat, agents, state, recent } = usePanel();
  const talk = useTalkKeys();
  const [text, setText] = useState("");
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => {
    end.current?.scrollIntoView({ behavior: "smooth" });
  }, [chat.length]);
  const color = (name?: string) => agents.find((a) => a.name === name)?.color ?? "#a78bfa";
  const chatPicture = useChatPicture(); // a picture pasted or dropped into the chat box
  const send = (t: string) => {
    if (!t.trim() && !chatPicture.picture) return;
    // A picture in the box goes with the words; with no words it is a picture to model.
    if (chatPicture.picture) brain.send({ type: "text", text: t.trim() || PICTURE_ALONE, picture: { data: chatPicture.picture.data } });
    else brain.send({ type: "text", text: t.trim() });
    chatPicture.clear();
    setText("");
  };
  return (
    <div className="chat">
      <div className="lines">
        {!chat.length && (
          <div className="hello">
            <div className="big-mark"><Mark size={46} /></div>
            <h2>Hi, I'm Pyxi.</h2>
            <p>
              {talk.keys.length ? <>{talk.verb} {talk.keys.map((k, i) => <span key={k}>{i > 0 && "+"}<kbd>{k}</kbd></span>)} and ask</> : "Click the mic below and ask"} about anything on your screen, or type below. I'll point, draw, explain in 3D, or send a teammate to do it.
            </p>
            <div className="chips">{SUGGESTIONS.map((s) => <button key={s} onClick={() => send(s)}>{s}</button>)}</div>
          </div>
        )}
        {chat.map((l) => l.item ? <RecentRow key={l.id} item={l.item} /> : (
          <div key={l.id} className={`line ${l.who}`}>
            {l.who === "agent" && <span className="avatar" style={{ ["--c" as string]: color(l.agent) }} />}
            <div className="text">
              {l.who === "agent" && l.agent !== "Pyxi" && <div className="from" style={{ color: color(l.agent) }}>{l.agent}</div>}
              {l.text}
            </div>
          </div>
        ))}
        {(state === "thinking" || state === "looking") && <div className="line agent pending"><span className="avatar" /><div className="text shimmer-text">{state === "looking" ? "Looking at your screen" : "Thinking"}</div></div>}
        <div ref={end} />
      </div>
      <RecentBar items={recent} />
      {(chatPicture.picture || chatPicture.problem) && (
        <div className="chat-picture">
          {chatPicture.picture && <img src={chatPicture.picture.data} alt="" draggable={false} />}
          <span>{chatPicture.picture ? "Picture added. Say what to do with it, or press Enter for a 3D model." : chatPicture.problem}</span>
          <button type="button" aria-label="Remove the picture" title="Remove the picture" onClick={chatPicture.clear}><Close /></button>
        </div>
      )}
      <form className={`composer ${chatPicture.over ? "dropping" : ""}`} onSubmit={(e) => { e.preventDefault(); send(text); }} {...chatPicture.handlers}>
        <button type="button" className={`mic ${state === "listening" ? "live" : ""}`} onClick={() => bridge.ptt()} title={`Talk (${talk.keys.join("+") || "click"})`}><Mic /></button>
        <input value={text} onChange={(e) => setText(e.target.value)} placeholder={chatPicture.picture ? "What should I do with it?" : "Ask Pyxi anything, or paste a picture"} />
        <button type="submit" className="send" disabled={!text.trim() && !chatPicture.picture} aria-label="Send"><Send /></button>
      </form>
    </div>
  );
}

// ---------------------------------------------------------------------------- team
export function Team() {
  const { agents, jobs, frames, jobLog } = usePanel();
  const [creating, setCreating] = useState(false);
  const list = Object.values(jobs).sort((a, b) => b.created_at - a.created_at);
  const doing = (id: string) => list.find((j) => j.agent_id === id && j.status === "running");
  const lead = agents.find((a) => a.role === "companion");
  const crew = agents.filter((a) => a !== lead);
  const busy = list.filter((j) => j.status === "running").length;
  return (
    <div className="team">
      {lead && <LeadCard agent={lead} crew={crew.length} busy={busy} />}
      <div className="section-head">
        <h3>Teammates <span className="count">{crew.length}</span></h3>
        <button onClick={() => setCreating(!creating)}>{creating ? "Cancel" : <><Plus width={14} height={14} /> New teammate</>}</button>
      </div>
      {creating && <NewAgent onDone={() => setCreating(false)} />}
      <div className="agents">{crew.map((a) => <AgentCard key={a.id} agent={a} job={doing(a.id)} />)}</div>
      <div className="section-head"><h3>Jobs {list.length > 0 && <span className="count">{list.length}</span>}</h3></div>
      {!list.length && <JobsEmpty />}
      {list.map((j) => <JobCard key={j.id} job={j} frame={frames[j.id]} log={jobLog[j.id] ?? []} />)}
    </div>
  );
}

const ROLE: Record<string, { label: string; Icon: (p: React.SVGProps<SVGSVGElement>) => React.JSX.Element }> = {
  browser: { label: "Researcher", Icon: Compass },
  writer: { label: "Writer", Icon: Feather },
  explainer: { label: "3D explainer", Icon: Cube },
  files: { label: "Files", Icon: FileStack },
  documents: { label: "Documents", Icon: Grid },
};

/** Pyxi itself: the one you talk to, who hands work to everyone below. */
function LeadCard({ agent, crew, busy }: { agent: Agent; crew: number; busy: number }) {
  return (
    <div className="lead" style={{ "--c": agent.color } as React.CSSProperties}>
      <div className="lead-mark"><Mark size={40} /></div>
      <div className="agent-info">
        <div className="agent-name">{agent.name} <span className="role-pill">Lead</span></div>
        <div className="agent-persona">{agent.persona}</div>
        <div className="lead-status">
          <i className={busy ? "on" : ""} />
          {busy ? `Coordinating ${busy} job${busy > 1 ? "s" : ""}` : `Ready, with ${crew} teammate${crew === 1 ? "" : "s"} on call`}
        </div>
      </div>
    </div>
  );
}

function AgentCard({ agent, job }: { agent: Agent; job?: Job }) {
  const role = ROLE[agent.role] ?? { label: agent.role, Icon: Spark };
  return (
    <div className={`agent ${job ? "busy" : ""}`} style={{ "--c": agent.color } as React.CSSProperties}>
      <div className="agent-avatar"><role.Icon width={18} height={18} /></div>
      <div className="agent-info">
        <div className="agent-top">
          <span className="agent-name">{agent.name}</span>
          <span className="role-pill">{role.label}</span>
          <span className={`agent-status ${job ? "on" : ""}`}><i />{job ? "Working" : "Free"}</span>
        </div>
        {job ? <div className="agent-job">{job.task}</div> : <div className="agent-persona">{agent.persona}</div>}
        <div className="skills">{agent.skills.map((s) => <span key={s}>{s}</span>)}</div>
      </div>
      {!agent.builtin && (
        <button className="x" title={`Remove ${agent.name}`} onClick={() => brain.send({ type: "agent_delete", id: agent.id })}><Close width={14} height={14} /></button>
      )}
    </div>
  );
}

const JOB_IDEAS = [
  "Scout, compare the pricing pages of Linear and Notion, then Quill, write me a two-line summary",
  "Sketch, show me how a heat pump works in 3D",
  "Quill, draft a friendly follow-up email after a job interview",
];

function JobsEmpty() {
  return (
    <div className="jobs-empty">
      <p>Hand off work and keep going with yours. Teammates run in the background and report back here.</p>
      <div className="ideas">
        {JOB_IDEAS.map((t) => (
          <button key={t} onClick={() => brain.send({ type: "text", text: t })}><Send width={13} height={13} />{t}</button>
        ))}
      </div>
    </div>
  );
}

function NewAgent({ onDone }: { onDone: () => void }) {
  const [name, setName] = useState("");
  const [role, setRole] = useState("browser");
  const [persona, setPersona] = useState("");
  const [voice, setVoice] = useState("af_bella");
  return (
    <form className="new-agent" onSubmit={(e) => { e.preventDefault(); brain.send({ type: "agent_create", name, role, persona, voice }); onDone(); }}>
      <input required value={name} onChange={(e) => setName(e.target.value)} placeholder="Name, e.g. Pixel" />
      <select value={role} onChange={(e) => setRole(e.target.value)}>
        <option value="browser">Browser agent</option><option value="writer">Writer</option><option value="explainer">3D explainer</option><option value="files">Files (convert)</option><option value="documents">Documents (edit)</option>
      </select>
      <textarea required value={persona} onChange={(e) => setPersona(e.target.value)} placeholder="Personality and focus, e.g. 'A patient shopping scout who always checks three stores.'" />
      <select value={voice} onChange={(e) => setVoice(e.target.value)}>
        {["af_bella", "af_heart", "af_nicole", "am_adam", "am_puck", "am_michael", "bf_emma", "bm_george"].map((v) => <option key={v}>{v}</option>)}
      </select>
      <button className="primary" type="submit">Create</button>
    </form>
  );
}

function JobCard({ job, frame, log }: { job: Job; frame?: string; log: string[] }) {
  const [message, setMessage] = useState("");
  const running = job.status === "running";
  const live = running || job.status === "queued";
  const draft = (job.data as { draft?: string } | null)?.draft;
  return (
    <div className={`job ${job.status}`}>
      <div className="job-head">
        <b>{job.agent_name}</b><span className={`badge ${job.status}`}>{job.status}</span>
        <span className="muted">{job.steps ? `${job.steps} steps · ` : ""}${job.cost_usd.toFixed(3)}</span>
      </div>
      <div className="job-task">{job.task}</div>
      {frame && running && <img className="frame" src={`data:image/jpeg;base64,${frame}`} alt="live view" />}
      {running && log.length > 0 && <div className="job-log">{log.slice(-4).map((l, i) => <div key={i}>{l}</div>)}</div>}
      {job.summary && !running && <div className="job-summary">{draft ? <pre>{draft}</pre> : job.summary}</div>}
      <div className="job-actions">
        {live && <button onClick={() => brain.send({ type: "job_control", job_id: job.id, action: "stop" })}>Stop</button>}
        {running && job.role === "browser" && (
          /* Only a browser job reads anything new while it works: elsewhere these did nothing. */
          <>
            <button onClick={() => brain.send({ type: "job_control", job_id: job.id, action: "pause" })}>Pause</button>
            <button onClick={() => brain.send({ type: "job_control", job_id: job.id, action: "resume" })}>Resume</button>
            <form onSubmit={(e) => { e.preventDefault(); brain.send({ type: "job_control", job_id: job.id, action: "message", text: message }); setMessage(""); }}>
              <input value={message} onChange={(e) => setMessage(e.target.value)} placeholder={`Tell ${job.agent_name}…`} />
            </form>
          </>
        )}
        {job.role === "browser" && job.run_id && !running && (
          <button className="primary" onClick={() => brain.send({ type: "walkthrough", job_id: job.id })}><Replay width={15} height={15} /> Ghost walkthrough</button>
        )}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------- memory palace
interface Moment { id: number; ts: number; app: string; title: string; element_count: number }
interface Activity { id: number; ts: number; kind: string; app: string; headline: string }

export function Palace() {
  const { hello } = usePanel();
  const [moments, setMoments] = useState<Moment[]>([]);
  const [activity, setActivity] = useState<Activity[]>([]);
  const [query, setQuery] = useState("");
  const [when, setWhen] = useState("");
  const refresh = () => {
    void getJson<Moment[]>("/api/timeline?limit=40").then(setMoments);
    void getJson<Activity[]>("/api/activity?minutes=240").then((a) => setActivity(a.slice(-60).reverse()));
  };
  useEffect(() => {
    refresh();
    const t = setInterval(refresh, 5000);
    return () => clearInterval(t);
  }, []);
  const set = (key: string, value: unknown) => brain.send({ type: "set", key, value });
  return (
    <div className="palace">
      <div className="palace-hero">
        <h3>Memory Palace {hello && <span className={`palace-state ${hello.ambient_memory ? "on" : ""}`}>{hello.ambient_memory ? "On" : "Off"}</span>}</h3>
        {hello && !hello.ambient_memory ? (
          <>
            <p>Right now Pyxi only remembers the screens you ask it about. Turn this on and it also keeps a quiet history of what was where and what you did (window titles, focus and UI layout; no keystrokes, no pixels unless you allow them), so you can travel back or ask how you got somewhere. Private apps are never recorded, and it all stays on this computer.</p>
            <button className="primary optin" onClick={() => set("ambient_memory", true)}>Turn on the Memory Palace</button>
          </>
        ) : (
          <p>Pyxi keeps a quiet history of your screen (what was where, and what you did), so you can travel back in time or ask how you got here. It all stays on this computer.</p>
        )}
        <form className="travel" onSubmit={(e) => { e.preventDefault(); brain.send({ type: "time_travel", query, when }); }}>
          <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="What were you looking at? e.g. pricing page" />
          <input value={when} onChange={(e) => setWhen(e.target.value)} placeholder="When? e.g. 20 minutes ago" />
          <button className="primary" type="submit">Travel back</button>
        </form>
        <button className="causal" onClick={() => brain.send({ type: "text", text: "How did I get here?" })}><Thread width={16} height={16} /> How did I get here?</button>
      </div>
      <div className="cols">
        <div>
          <h4>Moments</h4>
          {!moments.length && <p className="muted">Nothing yet. Use your computer for a bit and Pyxi will build it up.</p>}
          {moments.map((m) => (
            <button key={m.id} className="moment-row" onClick={() => brain.send({ type: "palace_seek", snapshot_id: m.id })}>
              <span className="t">{new Date(m.ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</span>
              <span className="a">{m.app}</span>
              <span className="w">{m.title}</span>
            </button>
          ))}
        </div>
        <div>
          <h4>Activity</h4>
          {activity.map((a) => (
            <div key={a.id} className={`act ${a.kind}`}><span className="t">{new Date(a.ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })}</span> {a.headline}</div>
          ))}
        </div>
      </div>
      {hello && (
        <div className="privacy-box">
          <label><input type="checkbox" checked={hello.ambient_memory} onChange={(e) => set("ambient_memory", e.target.checked)} /> Build my Memory Palace (window, focus and UI metadata)</label>
          <label><input type="checkbox" checked={hello.keep_screenshots} onChange={(e) => set("keep_screenshots", e.target.checked)} /> Also keep small screenshots, so time travel shows real pixels</label>
          <button className="danger" onClick={() => confirm("Forget everything Pyxi remembers about your screen?") && set("forget_screen", true)}>Forget everything</button>
        </div>
      )}
      <Memories />
    </div>
  );
}

// ---------------------------------------------------------------------------- booking details
const DETAILS: [string, string, string][] = [
  ["first_name", "First name", "given-name"],
  ["last_name", "Last name", "family-name"],
  ["email", "Email", "email"],
  ["phone", "Phone", "tel"],
  ["date_of_birth", "Date of birth (YYYY-MM-DD)", "bday"],
  ["city", "City", "address-level2"],
  // Also tells the chat model where "near me" is (pyxi/onboarding.py, basics): docs/PRIVACY.md.
  ["postal_code", "Postal code (so answers fit where you are)", "postal-code"],
  ["preferences", "Preferences (mornings, aisle seats, Dr. Lee)", "off"],
];

/** The first-run tour: play it again, or delete what it was told (pyxi/onboarding.py). */
function TourSettings() {
  return (
    <div className="tour-settings">
      <p className="muted">The firefly's tour of Pyxi takes about two minutes. What you told it stays on this PC: your name, email, date of birth and postal code are in Booking details below, and what you like is in the Memory tab.</p>
      <div className="booking-row">
        <button className="primary" onClick={() => brain.send({ type: "onboarding", action: "replay" })}>Replay the tour</button>
        <button className="ghost" onClick={() => brain.send({ type: "onboarding", action: "forget" })}>Delete what I told the tour</button>
      </div>
    </div>
  );
}

/** What Scout may fill in when it books something for you. Kept only on this PC. */
function BookingDetails() {
  const [profile, setProfile] = useState<Record<string, string>>({});
  const [saved, setSaved] = useState(false);
  useEffect(() => {
    const off = brain.on((e) => {
      if (e.type === "profile") {
        setProfile(e.profile);
        if (e.saved) setSaved(true);
      }
    });
    brain.send({ type: "profile_get" });
    return off;
  }, []);
  return (
    <form className="booking-details" onSubmit={(e) => { e.preventDefault(); setSaved(false); brain.send({ type: "profile_save", profile }); }}>
      <p className="muted">When you ask Pyxi to book an appointment, tickets or a table, Scout fills these in. They stay on this PC, and you approve each booking. Health card and other ID numbers are never saved: if a form needs one, Pyxi asks you to type it.</p>
      <div className="booking-grid">
        {DETAILS.map(([key, label, auto]) => (
          <label key={key} className={key === "preferences" ? "wide" : ""}>
            <span>{label}</span>
            <input value={profile[key] ?? ""} autoComplete={auto} onChange={(e) => { setSaved(false); setProfile({ ...profile, [key]: e.target.value }); }} />
          </label>
        ))}
      </div>
      <div className="booking-row">
        <button className="primary" type="submit">Save</button>
        {saved && <span className="beta-ok">Saved on this PC.</span>}
      </div>
    </form>
  );
}

// ---------------------------------------------------------------------------- the beta
/** Join with an invite code (no API key needed), or see what's left of today's allowance.
 *  Shown to everyone who hasn't joined, including people with a key of their own on this PC. */
function BetaCard() {
  const { hello } = usePanel();
  const [code, setCode] = useState("");
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const [left, setLeft] = useState<number | null>(null);
  const joined = !!hello?.beta?.joined;
  const ownKey = !!hello?.beta?.own_key;
  const account = useAccount((s) => s.account);
  useEffect(() => brain.on((e) => {
    if (e.type === "beta") setMessage({ ok: e.ok, text: e.message });
  }), []);
  useEffect(() => {
    if (!joined) return;
    void getJson<{ allowance: { left_today_usd: number } | null }>("/api/beta")
      .then((b) => setLeft(b.allowance ? b.allowance.left_today_usd : null))
      .catch(() => setLeft(null));
  }, [joined]);
  if (!hello?.beta || (!joined && !hello.beta.can_join)) return null;
  // Signed in to a Pyxi account: the Account card above says it all (panel/Account.tsx).
  if (account?.signed_in || account?.gate === "signed_out" || account?.left) return null;
  // The server has stopped taking invite codes: nothing to type one into.
  if (!joined && account?.offered && !account.invite_codes) return null;
  // The developer version (Pyxi Dev, run from the code) uses the developer's own key: no invite.
  if (import.meta.env.DEV && !joined) return null;
  if (joined)
    return (
      <div className="beta-card joined">
        <b>Invite code</b>
        <p>{left === null ? "You're in with an invite code." : `You're in with an invite code. $${left.toFixed(2)} of today's allowance left; it resets at midnight UTC.`}</p>
        {ownKey && (
          <div className="beta-row">
            <button type="button" onClick={() => { setMessage(null); brain.send({ type: "beta_leave" }); }}>Use my own key instead</button>
          </div>
        )}
        {message && <p className={message.ok ? "beta-ok" : "beta-error"}>{message.text}</p>}
      </div>
    );
  return (
    <form className="beta-card" onSubmit={(e) => { e.preventDefault(); setMessage(null); brain.send({ type: "beta_join", code }); }}>
      <b>Have an invite code?</b>
      <p>{ownKey
        ? "Pyxi is using an AI key already on this PC, so that key pays. Type your invite code to use Pyxi's own instead; you can switch back here any time."
        : "Type the invite code you were given. No API key or payment needed."}</p>
      <div className="beta-row">
        <input value={code} onChange={(e) => setCode(e.target.value)} placeholder="Invite code" autoComplete="off" spellCheck={false} />
        <button className="primary" type="submit" disabled={!code.trim()}>Join</button>
      </div>
      {message && <p className={message.ok ? "beta-ok" : "beta-error"}>{message.text}</p>}
    </form>
  );
}

// ---------------------------------------------------------------------------- gallery
const BLURBS: Record<string, string> = {
  https: "The same password, sent twice: once in the open, once locked.",
  pyxi: "What happens between your question and the answer.",
  neural_net: "Layers of neurons, a forward pass, and learning from mistakes.",
  git: "Branches as lanes in time, merging back into main.",
};

export function Gallery() {
  const { hello } = usePanel();
  return (
    <div className="gallery">
      <PlanNote feature="models_3d">The ready-made scenes below are in every plan. This is for a model I build for you.</PlanNote>
      <KeptModel />
      <p className="muted">Ready-made scenes that show off the 3D layer. Click one and it floats over your screen with narration. Orbit with the mouse, step with the arrows.</p>
      {Object.entries(hello?.gallery ?? {}).map(([name, title]) => (
        <button key={name} className={`scene-card s-${name}`} onClick={() => brain.send({ type: "show_scene", name })}>
          <div className="scene-art"><Cube /></div>
          <div><b>{title}</b><span>{BLURBS[name]}</span></div>
        </button>
      ))}
      <button className="scene-card s-explode" onClick={() => brain.send({ type: "text", text: "Explode this panel" })}>
        <div className="scene-art"><Cube /></div>
        <div><b>Explode what's on my screen</b><span>Peel the window you're using apart into a 3D hierarchy, built from the real UI.</span></div>
      </button>
    </div>
  );
}

// ---------------------------------------------------------------------------- settings
/** Discord, OBS and Meet can show Pyxi (default), or never see it (privacy). */
function ShareToggle() {
  const [on, setOn] = useState(true);
  useEffect(() => {
    void bridge.shareVisible().then(setOn);
    return bridge.onShareVisible(setOn);
  }, []);
  return (
    <label>
      <input type="checkbox" checked={on} onChange={(e) => { setOn(e.target.checked); bridge.setShareVisible(e.target.checked); }} /> Show Pyxi in screen shares (Discord, OBS, Meet). Turn off to keep its drawings out of every capture.
    </label>
  );
}

/** Updates also take builds that are still being tested, or only public releases (the usual). */
function EarlyBuildsToggle() {
  const [on, setOn] = useState(false);
  useEffect(() => {
    void bridge.earlyBuilds().then(setOn);
    return bridge.onEarlyBuilds(setOn);
  }, []);
  return (
    <>
      <label>
        <input type="checkbox" checked={on} onChange={(e) => { setOn(e.target.checked); bridge.setEarlyBuilds(e.target.checked); }} /> Get early builds
      </label>
      <p className="muted">Early builds are still being tested and may have faults. Turn this off to go back to the public version at its next release.</p>
    </>
  );
}

/** The opened panel's mood: light, lights off, or whatever Windows is set to. Kept by the app
 * with its other interface settings. */
function MoodSetting() {
  const [choice, setChoice] = useMoodChoice();
  return (
    <>
      <label className="select-row">
        <span>Pyxi's panel</span>
        <select value={choice} onChange={(e) => setChoice(e.target.value as MoodChoice)}>
          {MOOD_CHOICES.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
        </select>
      </label>
      <p className="muted">
        {choice === "system"
          ? "Light when Windows is light, lights off when Windows is dark."
          : choice === "light" ? "Always light, whatever Windows is set to." : "Always lights off, whatever Windows is set to."}
      </p>
    </>
  );
}

const DICTATION_KEYS: { id: DictationPrefs["keys"]; name: string }[] = [
  { id: "ctrl+win", name: "Ctrl + Windows" },
  { id: "alt+win", name: "Alt + Windows" },
  { id: "shift+win", name: "Shift + Windows" },
];

/** Dictation: on or off, which keys, hold or press, and whether a model may tidy long ones. */
function DictationSettings({ available }: { available: boolean }) {
  const [prefs, setPrefs] = useState<DictationPrefs | null>(null);
  useEffect(() => {
    void bridge.dictationPrefs().then(setPrefs);
    return bridge.onDictationPrefs(setPrefs);
  }, []);
  if (!prefs) return null;
  const change = (part: Partial<DictationPrefs>) => {
    setPrefs({ ...prefs, ...part });
    bridge.setDictationPrefs(part);
  };
  const keys = DICTATION_KEYS.find((k) => k.id === prefs.keys)?.name ?? "the keys";
  return (
    <>
      <label className="toggle-row">
        <span>Dictate into any app</span>
        <input type="checkbox" className="switch" checked={prefs.enabled} onChange={(e) => change({ enabled: e.target.checked })} />
      </label>
      <p className="muted">
        {!available
          ? "The keyboard hook could not start on this PC, so the dictation keys are not available."
          : prefs.enabled
            ? `${prefs.mode === "hold" ? `Hold ${keys}, speak, and let go` : `Press ${keys} for a moment, speak, and press it again`}: your words are typed where your cursor is, in any app. Pyxi does not answer. Esc cancels. Say "new line", "new paragraph", "comma", "full stop" or "question mark" for those. A password box is never typed into, and with no text box in front the words are copied instead.`
            : "Off: the keys do nothing and the microphone is never opened for dictation."}
      </p>
      {prefs.enabled && (
        <>
          <label className="select-row">
            <span>Keys</span>
            <select value={prefs.keys} onChange={(e) => change({ keys: e.target.value as DictationPrefs["keys"] })}>
              {DICTATION_KEYS.map((k) => <option key={k.id} value={k.id}>{k.name}</option>)}
            </select>
          </label>
          <label className="select-row">
            <span>How</span>
            <select value={prefs.mode} onChange={(e) => change({ mode: e.target.value as DictationPrefs["mode"] })}>
              <option value="hold">Hold while I speak</option>
              <option value="toggle">Press to start, press again to stop</option>
            </select>
          </label>
          <label className="toggle-row">
            <span>Tidy long dictations with a quick model</span>
            <input type="checkbox" className="switch" checked={prefs.polish} onChange={(e) => change({ polish: e.target.checked })} />
          </label>
          <p className="muted">
            {prefs.polish
              ? "Dictations of 30 words or more get one quick pass by a model for punctuation and filler words. It may not add or change words: if it does, its version is thrown away. The words (not your voice) are sent for that. Shorter ones are tidied on this PC and typed at once."
              : "Every dictation is tidied by rules on this PC only, and typed at once."}
          </p>
          <label className="toggle-row">
            <span>Write dictation down with the cloud listener</span>
            <input type="checkbox" className="switch" checked={prefs.cloud} onChange={(e) => change({ cloud: e.target.checked })} />
          </label>
          <p className="muted">
            {prefs.cloud
              ? "Dictation is heard the way your questions are (see Voice, Listening): better with names and accents, about two seconds slower, and your voice is sent to be written down."
              : "Dictation is written down on this PC: the quickest, free, and your voice stays here. Names and unusual words are misheard more often. Bengali and Automatic are heard the way your questions are."}
          </p>
        </>
      )}
    </>
  );
}

export function Settings() {
  const { hello } = usePanel();
  const signedIn = !!useAccount((s) => s.account)?.signed_in;
  const [keys, setKeys] = useState<Record<string, string | null>>({});
  useEffect(() => {
    void bridge.hotkeys().then(setKeys);
    return bridge.onDictationPrefs(() => void bridge.hotkeys().then(setKeys)); // the dictation keys changed
  }, []);
  const k = (name: string) => keysOf(keys[name]).join("+") || "unavailable";
  // "Open Settings" on a card names a part (Your files, Connected accounts, the budget): bring it into view.
  const section = usePanel((s) => s.settingsSection);
  const ready = !!hello;
  useEffect(() => {
    if (!section || !ready) return;
    // A moment later: the parts above it (the account, the tour) are still taking their size.
    const t = window.setTimeout(() => {
      document.getElementById(`settings-${section}`)?.scrollIntoView({ block: "start" });
      usePanel.setState({ settingsSection: null });
    }, 120);
    return () => window.clearTimeout(t);
  }, [section, ready]);
  if (!hello) return <p className="muted">Pyxi is waking up…</p>;
  const set = (key: string, value: unknown) => brain.send({ type: "set", key, value });
  return (
    <div className="settings">
      <AccountCard />
      <BetaCard />
      {/* Model names and dollars are for people on their own key. With a Pyxi account the card
          above says it in shares of the plan; the day's limit shows only when it is near. */}
      {!signedIn && <div className="kv"><span>Brain</span><b>{hello.model}{hello.local_mode ? " (local)" : ""}{hello.demo ? " · demo" : ""}</b></div>}
      {!signedIn && <div className="kv"><span>Voice</span><b>{hello.tts}</b></div>}
      <div className="kv" id="settings-budget" hidden={signedIn && hello.spent_today < hello.daily_budget * 0.8}><span>Spent today</span><b>${hello.spent_today.toFixed(3)} of ${hello.daily_budget.toFixed(2)}</b></div>
      <label><input type="checkbox" checked={hello.privacy_paused} onChange={(e) => set("privacy_paused", e.target.checked)} /> Pause screen sharing (Ctrl+Alt+P)</label>
      <label><input type="checkbox" defaultChecked onChange={(e) => set("jobs_headed", e.target.checked)} /> Show teammates' browser windows</label>
      <ShareToggle />
      <h4>Look</h4>
      <MoodSetting />
      <h4>The tour</h4>
      <TourSettings />
      <h4>Booking details</h4>
      <BookingDetails />
      <h4 id="settings-files">Your files</h4>
      <FileAccess />
      <h4>Private apps</h4>
      <PrivateApps />
      <h4>Always allowed</h4>
      <Grants />
      <h4>Connect your browser</h4>
      <BrowserConnect />
      <h4>Shopping</h4>
      <PriceChecks />
      <h4 id="settings-accounts">Connected accounts</h4>
      {/* They moved to their own area. The brain's own words still send people here
          ("Settings, under Connected accounts"), so this says where they went. */}
      <div className="moved">
        <p className="muted">Google and your other accounts are in Integrations now: connect, disconnect, and what each one can read and do.</p>
        <button type="button" className="primary" onClick={() => usePanel.setState({ goTo: "integrations" })}>Open Integrations</button>
      </div>
      <h4>Hotkeys</h4>
      {keys.hold && <div className="kv"><span>Talk (hold, release to send)</span><kbd>{k("hold")}</kbd></div>}
      {keys.dictate && <div className="kv"><span>Dictate (types where your cursor is)</span><kbd>{k("dictate")}</kbd></div>}
      <div className="kv"><span>Type to Pyxi</span><kbd>Ctrl, Ctrl</kbd></div>
      <div className="kv"><span>Talk (press to start or stop)</span><kbd>{k("talk")}</kbd></div>
      <div className="kv"><span>Show or hide this panel</span><kbd>{k("panel")}</kbd></div>
      <div className="kv"><span>Dismiss drawings and scenes</span><kbd>{k("dismiss")}</kbd></div>
      <div className="kv"><span>Pause screen sharing</span><kbd>{k("privacy")}</kbd></div>
      <div className="kv"><span>Stop everything (every teammate, the mouse, Scout's browser, anything waiting)</span><kbd>{k("stop")}</kbd></div>
      <button className="danger" onClick={() => brain.send({ type: "stop_everything" })}>Stop everything now</button>
      <h4>Dictation</h4>
      <DictationSettings available={!!keys.hold} />
      <h4>Privacy</h4>
      <p className="muted">Pyxi only looks at your screen when you talk to it, plus lightweight UI metadata for the Memory Palace. Password managers, banking and password fields are never captured. Everything is stored locally in <code>.pyxi/</code>. Pyxi v{hello.version}.</p>
      <h4>Updates</h4>
      <EarlyBuildsToggle />
      <h4>Help</h4>
      <p className="muted">Stuck, want a refund, or want your account deleted? Email <b className="selectable">support@heypyxi.com</b> from the address you signed in with.</p>
      <div className="beta-row">
        <button type="button" className="ghost" onClick={() => bridge.openExternal("https://www.heypyxi.com/faq")}>Questions and answers</button>
        <button type="button" className="ghost" onClick={() => bridge.openExternal("https://www.heypyxi.com/terms")}>Terms</button>
        <button type="button" className="ghost" onClick={() => bridge.openExternal("https://www.heypyxi.com/privacy")}>Privacy policy</button>
      </div>
    </div>
  );
}
