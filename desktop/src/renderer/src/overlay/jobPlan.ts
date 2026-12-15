/** A teammate's plan, as Otto sends it in a job_event "plan" ({steps: [{text, status}]}). */
export type PlanStep = { text: string; status: "pending" | "in_progress" | "done" | "skipped" };

const STATUSES = new Set(["pending", "in_progress", "done", "skipped"]);

/** A plan from the wire, kept only where it has the expected shape (at most 8 steps). */
export function planSteps(raw: unknown[]): PlanStep[] {
  return raw
    .filter((x): x is { text?: unknown; status?: unknown } => typeof x === "object" && x !== null)
    .map((x) => ({
      text: String(x.text ?? "").trim(),
      status: (STATUSES.has(String(x.status)) ? x.status : "pending") as PlanStep["status"],
    }))
    .filter((x) => x.text)
    .slice(0, 8);
}

/** "2/5": the plan's steps done (or skipped) of all of them. Empty with no plan. */
export function progress(steps: PlanStep[] | undefined): string {
  if (!steps?.length) return "";
  const done = steps.filter((s) => s.status === "done" || s.status === "skipped").length;
  return `${done}/${steps.length}`;
}
