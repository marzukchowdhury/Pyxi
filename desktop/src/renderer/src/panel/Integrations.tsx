/**
 * Integrations: the accounts Pyxi can be connected to on this PC, and no others. The list is
 * the brain's own (the `connectors` message): Google always, Discord and LinkedIn only where
 * their set-up is already on this PC. Each card says whether it is connected, gives the same
 * connect and disconnect buttons Settings had (this is where they moved from), and two short
 * lists: what it can read, and what it can do once you press Allow (integrationText.ts).
 *
 * Google and LinkedIn sign in through their own pages in your browser; Pyxi never sees a
 * password. Nothing is ever sent or posted without an approval card.
 */
import { useEffect, useState } from "react";
import { STUCK_MS, STUCK_WORDS } from "../shared/connectWait";
import type { ConnectorStatus } from "../shared/protocol";
import { brain } from "../shared/socket";
import { abilities, markFor } from "./integrationText";
import { useAccount } from "../shared/account";
import { accessOf, mayStartAnother, oneOnlyLine, standingOf, tasting } from "../shared/features";
import { useTastes } from "../shared/tastes";
import { PlanNote, ProMark } from "./PlanNote";
import { usePanel } from "./store";

const SIGN_IN = new Set(["google", "linkedin"]);

export function Integrations() {
  const list = usePanel((s) => s.connectors);
  const message = usePanel((s) => s.connectorMessage);
  const [open, setOpen] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  useEffect(() => brain.send({ type: "connectors" }), []);
  const [stuck, setStuck] = useState(false);
  useEffect(() => {
    setBusy(null);
    setStuck(false);
  }, [list]);
  // The browser never came back: say so, and give the button back.
  useEffect(() => {
    if (!busy) return undefined;
    const id = window.setTimeout(() => {
      setStuck(true);
      setBusy(null);
    }, STUCK_MS);
    return () => window.clearTimeout(id);
  }, [busy]);
  const connect = (id: string) => {
    setStuck(false);
    setBusy(id);
    brain.send({ type: "connect", id });
  };
  const account = useAccount((s) => s.account);
  const tried = useTastes((s) => s.integration);
  if (!list) return <p className="muted">Pyxi is waking up…</p>;
  // Beyond Google is part of Pro and Max: one connection to try, for 48 hours from its first use.
  const planned = tasting(account) && standingOf(accessOf(account, "integrations")) !== "open";
  const beyond = list.some((c) => c.id !== "google");
  const another = mayStartAnother(account, "integrations");
  const on = list.filter((c) => c.connected);
  const off = list.filter((c) => !c.connected);
  const card = (c: ConnectorStatus) => (
    <Service
      key={c.id}
      c={c}
      busy={busy === c.id}
      stuck={stuck}
      open={open === c.id}
      onConnect={() => connect(c.id)}
      onDisconnect={() => brain.send({ type: "disconnect", id: c.id })}
      onSteps={() => setOpen(open === c.id ? null : c.id)}
      planned={planned && c.id !== "google"}
      locked={planned && c.id !== "google" && !c.connected && !another}
    />
  );
  return (
    <div className="integrations">
      <p className="promise"><b>A connected account never sends or posts on its own.</b> Reading is instant. Sending, posting and invites always show you an approval card first.</p>
      {beyond && <PlanNote feature="integrations">{tried?.did.length ? `So far with ${tried.name}: ${tried.did.slice(-2).join(". ")}.` : "Google is in every plan. This is for Discord and LinkedIn."}</PlanNote>}
      <h4 className="grp">Connected <span className="count">{on.length}</span></h4>
      <div className="svcs">
        {on.map(card)}
        {!on.length && <p className="muted">Nothing connected. Pyxi still works with whatever is on your screen.</p>}
      </div>
      {off.length > 0 && (
        <>
          <h4 className="grp">Ready to connect <span className="count">{off.length}</span></h4>
          <div className="svcs">{off.map(card)}</div>
        </>
      )}
      {message && <p className="muted">{message}</p>}
      {stuck && <p className="muted" role="status">{STUCK_WORDS}</p>}
    </div>
  );
}

interface ServiceProps {
  c: ConnectorStatus;
  busy: boolean;
  stuck: boolean;
  open: boolean;
  onConnect: () => void;
  onDisconnect: () => void;
  onSteps: () => void;
  /** Part of Pro and Max, shown to someone on the trial or Starter. */
  planned?: boolean;
  /** Their one connection to try is another one, or its 48 hours are over. */
  locked?: boolean;
}

function Service({ c, busy, stuck, open, onConnect, onDisconnect, onSteps, planned = false, locked = false }: ServiceProps) {
  const can = abilities(c.id, c.name);
  const signIn = SIGN_IN.has(c.id);
  return (
    <section className={`svc ${c.connected ? "on" : ""}`} aria-label={c.name}>
      <div className="svc-top">
        <span className={`svc-mark m-${c.id}`} aria-hidden="true">{markFor(c.id, c.name)}</span>
        <div className="svc-text">
          <b>{c.name}{planned && <ProMark feature="integrations" />}</b>
          <span title={c.detail}>{c.detail}</span>
        </div>
        <span className="svc-state"><i />{c.connected ? "Connected" : "Not connected"}</span>
      </div>
      {can && can.parts.length > 0 && (
        <p className="parts">{can.parts.map((p) => <em key={p}>{p}</em>)}</p>
      )}
      {can && (
        <div className="can">
          <div>
            <h5>Can read</h5>
            <ul>
              {can.read.map((line) => <li key={line}>{line}</li>)}
              {!can.read.length && <li className="none">Nothing</li>}
            </ul>
          </div>
          <div className="do">
            <h5>Can do, after you press Allow</h5>
            <ul>{can.act.map((line) => <li key={line}>{line}</li>)}</ul>
          </div>
        </div>
      )}
      {can && can.own.length > 0 && (
        <p className="svc-own">In your own account, when you ask and with no card: {can.own.map((line) => line[0].toLowerCase() + line.slice(1)).join(", ")}.</p>
      )}
      <div className="svc-actions">
        {c.connected && c.needs && signIn ? (
          <button className="primary" disabled={busy} onClick={onConnect}>{busy ? "Check your browser" : c.needs}</button>
        ) : c.connected ? (
          signIn && <button className="ghost" onClick={onDisconnect}>Disconnect</button>
        ) : signIn && c.detail.startsWith("Ready") ? (
          <button className="primary" disabled={busy || locked} title={locked ? oneOnlyLine("integrations") : undefined} onClick={onConnect}>{busy ? "Check your browser" : stuck ? "Try again" : "Connect"}</button>
        ) : (
          <button className="ghost" aria-expanded={open} onClick={onSteps}>{open ? "Hide" : "Set up"}</button>
        )}
      </div>
      {!c.connected && open && (
        <ol className="conn-steps">{c.setup.map((s) => <li key={s}>{s}</li>)}</ol>
      )}
    </section>
  );
}
