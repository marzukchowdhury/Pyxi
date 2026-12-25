// Approval and question toasts from teammates: "Can Scout click Submit?" right on screen.
// Each is a card in Pyxi's own look (cards.css): the tab says who is asking and for what, the
// headline is the one thing they would do, and the answer that lets it happen is the one
// filled button.
import { useState } from "react";
import { AddressCheck } from "./AddressCheck";
import { askWords } from "./askWords";
import { CardTab } from "./cardKit";
import { FormAsk } from "./FormAsk";
import { Interactive } from "./Interactive";
import type { RepairPlan } from "../shared/protocol";
import { trusted } from "../shared/trusted";
import { planLines } from "./pcCheckText";
import { useOverlay } from "./store";

export function Requests() {
  const requests = useOverlay((s) => s.requests);
  const answer = useOverlay((s) => s.answer);
  if (!requests.length) return null;
  return (
    <div className="requests">
      {requests.map((r) => (
        <Interactive key={r.request_id} className={`pc-card pc-request ${r.kind === "address" ? "request address" : r.fields ? "request form" : "request"}`}>
          {r.kind === "address" ? (
            <AddressCheck id={r.request_id} items={r.addresses ?? []} voice={!!r.voice} onAnswer={answer} />
          ) : r.fields ? (
            <FormAsk id={r.request_id} agent={r.agent} question={r.question ?? ""} fields={r.fields} style={r.style} onAnswer={answer} />
          ) : r.kind === "confirm" ? (
            <>
              <CardTab label={`${r.agent} needs your OK`} />
              {r.plan ? <Repair action={r.action ?? ""} plan={r.plan} /> : <AskWords action={r.action ?? ""} reason={r.reason ?? ""} />}
              <div className="req-buttons">
                <button className="yes" onClick={trusted(() => answer(r.request_id, true))}>Allow</button>
                {r.always && <button onClick={trusted(() => answer(r.request_id, "always"))}>{r.always}</button>}
                <button onClick={trusted(() => answer(r.request_id, false))}>Don't</button>
              </div>
            </>
          ) : r.handover ? (
            <>
              <CardTab label="Your turn" />
              <div className="req-action">{r.question}</div>
              <div className="req-reason">{r.agent} has the browser window open for you and will read the confirmation once you're done.</div>
              <div className="req-buttons">
                <button className="yes" onClick={trusted(() => answer(r.request_id, "done"))}>Done</button>
                <button onClick={trusted(() => answer(r.request_id, null))}>Cancel</button>
              </div>
            </>
          ) : (
            <Ask id={r.request_id} agent={r.agent} question={r.question ?? ""} secret={!!r.secret} onAnswer={answer} />
          )}
        </Interactive>
      ))}
    </div>
  );
}

function AskWords({ action, reason }: { action: string; reason: string }) {
  const { head, detail } = askWords(action);
  return (
    <>
      <div className="req-action">{head}</div>
      {detail && <div className="req-detail">{detail}</div>}
      {reason && <div className="req-reason">{reason}</div>}
    </>
  );
}

/** A repair, laid out before it is allowed: how it stands, what is done, the cost, the way back. */
function Repair({ action, plan }: { action: string; plan: RepairPlan }) {
  return (
    <>
      <div className="req-action">{action}</div>
      <dl className="req-plan">
        {planLines(plan).map(([name, words]) => <div key={name}><dt>{name}</dt><dd>{words}</dd></div>)}
      </dl>
      <div className="req-after">Pyxi looks again afterwards and tells you if it helped.</div>
    </>
  );
}

function Ask({ id, agent, question, secret, onAnswer }: { id: string; agent: string; question: string; secret: boolean; onAnswer: (id: string, v: unknown) => void }) {
  const [text, setText] = useState("");
  return (
    <>
      <CardTab label={secret ? `${agent} needs a password` : `${agent} has a question`} />
      <div className="req-action">{question}</div>
      {secret && <div className="req-reason">It goes straight to {agent} on this PC. Pyxi's model never sees it, and it isn't saved.</div>}
      <form className="req-buttons" onSubmit={(e) => { e.preventDefault(); if (!e.nativeEvent.isTrusted) return; onAnswer(id, text); setText(""); }}>
        <input
          autoFocus
          type={secret ? "password" : "text"}
          autoComplete={secret ? "off" : undefined}
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder={secret ? "Password" : "Your answer"}
          aria-label={secret ? "Password" : "Your answer"}
        />
        <button className="yes" type="submit">Send</button>
        <button type="button" onClick={() => onAnswer(id, null)}>Skip</button>
      </form>
    </>
  );
}
