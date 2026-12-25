/**
 * How their PC is doing: a little computer with a face, then what was found, worst first. A
 * finding that has a Windows page of its own has a button that opens it, and changes nothing.
 * The same card shows a repair before and after, steps to take right now, and the write-up for
 * a help desk; under it, how far the trouble is once there is a way behind it.
 */
import { useState } from "react";
import { bridge } from "../shared/bridge";
import { Close } from "../shared/icons";
import type { PcCheckup } from "../shared/protocol";
import { trusted } from "../shared/trusted";
import { type Finding, footer, mood, share, soFar, tidyFindings } from "./pcCheckText";

export function PcCheck({ check, live, close }: { check: PcCheckup; live: boolean; close: () => void }) {
  const rows = tidyFindings(check);
  const feels = check.kind === "aid" ? "bad" : check.kind === "ticket" ? "look" : mood(check.kind === "fix" ? rows.slice(-1) : rows);
  const steps = soFar(check);
  return (
    <div className="pc-card ck-card">
      <button className="pc-close" onClick={close} aria-label="Close"><Close /></button>
      <div className="ck-top">
        <Computer feels={feels} />
        <div>
          <div className="ck-title"><i className={`pc-lamp ${live ? "live" : ""}`} aria-hidden="true" />{check.title}</div>
          {check.verdict && <span className={`ck-verdict ${feels}`}>{check.verdict}</span>}
        </div>
      </div>
      {!!check.todo?.length && <ol className="ck-todo">{check.todo.map((s) => <li key={s}>{s}</li>)}</ol>}
      {!!rows.length && <div className="ck-rows">{rows.map((r, i) => <Row key={`${r.label} ${i}`} row={r} n={i} />)}</div>}
      {check.ticket && <Ticket text={check.ticket} file={check.file ?? ""} />}
      {!!steps.length && (
        <div className="ck-sofar">
          <b>So far</b>
          <ol>{steps.map((s, i) => <li key={i} className={s.kind}><time>{s.at}</time><span><i>{s.says}</i> {s.text}</span></li>)}</ol>
        </div>
      )}
      <div className="ck-foot">{footer(check, rows)}</div>
    </div>
  );
}

function Ticket({ text, file }: { text: string; file: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <>
      <pre className="ck-ticket" tabIndex={0}>{text}</pre>
      <div className="ck-buttons">
        <button className="main" onClick={trusted(() => { bridge.runAction("copy", text); setCopied(true); })}>{copied ? "Copied" : "Copy it all"}</button>
        {file && <button onClick={trusted(() => void bridge.openFile(file))}>Open the file</button>}
      </div>
    </>
  );
}

function Row({ row: r, n }: { row: Finding; n: number }) {
  const fill = share(r.fill);
  return (
    <div className={`ck-row ${r.state}`} style={{ ["--n" as string]: n }}>
      <Mark state={r.state} />
      <b>{r.label}</b>
      <span className="ck-value">{r.value}</span>
      {fill !== null && <span className="ck-bar" aria-hidden="true"><i style={{ width: `${fill}%` }} /></span>}
      {r.note && r.state !== "good" && <small>{r.note}</small>}
      {r.opens && (
        <button onClick={trusted(() => bridge.openWindowsPage(r.page!))}>
          {r.opens}
          <svg viewBox="0 0 12 12" aria-hidden="true"><path d="M4 2h6v6M10 2 3 9" /></svg>
        </button>
      )}
    </div>
  );
}

const SAYS = { good: "Fine", look: "Worth a look", bad: "Likely the trouble", info: "" };

function Mark({ state }: { state: Finding["state"] }) {
  return (
    <i className="ck-mark" role={SAYS[state] ? "img" : undefined} aria-label={SAYS[state] || undefined} aria-hidden={SAYS[state] ? undefined : true}>
      <svg viewBox="0 0 12 12">{state === "good" ? <path d="M2.5 6.5 5 9l4.5-6" /> : state === "bad" ? <path d="M3 3l6 6M9 3 3 9" /> : state === "look" ? <path d="M6 2.4v4.4M6 9.4v.1" /> : <path d="M3.4 6h5.2" />}</svg>
    </i>
  );
}

function Computer({ feels }: { feels: "good" | "look" | "bad" }) {
  return (
    <svg className={`ck-pc ${feels}`} viewBox="0 0 84 72" aria-hidden="true">
      <path className="stand" d="M33 55h18l3 11H30z" />
      <path className="foot" d="M22 67.5h40" />
      <rect className="case" x="3" y="3" width="78" height="53" rx="8" />
      <rect className="glass" x="9" y="9" width="66" height="41" rx="4" />
      <g className="eyes"><ellipse cx="31" cy="26" rx="3" ry="4.2" /><ellipse cx="53" cy="26" rx="3" ry="4.2" /></g>
      <path className="mouth" d={feels === "good" ? "M34 36q8 7 16 0" : feels === "look" ? "M35 39h14" : "M34 41q8-7 16 0"} />
      {feels === "bad" && <path className="brow" d="M25 18l9 3M59 18l-9 3" />}
    </svg>
  );
}
