/**
 * The opened panel: the dial.
 *
 * The notch widens into an arc flush with the top of the screen. The panel's areas are words
 * on a wheel that turns under the firefly's light: the lit word is where you are, its
 * neighbours sit either side, and the page below slides the way the wheel turned.
 *
 *   click a word        the wheel turns to it
 *   drag or scroll      the wheel turns a word at a time
 *   Left / Right        the one before, the next one (not while typing in a box)
 *   1 to 9              jump straight to an area
 *   Escape, the cross   fold the panel away (Notch.tsx owns folding)
 *
 * The arithmetic (which words show, where they sit, what a key does, how big the arc is on
 * this screen) is in dialWheel.ts, tested without a screen. The areas themselves are the
 * panel's own (panel/Panel.tsx and friends), unchanged in what they do: dial.css gives them
 * the paper look and the lights-off mood.
 */
import { type CSSProperties, type PointerEvent as ReactPointerEvent, type ReactNode, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { Activity } from "../panel/Activity";
import { Routines } from "../panel/Connections";
import { Integrations } from "../panel/Integrations";
import { Chat, Gallery, isTab, Palace, Settings, type Tab, TABS, Team, useGoTo } from "../panel/Panel";
import { Files } from "../panel/Files";
import { TasteLamps } from "../panel/PlanNote";
import { VoiceStudio } from "../panel/VoiceStudio";
import { Close, Next, Prev } from "../shared/icons";
import { useMood } from "../shared/mood";
import { trusted } from "../shared/trusted";
import { type CardButtonKind, type CardButtonSpec, retryLine } from "./cardButtons";
import "./dial.css";
import { type DialSize, dialKey, DRAG_STEP, dragSteps, guessWidth, layoutWheel, ROOM, turnBy, WHEEL_REST_MS, wordAngle, wrap } from "./dialWheel";
import { FileReady } from "./FileReady";
import { useOverlay } from "./store";

type Toast = ReturnType<typeof useOverlay.getState>["toasts"][number];

/** The one line under the arc that says what the area is for. */
const ABOUT: Record<Tab, string> = {
  chat: "Ask about anything on your screen.",
  team: "Pyxi hands each job to whoever fits.",
  files: "Everything Pyxi made for you, to open again.",
  routines: "What Pyxi does without being asked.",
  palace: "Kept on this PC. Forget any of it.",
  activity: "Everything done for you, with Undo.",
  gallery: "They float over your screen, with narration.",
  voice: "How Pyxi sounds and listens.",
  integrations: "Nothing is sent or posted without an Allow card.",
  settings: "Your plan, and what Pyxi may do.",
};

/** How far the tick ring turns for one word (it only has to feel like one wheel). */
const TICK_TURN = 5.4;

/** A finished errand's card, as the notch would show it folded: here it sits in Chat. */
export interface DialCard {
  result: Toast;
  file: boolean;
  buttons: CardButtonSpec[];
  /** Share of its time still to go (it leaves by itself, paused while the pointer is on the panel). */
  left: number;
  press: (kind: CardButtonKind) => void;
  dismiss: () => void;
  sendBack: () => void;
}

interface Props {
  tab: Tab;
  onTab: (tab: Tab) => void;
  size: DialSize;
  /** Folding away: the panel closes back into the notch. */
  folding: boolean;
  /** What Pyxi is doing, in the notch's own words ("Ready", "Listening", "Looking at ..."). */
  status: string;
  /** Listening or speaking: the light pulses. Thinking: it flickers. */
  live: boolean;
  spin: boolean;
  card: DialCard | null;
  onClose: () => void;
}

const typing = (el: EventTarget | null): boolean =>
  el instanceof HTMLElement && (el.matches("input, textarea, select") || el.isContentEditable);

export function Dial({ tab, onTab, size, folding, status, live, spin, card, onClose }: Props) {
  const mood = useMood();
  const n = TABS.length;
  const cur = Math.max(0, TABS.findIndex(([id]) => id === tab));
  const requests = useOverlay((s) => s.requests);
  const waiting = requests.length + (card ? 1 : 0);

  // Each word's real width, measured once the font is in: the wheel is laid out from these.
  const words = useRef<(HTMLButtonElement | null)[]>([]);
  const [widths, setWidths] = useState<number[]>(() => TABS.map(([, label]) => guessWidth(label)));
  useLayoutEffect(() => {
    const measure = () => {
      const got = words.current.map((el, i) => el?.offsetWidth || guessWidth(TABS[i][1]));
      setWidths((now) => (now.every((w, i) => w === got[i]) ? now : got));
    };
    measure();
    void document.fonts?.ready.then(measure);
  }, []);
  const room = useMemo(() => ({ ...ROOM, band: size.width - 4 }), [size.width]);
  const spots = useMemo(() => layoutWheel(widths, cur, room), [widths, cur, room]);

  // The way the wheel last turned: the page slides in from that side, and the ticks turn with it.
  const last = useRef({ cur, turned: 0, by: 0, offsets: spots.map((s) => s.offset) });
  if (last.current.cur !== cur) {
    const by = turnBy(last.current.cur, cur, n);
    last.current = { ...last.current, cur, by, turned: last.current.turned - by * TICK_TURN };
  }
  // A word that has gone round the back must not sweep across the front.
  const jumped = spots.map((s, i) => Math.abs(s.offset - last.current.offsets[i]) > Math.floor(n / 2));
  useEffect(() => {
    last.current.offsets = spots.map((s) => s.offset);
  }, [spots]);

  const focusLit = useRef(false);
  const go = (to: number, focus = false) => {
    focusLit.current = focus;
    onTab(TABS[wrap(to, n)][0]);
  };
  useGoTo(onTab);
  useEffect(() => {
    if (!focusLit.current) return;
    focusLit.current = false;
    words.current[cur]?.focus({ preventScroll: true });
  }, [cur]);
  // Unfolded: the lit word has the keyboard, so Left and Right work at once.
  useEffect(() => {
    words.current[cur]?.focus({ preventScroll: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Keys. Escape is the notch's (it folds the panel); Tab is nobody's, so there is no trap.
  const dial = useRef<HTMLDivElement>(null);
  const live_ = useRef({ cur, go });
  live_.current = { cur, go };
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const move = dialKey({
        key: e.key,
        cur: live_.current.cur,
        n,
        held: e.altKey || e.ctrlKey || e.metaKey,
        typing: typing(e.target),
        onDial: !!dial.current?.contains(e.target as Node),
      });
      if (!move) return;
      e.preventDefault();
      live_.current.go(move.to, move.focus);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [n]);

  // The mouse wheel over the arc: one word a flick.
  const band = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = band.current;
    if (!el) return undefined;
    let rested = 0;
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      const d = e.deltaY || e.deltaX;
      const now = performance.now();
      if (!d || now - rested < WHEEL_REST_MS) return;
      rested = now;
      live_.current.go(live_.current.cur + (d > 0 ? 1 : -1));
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, []);

  // Dragging the arc: the words follow the pointer, and every DRAG_STEP px is one word.
  const drag = useRef<{ x: number; used: number; moved: boolean } | null>(null);
  const [pull, setPull] = useState(0);
  const onDown = (e: ReactPointerEvent<HTMLDivElement>) => {
    if (e.button !== 0 || (e.target as HTMLElement).closest(".dial-tool")) return;
    drag.current = { x: e.clientX, used: 0, moved: false };
  };
  const onMove = (e: ReactPointerEvent<HTMLDivElement>) => {
    const d = drag.current;
    if (!d) return;
    const dx = e.clientX - d.x;
    if (!d.moved) {
      if (Math.abs(dx) < 6) return;
      d.moved = true;
      // From here the pointer is the band's: the click that ends a drag picks no word.
      e.currentTarget.setPointerCapture(e.pointerId);
    }
    const steps = dragSteps(dx - d.used);
    if (steps) {
      d.used -= steps * DRAG_STEP;
      go(live_.current.cur + steps);
    }
    setPull(dx - d.used);
  };
  const onUp = () => {
    drag.current = null;
    setPull(0);
  };

  const vars = {
    "--dial-w": `${size.width}px`,
    "--dial-h": `${size.height}px`,
    "--band-h": `${size.band}px`,
    "--word-y": `${size.wordY}px`,
    "--lip-y": `${size.lipY}px`,
    "--wheel-r": `${size.radius}px`,
    "--lip-r": `${size.radius - (size.lipY - size.wordY)}px`,
    "--turn": `${last.current.turned.toFixed(2)}deg`,
    "--pull": `${wordAngle(pull, size.radius).toFixed(3)}deg`,
  } as CSSProperties;
  const centerY = size.wordY + size.radius;
  const area = TABS[cur][0];

  return (
    <div
      className={`dial-wrap ${folding ? "folding" : ""} ${size.compact ? "compact" : ""} ${pull ? "pulling" : ""}`}
      data-mood={mood}
      data-state={live ? "live" : spin ? "thinking" : "idle"}
      style={vars}
      onClick={(e) => e.stopPropagation()}
    >
      <div className="dial-clip">
        <div className="dial-panel" role="dialog" aria-label="Pyxi">
          <div ref={band} className="dial-band" onPointerDown={onDown} onPointerMove={onMove} onPointerUp={onUp} onPointerCancel={onUp}>
            <i className="dial-cone" aria-hidden="true" />
            <svg className="dial-arc" aria-hidden="true" width="100%" height="100%">
              <g style={{ transform: `translate(50%, ${centerY}px)` }}>
                <circle className="dial-ticks" r={size.radius - (size.compact ? 15 : 18)} pathLength={1800} />
                <circle className="dial-lip" r={size.radius - (size.lipY - size.wordY)} />
              </g>
            </svg>
            <i className="dial-pointer" aria-hidden="true" />
            {/* The notch itself, still there: its light and what Pyxi is doing. */}
            <div className="dial-notch" role="status">
              <i className="dial-light" aria-hidden="true" />
              <span className={spin || live ? "busy" : ""}>{status}</span>
            </div>
            <div ref={dial} className="dial-words" role="tablist" aria-label="Turn the dial to look around">
              {TABS.map(([id, label], i) => {
                const s = spots[i];
                return (
                  <button
                    key={id}
                    ref={(el) => { words.current[i] = el; }}
                    type="button"
                    role="tab"
                    id={`dial-tab-${id}`}
                    aria-controls="dial-area"
                    aria-selected={s.far === 0}
                    aria-hidden={!s.shown || undefined}
                    tabIndex={s.far === 0 ? 0 : -1}
                    className={`dial-word ${jumped[i] ? "jump" : ""} ${id === "chat" && waiting && s.far !== 0 ? "waiting" : ""}`}
                    data-far={s.far}
                    style={{ "--a": `${wordAngle(s.x, size.radius).toFixed(3)}deg` } as CSSProperties}
                    title={s.far === 0 ? undefined : `${label} (${i + 1})`}
                    onClick={() => go(i, true)}
                  >
                    <span>{label}</span>
                  </button>
                );
              })}
            </div>
            <button type="button" className="dial-tool turn-l" tabIndex={-1} aria-label="Turn to the one before" title="The one before (Left)" onClick={() => go(cur - 1)}><Prev /></button>
            <button type="button" className="dial-tool turn-r" tabIndex={-1} aria-label="Turn to the next one" title="The next one (Right)" onClick={() => go(cur + 1)}><Next /></button>
            <button type="button" className="dial-tool fold" aria-label="Fold away (Esc)" title="Fold away (Esc)" onClick={(e) => { e.stopPropagation(); onClose(); }}><Close /></button>
          </div>
          <div className="dial-sheet notch-full">
            <section
              key={area}
              id="dial-area"
              role="tabpanel"
              aria-labelledby={`dial-tab-${area}`}
              className={`dial-area area-${area} ${last.current.by > 0 ? "from-right" : last.current.by < 0 ? "from-left" : ""}`}
            >
              <p className="dial-about">{ABOUT[area]}</p>
              {/* What there is to try on the trial or Starter: seen when the panel opens, silent. */}
              {area === "chat" && <TasteLamps onGo={(to) => isTab(to) && onTab(to)} />}
              {area === "chat" && <Cards card={card} onFold={onClose} />}
              <div className="dial-body">
                <Area area={area} />
              </div>
            </section>
          </div>
        </div>
      </div>
    </div>
  );
}

function Area({ area }: { area: Tab }): ReactNode {
  switch (area) {
    case "chat": return <Chat />;
    case "team": return <Team />;
    case "files": return <Files />;
    case "routines": return <Routines />;
    case "palace": return <Palace />;
    case "activity": return <Activity />;
    case "gallery": return <Gallery />;
    case "voice": return <VoiceStudio />;
    case "integrations": return <Integrations />;
    case "settings": return <Settings />;
  }
}

/**
 * What is waiting on you, in Chat: a teammate's Allow / Don't card, and the card of an errand
 * that just finished, each with the buttons it has when the panel is folded. (Folded, these
 * show under the notch; with the panel open they would be behind it.)
 */
function Cards({ card, onFold }: { card: DialCard | null; onFold: () => void }) {
  const requests = useOverlay((s) => s.requests);
  const answer = useOverlay((s) => s.answer);
  if (!requests.length && !card) return null;
  return (
    <div className="dial-cards">
      {requests.map((r) =>
        r.kind === "confirm" && !r.fields ? (
          <div key={r.request_id} className="turn-card asks">
            <span className="turn-mode asks">Asks first</span>
            <h3>{r.agent} needs your OK</h3>
            <p className="turn-what">{r.action}</p>
            {r.reason && <p className="turn-quote">{r.reason}</p>}
            <div className="turn-btns">
              <button className="primary" onClick={trusted(() => answer(r.request_id, true))}>Allow</button>
              {r.always && <button className="ghost" onClick={trusted(() => answer(r.request_id, "always"))}>{r.always}</button>}
              <button className="ghost" onClick={trusted(() => answer(r.request_id, false))}>Don't</button>
            </div>
          </div>
        ) : (
          // A question, a form, an address to check, their turn in the browser: those cards
          // sit on the screen itself, behind this panel. Fold it and they are in front.
          <div key={r.request_id} className="turn-card asks">
            <span className="turn-mode asks">Asks first</span>
            <h3>{r.kind === "address" ? "Pyxi wants to check an address" : r.handover ? "Your turn" : r.secret ? `${r.agent} needs a password` : `${r.agent} has a question`}</h3>
            {(r.question || r.action) && <p className="turn-what">{r.question ?? r.action}</p>}
            <div className="turn-btns">
              <button className="primary" onClick={onFold}>Show it</button>
            </div>
          </div>
        ),
      )}
      {card && (
        <div className={`turn-card ${card.result.ok ? "" : "failed"} ${card.file ? "has-file" : ""}`}>
          <button className="turn-x" aria-label="Close" title="Close" onClick={card.dismiss}><Close /></button>
          {card.file ? (
            <>
              <FileReady result={card.result} />
              {card.result.actions.includes("send_back") && (
                <div className="turn-btns"><button className="ghost" onClick={card.sendBack}>Send it back</button></div>
              )}
            </>
          ) : (
            <>
              <span className="turn-mode">{card.result.ok ? "Done" : "Didn't work"}</span>
              <h3>{card.result.title}</h3>
              <p className="turn-what">{card.result.body}</p>
              {card.result.changes.length > 0 && (
                <ul className="turn-changes">{card.result.changes.slice(0, 3).map((c) => <li key={c}>{c}</li>)}</ul>
              )}
              {card.buttons.some((b) => b.kind === "retry") && card.result.retry && <p className="turn-retry">{retryLine(card.result.retry)}</p>}
              {card.buttons.length > 0 && (
                <div className="turn-btns">
                  {card.buttons.map((b) => (
                    <button key={b.kind} className={b.primary ? "primary" : "ghost"} title={b.hint} onClick={() => card.press(b.kind)}>{b.label}</button>
                  ))}
                </div>
              )}
            </>
          )}
          <i className="turn-timer" style={{ transform: `scaleX(${card.left})` }} />
        </div>
      )}
    </div>
  );
}
