/**
 * What the plan includes, said quietly where it matters (shared/features.ts has the words):
 *
 * - PlanNote: one slim line in an area about its own feature ("Part of Pro and Max. 15 lines to
 *   try"), with a lamp that dims as the taste is used and a small way to the plans;
 * - TasteLamps: a row of lamps, one for each taste, hung where the panel opens: lit while
 *   unused, dimmer as it is used, out when spent. Pressing one turns to its area. It says
 *   nothing and never moves: it is there to be noticed, not to ask;
 * - PlanIncludes: in Settings, what this plan has and what Pro adds.
 *
 * Someone on Pro or Max, on an invite code, or whose server says nothing about features sees
 * none of the first two, and one plain line of the third.
 */
import { useEffect, useState } from "react";
import { showPlans, useAccount } from "../shared/account";
import { accessOf, FEATURE_AREA, IN_EVERY_PLAN, lamps, planNote, PRO_ADDS, standingOf, tasteLine, tasting } from "../shared/features";
import type { FeatureId } from "../shared/protocol";
import "./plans.css";
import { usePanel } from "./store";

/** Open the plans: Settings, with the plan picker out (for someone already paying, their plan
 * and its Change plan button are what is there). */
export function toPlans(): void {
  showPlans();
  usePanel.setState({ goTo: "settings", settingsSection: "account" });
}

/** A clock for words that count hours down: once a minute is plenty. */
function useMinute(on: boolean): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!on) return undefined;
    const id = window.setInterval(() => setNow(Date.now()), 60_000);
    return () => window.clearInterval(id);
  }, [on]);
  return now;
}

/** The lamp: how bright says how much of the taste is left. */
export function Lamp({ share, small = false }: { share: number; small?: boolean }) {
  const state = share <= 0 ? "out" : share >= 1 ? "lit" : "used";
  return <i className={`tn-lamp ${state} ${small ? "small" : ""}`} style={{ ["--left" as string]: share.toFixed(3) }} aria-hidden="true" />;
}

/** What is left, as marks to count: one for each line, build or run (hours get the lamp alone). */
function Ticks({ left, of }: { left: number; of: number }) {
  if (of > 15 || of < 1) return null;
  return (
    <span className="tn-ticks" aria-hidden="true">
      {Array.from({ length: of }, (_, i) => <i key={i} className={i < left ? "on" : ""} />)}
    </span>
  );
}

export function PlanNote({ feature, children }: { feature: FeatureId; children?: React.ReactNode }) {
  const account = useAccount((s) => s.account);
  const access = accessOf(account, feature);
  const now = useMinute(access.access === "taste" && access.unit === "hours" && !!access.ends_at);
  const note = planNote(account, feature, now);
  if (!note) return null;
  return (
    <div className={`tn-note ${note.standing}`} role="note">
      <Lamp share={note.share} />
      <div className="tn-words">
        <b>{note.head}</b>
        <span>{note.line}{note.standing === "taste" && access.access === "taste" && access.unit !== "hours" && <Ticks left={access.left} of={access.of} />}</span>
        {children && <small>{children}</small>}
      </div>
      <button type="button" className={note.standing === "spent" ? "tn-go primary" : "tn-go"} onClick={toPlans}>See plans</button>
    </div>
  );
}

/** The small word beside something that is part of Pro and Max ("Pro"). Nothing for people who
 * are not shown plans. */
export function ProMark({ feature }: { feature: FeatureId }) {
  const account = useAccount((s) => s.account);
  if (!tasting(account) || standingOf(accessOf(account, feature)) === "open") return null;
  return <em className="tn-mark" title="Part of Pro and Max">Pro</em>;
}

export function TasteLamps({ onGo }: { onGo?: (area: string) => void }) {
  const account = useAccount((s) => s.account);
  const row = lamps(account);
  if (!row.length) return null;
  const go = (feature: FeatureId) => (onGo ? onGo(FEATURE_AREA[feature]) : usePanel.setState({ goTo: FEATURE_AREA[feature] }));
  return (
    <div className="tn-lamps" role="group" aria-label="What there is to try on your plan">
      {row.map((l, i) => (
        <button key={l.feature} type="button" className={`tn-hang ${l.state}`} style={{ ["--cord" as string]: `${7 + ((i * 5) % 9)}px` }} title={l.words} aria-label={l.words} onClick={() => go(l.feature)}>
          <Lamp share={l.share} small />
        </button>
      ))}
    </div>
  );
}

/** Settings, Account: what this plan has, and what Pro adds. */
export function PlanIncludes() {
  const account = useAccount((s) => s.account);
  if (!account?.signed_in) return null;
  const paidAll = (account.plan === "pro" || account.plan === "max") && (account.status === "active" || account.status === "past_due");
  if (paidAll)
    return <p className="tn-has">{account.plan === "max" ? "Max" : "Pro"} includes all of Pyxi: Google's voices, 3D models built for you, routines, and integrations beyond Google.</p>;
  if (!tasting(account)) return null;
  const name = account.status === "trial" ? "The trial" : "Starter";
  return (
    <div className="tn-includes">
      <div className="tn-col">
        <h5>{name} includes</h5>
        <ul className="tn-have">{IN_EVERY_PLAN.map((line) => <li key={line}>{line}</li>)}</ul>
      </div>
      <div className="tn-col">
        <h5>Pro adds <TasteLamps /></h5>
        <ul className="tn-adds">
          {PRO_ADDS.map((p) => {
            const a = accessOf(account, p.feature);
            const left = tasteLine(p.feature, a);
            return (
              <li key={p.feature}>
                <b>{p.name}</b>
                <span>{left ? `${left} on your plan` : standingOf(a) === "spent" ? "Tried. Yours again on Pro" : p.about}</span>
              </li>
            );
          })}
        </ul>
      </div>
    </div>
  );
}
