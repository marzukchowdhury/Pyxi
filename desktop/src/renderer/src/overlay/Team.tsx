/**
 * The job strip: background work, in one place. A job (a teammate, a booking, an errand) is a
 * small pill beside the notch from the moment it starts, with what it is doing right now; when
 * it finishes, its result drops from the notch right there (Notch.tsx), and the pill steps
 * aside, so the same job is never shown on two surfaces. Click a pill to watch it live (the
 * teammate's browser, frame by frame), read what it found, or stop it: Stop is also on the pill
 * itself. Nothing here ever needs the mouse to keep working.
 *
 * It used to be a card in the top-right corner, which covered the browser's own tabs and
 * toolbar and showed a finished job a second time under the notch's result.
 */
import { useEffect, useState } from "react";
import { bridge } from "../shared/bridge";
import { Stop } from "../shared/icons";
import { brain } from "../shared/socket";
import { trusted } from "../shared/trusted";
import { Interactive } from "./Interactive";
import { useNotchEdges } from "./notchEdges";
import { shortTask, stripJobs } from "./resultText";
import { type PlanStep, progress } from "./jobPlan";
import { useOverlay } from "./store";
import { countdown, ringsAt, timerOf } from "./timerText";

export function Team() {
  const jobs = useOverlay((s) => s.jobs);
  const status = useOverlay((s) => s.jobStatus);
  const frames = useOverlay((s) => s.jobFrames);
  const plans = useOverlay((s) => s.jobPlans);
  const results = useOverlay((s) => [...s.toasts.map((t) => t.job_id), s.worked?.job_id ?? ""].join("|"));
  // A question or a result hangs from the notch, wider than it: the plan steps aside, or it
  // covers the end of every line of the card (live, 25 December: the form's "shall I send it?").
  const cardUp = useOverlay((s) => s.requests.length > 0 || s.toasts.length > 0);
  const edges = useNotchEdges();
  // The clock is read at each draw: one kept from the last tick is up to a second old, and a new
  // one-minute timer began at 1:01.
  const [, tick] = useState(0);
  const now = Date.now() / 1000;
  const [open, setOpen] = useState<string | null>(null);
  useEffect(() => {
    const t = setInterval(() => tick((n) => n + 1), 1000);
    return () => clearInterval(t);
  }, []);

  const visible = stripJobs(Object.values(jobs), now, new Set(results.split("|").filter(Boolean)));
  if (!visible.length) return null;
  const shown = open ? visible.find((j) => j.id === open) : undefined;
  const stop = (id: string) => brain.send({ type: "job_control", job_id: id, action: "stop" });
  const left = Math.min(edges.right + 10, innerWidth - 150);

  return (
    <Interactive className="job-strip" style={{ left, maxWidth: innerWidth - left - 8 }}>
      <div className="job-pills" role="list" aria-label="Background tasks">
        {visible.map((j) => {
          const live = j.status === "running" || j.status === "queued";
          const doing = live ? (status[j.id] ?? (j.steps ? `step ${j.steps}` : "starting")) : j.status === "done" ? "done" : j.status;
          const timer = timerOf(j);
          const tally = live ? progress(plans[j.id]) : "";
          return (
            <span key={j.id} role="listitem" className={`job-pill ${live ? "working" : j.status} ${open === j.id ? "open" : ""}`}>
              <button className="job-pill-main" aria-expanded={open === j.id} title={shortTask(chipTitle(j.task), 120)} onClick={() => setOpen(open === j.id ? null : j.id)}>
                <i className="job-dot" aria-hidden="true" />
                <b>{timer?.name ?? j.agent_name}</b>
                {tally && <em className="job-tally">{tally}</em>}
                <span>{timer ? countdown(timer.due, now) : doing}</span>
              </button>
              {live && (
                <button className="job-stop" title={`Stop ${timer?.name ?? j.agent_name}`} aria-label={`Stop ${timer?.name ?? j.agent_name}`} onClick={trusted(() => stop(j.id))}>
                  <Stop width={13} height={13} />
                </button>
              )}
            </span>
          );
        })}
      </div>
      {!shown && !cardUp && (() => {
        const working = visible.filter((j) => (j.status === "running" || j.status === "queued") && plans[j.id]?.length);
        const newest = working[working.length - 1];
        return newest ? <PlanList steps={plans[newest.id]} label={`${newest.agent_name}'s plan`} /> : null;
      })()}
      {shown && (
        <div className={`pc-card job-card ${shown.status}`}>
          <div className="job-title">{shortTask(chipTitle(shown.task))}</div>
          <div className="job-doing">
            {timerOf(shown) ? `${countdown(timerOf(shown)!.due, now)} left` : shown.status === "running" || shown.status === "queued"
              ? (status[shown.id] ?? (shown.steps ? `Step ${shown.steps}` : "Starting"))
              : shown.status === "done" ? "Finished" : shown.status === "failed" ? "Could not finish" : "Stopped"}
          </div>
          {plans[shown.id]?.length ? <PlanList steps={plans[shown.id]} label={`${shown.agent_name}'s plan`} inCard /> : null}
          {shown.status === "done" && card(shown.data) ? (
            <SpecialistCard card={card(shown.data)!} />
          ) : frames[shown.id] ? (
            <img className="job-frame" src={`data:image/jpeg;base64,${frames[shown.id]}`} alt={`What ${shown.agent_name} sees`} />
          ) : (
            <p className="job-words">
              {timerOf(shown) ? ringsAt(timerOf(shown)!.due) : shown.status !== "running" && shown.status !== "queued" && shown.summary
                ? shown.summary
                : `${shown.agent_name} is working without a screen to show.`}
            </p>
          )}
          <div className="job-acts">
            {boardingPass(shown.data) && (
              <button className="pc-btn" onClick={trusted(() => bridge.openExternal(boardingPass(shown.data)!))}>Boarding pass</button>
            )}
            {shown.role === "shopping" && bestLink(shown.data) && (
              <button className="pc-btn" onClick={trusted(() => bridge.openExternal(bestLink(shown.data)!.url))}>Open {bestLink(shown.data)!.store}</button>
            )}
            {(shown.status === "running" || shown.status === "queued") && (
              <button className="pc-btn job-stop-big" onClick={trusted(() => stop(shown.id))}>Stop</button>
            )}
          </div>
        </div>
      )}
    </Interactive>
  );
}

/** The chip's headline: "Booking a dental cleaning", "Filling job application at Northwind",
 * "Checking in Skyward Air SK 482", "Explaining your Maplewave bill". */
function chipTitle(task: string): string {
  const line = task.split("\n").find((l) => /^(Book|Fill|Check in): /.test(l)) ?? task.split("\n")[0];
  return line
    .replace(/^Book: /, "Booking ")
    .replace(/^Fill: /, "Filling ")
    .replace(/^Check in: /, "Checking in ");
}

/** A finished check-in's boarding pass page. */
function boardingPass(data: unknown): string | null {
  const url = (data as { boarding_pass?: unknown } | null)?.boarding_pass;
  return typeof url === "string" && /^https?:\/\//.test(url) ? url : null;
}

/** A finished price check's cheaper store, for the "Open Best Buy" link. */
function bestLink(data: unknown): { url: string; store: string } | null {
  const best = (data as { best?: { url?: string; store?: string } } | null)?.best;
  return best?.url ? { url: best.url, store: best.store ?? "the store" } : null;
}

type Card = { title: string; sections: { heading: string; lines: string[] }[] };

/** A specialist's detail card (an itinerary day by day, ...), from job.data.card. */
function card(data: unknown): Card | null {
  const c = (data as { card?: Card } | null)?.card;
  return c && Array.isArray(c.sections) && c.sections.length ? c : null;
}

function SpecialistCard({ card }: { card: Card }) {
  return (
    <div className="tray-card">
      <b>{card.title}</b>
      {card.sections.slice(0, 12).map((s) => (
        <section key={s.heading}>
          <h4>{s.heading}</h4>
          <ul>{s.lines.slice(0, 8).map((l) => <li key={l}>{l}</li>)}</ul>
        </section>
      ))}
    </div>
  );
}

/** The plan as a short checklist: done steps ticked, the one in hand marked, the rest plain. */
function PlanList({ steps, label, inCard = false }: { steps: PlanStep[]; label: string; inCard?: boolean }) {
  return (
    <ol className={`job-plan ${inCard ? "in-card" : ""}`} aria-label={label}>
      {steps.map((s, i) => (
        <li key={`${i}-${s.text}`} className={s.status}>
          <i aria-hidden="true">{s.status === "done" ? "\u2713" : s.status === "skipped" ? "\u2013" : ""}</i>
          <span>{s.text}</span>
        </li>
      ))}
    </ol>
  );
}
