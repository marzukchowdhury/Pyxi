/**
 * The result sheet: the proper home for a worked answer (Ledger's reading of a sheet, a bill
 * split between people). The notch's one-line card cannot hold one, so a notice that carries a
 * breakdown comes here instead (store.ts, resultText.ts): the headline with its figure, the
 * breakdown as a table with a bar on every line and the one that matters marked, the cautions
 * as a list to tick off, and a box to ask the next thing about it, which goes to Pyxi as an
 * ordinary chat message. It is the same data the notice has always carried, shown properly.
 */
import { type FormEvent, useState } from "react";
import { bridge } from "../shared/bridge";
import { Close, Send } from "../shared/icons";
import { brain } from "../shared/socket";
import { trusted } from "../shared/trusted";
import { webLink } from "./answerCardText";
import { CardTab, Facts } from "./cardKit";
import { useCardLife } from "./cardLife";
import { type SideCard, SIDE_WIDTHS, sideSpot, TOP_STRIP } from "./cardPlace";
import { figureOf } from "./cardShape";
import { Interactive } from "./Interactive";
import { checklist, summaryOf } from "./resultText";
import { useOverlay } from "./store";

const LINGER_MS = 120_000; // a breakdown is read, and often asked about

export function ResultSheet() {
  const worked = useOverlay((s) => s.worked);
  const close = useOverlay((s) => s.closeWorked);
  const others = useOverlay((s) => [s.places ? "places" : null, s.products ? "products" : null, s.dining ? "dining" : null, s.booking ? "booking" : null, s.answerCard ? "answer" : null].filter(Boolean).join(","));
  const life = useCardLife(worked?.job_id ? `${worked.job_id}:${worked.title}` : undefined, LINGER_MS, close);
  const [ask, setAsk] = useState("");
  const [done, setDone] = useState<number[]>([]);
  const [typing, setTyping] = useState(false);
  if (!worked) return null;
  const view = { w: innerWidth, h: innerHeight };
  const head = figureOf(worked.title);
  const summary = summaryOf(worked);
  const checks = checklist(worked);
  const link = webLink(worked.link);
  const send = (e: FormEvent) => {
    e.preventDefault();
    const text = ask.trim();
    if (!text || !e.nativeEvent.isTrusted) return;
    brain.send({ type: "text", text }); // the same message the chat box sends
    setAsk("");
  };
  return (
    <Interactive
      className={`pc-card pc-answer pc-worked ${life.leaving && !typing ? "leaving" : ""}`}
      style={{ left: sideSpot("worked", others.split(",").filter(Boolean) as SideCard[], view), top: TOP_STRIP, width: SIDE_WIDTHS.worked(view), maxHeight: view.h - TOP_STRIP - 24 }}
      onEnter={life.onEnter}
      onLeave={life.onLeave}
    >
      <CardTab label={`${worked.agent?.trim() || "Pyxi"} finished`} />
      <button className="pc-close" onClick={close} aria-label="Close"><Close /></button>
      <div className="pc-title">{head ? head.label : worked.title}</div>
      {head && <div className="answer-figure"><span>{head.figure}</span>{head.rest && <small>{head.rest}</small>}</div>}
      {summary && <div className="answer-note">{summary}</div>}
      <Facts id={worked.job_id} facts={worked.changes} title={worked.title} />
      {checks.length > 0 && (
        <div className="rs-checks">
          <div className="rs-head">To check</div>
          {checks.map((c, i) => (
            <label key={i} className={`rs-check ${done.includes(i) ? "done" : ""}`}>
              <input type="checkbox" checked={done.includes(i)} onChange={() => setDone((d) => (d.includes(i) ? d.filter((x) => x !== i) : [...d, i]))} />
              <span>{c}</span>
            </label>
          ))}
        </div>
      )}
      {link && <button className="pc-btn rs-open" title={link} onClick={trusted(() => bridge.openExternal(link))}>Open</button>}
      <form className="rs-ask" onSubmit={send}>
        <input
          type="text"
          value={ask}
          maxLength={500}
          placeholder="Ask a follow-up"
          aria-label="Ask a follow-up"
          onChange={(e) => setAsk(e.target.value)}
          onFocus={() => { setTyping(true); life.onEnter(); }}
          onBlur={() => { setTyping(false); life.onLeave(); }}
        />
        <button className="pc-btn primary" type="submit" aria-label="Send" disabled={!ask.trim()}><Send width={15} height={15} /></button>
      </form>
    </Interactive>
  );
}
