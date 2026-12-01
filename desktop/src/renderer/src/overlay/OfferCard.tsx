/**
 * The offer: the one card Pyxi shows when a taste has run out, or on day 5 and the last day of
 * the trial. Each sells with what the person just did, never with pressure:
 *
 *   Google's voices   the sentence Pyxi just said, to play in the Google voice and in the
 *                     voice on this PC
 *   3D models         the model they built, theirs to keep, and outlines of what could be next
 *   Routines          a receipt: the routine, its three runs, when it would have run next
 *   Integrations      the lamp, out after its 48 hours, and what Pyxi did with the connection
 *   The trial         their week in real numbers, then what stops when it ends
 *
 * One button opens the plans; "Not now" (or the cross) sends the card away with one press and
 * is remembered. When a card may come up at all is decided by shared/offers.ts, fed from here:
 * this component is the clock that says how long Pyxi has had nothing under way. It is only
 * ever drawn on the main screen, for an account on the trial or Starter.
 */
import { useEffect, useRef, useState } from "react";
import { friendlyDate, showPlans, useAccount } from "../shared/account";
import { brainUrl, openNotch, toggleNotch } from "../shared/bridge";
import { FEATURE_NAME, lamps } from "../shared/features";
import { Close, Cube, Play, Stop } from "../shared/icons";
import { OFFER_WORDS, PRICE_LINE, quiet, trialEndLine, TRIAL_PRICE_LINE, type WeekRow, weekRows } from "../shared/offers";
import type { AuditEntry } from "../shared/protocol";
import { brain } from "../shared/socket";
import { accepted, askLocalClip, declined, leftAlone, onShowModel, pump, showModel, useTastes } from "../shared/tastes";
import { usePanel } from "../panel/store";
import { CardTab, VoiceBars } from "./cardKit";
import { SIDE_WIDTHS, type SideCard, sideSpot, TOP_STRIP } from "./cardPlace";
import { Interactive } from "./Interactive";
import "./offers.css";
import { isPrimary, useOverlay, voice } from "./store";

const LINGER_MS = 90_000; // unanswered and with the pointer elsewhere, the card leaves by itself
const PC_VOICE = "af_heart"; // the voice on this PC that takes over from a Google one
const TURNS_ASKED = 400; // the most turns the week's card asks the brain for

/** Is Pyxi still, on this screen? (Everything shared/offers.ts `quiet` wants to know.) */
function stillness() {
  const s = useOverlay.getState();
  return {
    connected: s.connected,
    state: s.state,
    speaking: voice.busy,
    listening: s.listening || (!!s.dictation && s.dictation.phase !== "done"),
    jobs: Object.values(s.jobs).filter((j) => j.status === "running" || j.status === "queued").length,
    asks: s.requests.length,
    // A walk-through, Pyxi's hands on the mouse, a model telling its story: all still "doing".
    guiding: !!s.guide || !!s.driving || !!s.object || !!s.walkthrough,
    touring: s.touring,
  };
}

// "Show it" for the kept model: fold the panel away if it is open, and put the model back up.
if (isPrimary)
  onShowModel((spec) => {
    if (document.querySelector(".dial-wrap")) toggleNotch();
    useOverlay.setState({ object: { spec: { ...spec, auto_play: true }, audioKey: `kept:${spec.id}`, version: 1, restart: true, place: null }, scene: null, palace: null });
  });

export function OfferCard() {
  const showing = useTastes((s) => s.showing);
  const others = useOverlay((s) => [s.places ? "places" : null, s.answerCard ? "answer" : null, s.worked ? "worked" : null].filter(Boolean).join(","));
  const [leaving, setLeaving] = useState(false);
  const over = useRef(false);

  // The clock: how long Pyxi has been still. A card comes up only after that (offers.ts).
  useEffect(() => {
    if (!isPrimary) return undefined;
    let since = 0;
    let finishes = useTastes.getState().finishes;
    const id = window.setInterval(() => {
      const now = performance.now();
      // Something has just finished: the quiet that counts starts now, not before it.
      const n = useTastes.getState().finishes;
      if (n !== finishes) {
        finishes = n;
        since = 0;
      }
      if (!quiet(stillness())) {
        since = 0;
        return;
      }
      if (!since) since = now;
      pump(now - since);
    }, 300);
    return () => window.clearInterval(id);
  }, []);

  // Unanswered, it leaves by itself (that is not a "Not now"); resting the pointer on it keeps it.
  const at = showing?.at;
  useEffect(() => {
    if (!at) return undefined;
    setLeaving(false);
    let idle = 0;
    const id = window.setInterval(() => {
      if (over.current || voice.busy) idle = 0;
      else idle += 500;
      if (idle >= LINGER_MS) leftAlone();
      else setLeaving(idle >= LINGER_MS - 700);
    }, 500);
    return () => window.clearInterval(id);
  }, [at]);

  if (!showing || !isPrimary) return null;
  const { kind } = showing;
  const words = OFFER_WORDS[kind];
  const view = { w: innerWidth, h: innerHeight };
  const yes = () => {
    voice.stop("offer");
    showPlans();
    usePanel.setState({ settingsSection: "account" });
    openNotch("settings");
    accepted();
  };
  const no = () => {
    voice.stop("offer");
    declined();
  };
  return (
    <Interactive
      className={`pc-card pc-offer offer-${kind} ${leaving ? "leaving" : ""}`}
      style={{ left: sideSpot("offer", others.split(",").filter(Boolean) as SideCard[], view), top: TOP_STRIP, width: SIDE_WIDTHS.offer(view), maxHeight: view.h - TOP_STRIP - 24 }}
      onEnter={() => { over.current = true; }}
      onLeave={() => { over.current = false; }}
    >
      <CardTab label={kind === "trial" ? (showing.moment === "last" ? "Last day of your trial" : "Day 5 of your trial") : words.tab} />
      <button className="pc-close" onClick={no} aria-label="Not now" title="Not now"><Close /></button>
      <div className="pc-title">{words.title}</div>
      {kind === "cloud_voice" && <VoiceOffer />}
      {kind === "models_3d" && <ModelOffer />}
      {kind === "routines" && <RoutineOffer />}
      {kind === "integrations" && <IntegrationOffer />}
      {kind === "trial" && <TrialOffer moment={showing.moment ?? "day5"} />}
      <div className="of-acts">
        <button className="pc-btn primary" onClick={yes}>{words.yes}</button>
        <button className="pc-btn of-no" onClick={no}>{words.no}</button>
      </div>
      <p className="of-fine">{kind === "trial" ? TRIAL_PRICE_LINE : PRICE_LINE}</p>
    </Interactive>
  );
}

// ---------------------------------------------------------------------------- Google's voices
const same = (a: string, b: string) => a.replace(/\s+/g, " ").trim().toLowerCase() === b.replace(/\s+/g, " ").trim().toLowerCase();

function VoiceOffer() {
  const clip = useTastes((s) => s.voiceClip);
  const local = useTastes((s) => s.localClip);
  const refused = useTastes((s) => s.refused.cloud_voice);
  const [playing, setPlaying] = useState<"google" | "pc" | null>(null);
  const [waiting, setWaiting] = useState(false);
  const wanted = useRef(false);
  useEffect(() => () => voice.stop("offer"), []);

  const play = (which: "google" | "pc", b64: string | null, text: string) => {
    voice.stop("offer");
    setPlaying(which);
    voice.enqueue({ b64, text, owner: "offer", onEnd: () => setPlaying((p) => (p === which ? null : p)), onCancel: () => setPlaying((p) => (p === which ? null : p)) });
  };
  // The built-in voice's reading arrives a moment after it is asked for: play it then.
  useEffect(() => {
    if (!local || !wanted.current) return;
    wanted.current = false;
    setWaiting(false);
    if (local.audio) play("pc", local.audio, local.text);
  }, [local]);
  // The brain never answered (the voice on this PC is not downloaded, or it is busy).
  useEffect(() => {
    if (!waiting) return undefined;
    const id = window.setTimeout(() => { wanted.current = false; setWaiting(false); }, 12_000);
    return () => window.clearTimeout(id);
  }, [waiting]);

  if (!clip)
    return <p className="of-say">{refused || "You've heard your 15 lines in Google's voices. I'm using the voice on this PC from here. It is the same me, with a plainer voice."}</p>;
  const press = (which: "google" | "pc") => {
    if (playing === which) {
      voice.stop("offer");
      setPlaying(null);
      return;
    }
    if (which === "google") return play("google", clip.audio, clip.text);
    if (local?.audio && local.asked === clip.text) return play("pc", local.audio, local.text);
    wanted.current = true;
    setWaiting(true);
    askLocalClip(clip.text, PC_VOICE);
  };
  const other = local && local.asked === clip.text && local.audio && !same(local.text, clip.text) ? local.text : "";
  return (
    <>
      <p className="of-say">That was the last of your 15 lines in Google's voices. Here is what I just said, both ways.</p>
      <blockquote className="of-quote">{clip.text}</blockquote>
      <div className="of-voices">
        <button type="button" className={`of-voice ${playing === "google" ? "on" : ""}`} onClick={() => press("google")} aria-pressed={playing === "google"}>
          <span className="of-play">{playing === "google" ? <Stop /> : <Play />}</span>
          <span className="of-voice-text"><b>Google's voice</b><small>The one you have been hearing</small></span>
          <VoiceBars live={playing === "google"} />
        </button>
        <button type="button" className={`of-voice plain ${playing === "pc" ? "on" : ""}`} onClick={() => press("pc")} aria-pressed={playing === "pc"} disabled={waiting}>
          <span className="of-play">{playing === "pc" ? <Stop /> : <Play />}</span>
          <span className="of-voice-text"><b>The voice on this PC</b><small>{waiting ? "Getting it ready" : "What I use from here"}</small></span>
          <VoiceBars live={playing === "pc"} />
        </button>
      </div>
      {other && <p className="of-note">The voice on this PC is reading its own sample line: "{other}"</p>}
      {local && local.asked === clip.text && !local.audio && <p className="of-note">I couldn't get the voice on this PC to read that just now.</p>}
    </>
  );
}

// ---------------------------------------------------------------------------- 3D models
/** Things that could be built next, as faint outlines: ideas, not promises. */
const NEXT_BUILDS: { name: string; path: string }[] = [
  { name: "A desk lamp", path: "M14 52h28M28 52V40M28 40 18 22M18 22l14-8M26 10l16 10-6 10-16-10Z" },
  { name: "A gearbox", path: "M32 20a12 12 0 1 0 0 24 12 12 0 0 0 0-24ZM32 12v8M32 44v8M12 32h8M44 32h8M18 18l6 6M40 40l6 6M46 18l-6 6M24 40l-6 6M32 28a4 4 0 1 0 0 8 4 4 0 0 0 0-8Z" },
  { name: "A heart valve", path: "M32 52C16 42 10 32 10 23a10 10 0 0 1 22-5 10 10 0 0 1 22 5c0 9-6 19-22 29ZM24 26c4 4 12 4 16 0M32 29v12" },
];

function ModelOffer() {
  const model = useTastes((s) => s.model);
  const refused = useTastes((s) => s.refused.models_3d);
  const parts = model?.spec.parts.length ?? 0;
  return (
    <>
      <p className="of-say">
        {model
          ? `I built this for you: ${model.spec.title}${parts > 1 ? `, in ${parts} parts` : ""}. It is yours, and it stays on this PC. That was the one build on your plan.`
          : refused || "You've built your free 3D model. That was the one build on your plan."}
      </p>
      <div className="of-shelf">
        {model && (
          <button type="button" className="of-built" onClick={showModel} title="Show it again">
            <span className="of-built-art"><Cube /></span>
            <b>{model.spec.title}</b>
            <small>Yours. Press to see it again</small>
          </button>
        )}
        <div className="of-next" aria-label="What I could build next">
          {NEXT_BUILDS.map((n) => (
            <span key={n.name} className="of-ghost">
              <svg viewBox="0 0 64 64" aria-hidden="true"><path d={n.path} /></svg>
              <small>{n.name}</small>
            </span>
          ))}
        </div>
      </div>
      <p className="of-note">Next, on Pro: anything you can name or photograph.</p>
    </>
  );
}

// ---------------------------------------------------------------------------- routines
const when = (ms: number) => new Date(ms).toLocaleString(undefined, { weekday: "short", day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });

function RoutineOffer() {
  const routine = useTastes((s) => s.routine);
  const runs = useTastes((s) => s.runs);
  const refused = useTastes((s) => s.refused.routines);
  const next = routine?.next_run && routine.next_run * 1000 > Date.now() ? routine.next_run * 1000 : null;
  const first = 3 - runs.length; // the runs this app saw are the latest ones
  return (
    <>
      <p className="of-say">{refused || "Your routine has had its three runs. Here is the receipt."}</p>
      <div className="of-receipt">
        <i className="of-stamp" aria-hidden="true">3 of 3<br />runs</i>
        <header><b>PYXI</b><span>one routine, three runs</span></header>
        {routine?.task && <div className="of-rc-task">{routine.task}</div>}
        <dl>
          {runs.map((r, i) => (
            <div key={r.at}>
              <dt>Run {first + i + 1}<span>{when(r.at)}</span>{r.did && <em>{r.did}</em>}</dt>
              <dd>done</dd>
            </div>
          ))}
          {!runs.length && <div><dt>Runs</dt><dd>3 of 3</dd></div>}
        </dl>
        {next && <div className="of-rc-next"><span>Would have run next</span><b>{when(next)}</b></div>}
        <footer>Routines come with Pro and Max.</footer>
      </div>
    </>
  );
}

// ---------------------------------------------------------------------------- integrations
function IntegrationOffer() {
  const integration = useTastes((s) => s.integration);
  const refused = useTastes((s) => s.refused.integrations);
  const [audit, setAudit] = useState<AuditEntry[]>([]);
  const name = integration?.name ?? "";
  // What the activity log knows was done through this connection (only lines that name it).
  useEffect(() => {
    if (!name) return undefined;
    const off = brain.on((e) => {
      if (e.type === "audit") setAudit(e.entries);
    });
    brain.send({ type: "audit_get" });
    return off;
  }, [name]);
  const since = Date.now() - 49 * 3_600_000;
  const logged = name ? audit.filter((e) => e.ts * 1000 >= since && !e.undone && `${e.what} ${e.detail}`.toLowerCase().includes(name.toLowerCase())).map((e) => e.what) : [];
  const did = [...new Set([...(integration?.did ?? []), ...logged])].slice(0, 4);
  return (
    <>
      <div className="of-clock">
        <i className="of-big-lamp" aria-hidden="true" />
        <p className="of-say">{refused || `Your 48 hours with ${name || "this connection"} are up.`}</p>
      </div>
      {did.length > 0 && (
        <div className="of-did">
          <h5>What I did with it</h5>
          <ul>{did.map((d) => <li key={d}>{d}</li>)}</ul>
        </div>
      )}
      <p className="of-note">{FEATURE_NAME.integrations} come with Pro and Max, with no clock on them.</p>
    </>
  );
}

// ---------------------------------------------------------------------------- the trial
function TrialOffer({ moment }: { moment: "day5" | "last" }) {
  const account = useAccount((s) => s.account);
  const [rows, setRows] = useState<WeekRow[] | null>(null);
  const ends = account?.trial_ends_at ? Date.parse(account.trial_ends_at) : Number.NaN;
  const since = Number.isNaN(ends) ? Date.now() - 7 * 86_400_000 : ends - 7 * 86_400_000;
  // Real numbers only: the brain's own list of turns and its activity log, since the trial began.
  useEffect(() => {
    let live = true;
    let turns: unknown = null;
    let audit: unknown = null;
    const done = () => live && setRows(weekRows({ turns, audit, since, account: useAccount.getState().account }, TURNS_ASKED));
    const off = brain.on((e) => {
      if (e.type !== "audit") return;
      audit = e.entries;
      done();
    });
    brain.send({ type: "audit_get" });
    fetch(brainUrl(`/api/turns?limit=${TURNS_ASKED}`))
      .then((r) => (r.ok ? r.json() : null))
      .then((t) => { turns = t; done(); })
      .catch(() => done());
    return () => { live = false; off(); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [since]);
  const toTry = lamps(account).some((l) => l.state !== "out");
  return (
    <>
      {rows && rows.length > 0 && (
        <div className="of-week">
          {rows.map((r) => (
            <div key={r.label} className="of-fig"><b>{r.figure}</b><span>{r.label}</span></div>
          ))}
        </div>
      )}
      <p className="of-say">{trialEndLine(moment, friendlyDate(account?.trial_ends_at))}</p>
      {moment === "day5" && toTry && <p className="of-note">There is still something to try before then. The lamps in my panel show what.</p>}
    </>
  );
}
