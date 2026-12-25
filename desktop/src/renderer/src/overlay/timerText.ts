/** A timer or reminder that is running: what it is for, and how long is left. It is waiting,
 * not work: "Pyxi starting" for two minutes said neither what it was nor when it would ring. */
import type { Job } from "../shared/protocol";

export interface Running {
  name: string;
  /** When it rings, in seconds since 1970. */
  due: number;
}

export function timerOf(job: Pick<Job, "role" | "status" | "data">): Running | null {
  if (job.role !== "reminder" || job.status !== "running") return null;
  const d = job.data as { due?: unknown; label?: unknown } | null;
  if (typeof d?.due !== "number") return null;
  const label = typeof d.label === "string" ? d.label.trim() : "";
  return { name: label ? label[0].toUpperCase() + label.slice(1) : "Timer", due: d.due };
}

/** 95 -> "1:35", 3725 -> "1:02:05". Never below zero: it rings a moment after. */
export function countdown(due: number, now: number): string {
  const left = Math.max(0, Math.ceil(due - now));
  const two = (n: number) => String(n).padStart(2, "0");
  const [h, m, s] = [Math.floor(left / 3600), Math.floor(left / 60) % 60, left % 60];
  return h ? `${h}:${two(m)}:${two(s)}` : `${m}:${two(s)}`;
}

/** "Rings at 8:09 PM". */
export function ringsAt(due: number): string {
  return `Rings at ${new Date(due * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}`;
}
