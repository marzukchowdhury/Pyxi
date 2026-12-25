// A finished job's notice, the parts that are words: when its detail only repeats its headline,
// when it is a worked answer that needs a proper home (a headline, a breakdown, things to check),
// and what that home shows. No drawing here, so it can be tested.
// (Nothing is imported here: the tests load it without the app around it.)

/** What a finished job's notice carries (a toast in overlay/store.ts). */
export interface Notice {
  job_id: string;
  agent: string;
  ok: boolean;
  title: string;
  body: string;
  link?: string | null;
  files: string[];
  changes: string[];
  notes: string[];
  actions: string[];
}

const plain = (s: string) => s.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim();

/** Does `detail` say nothing its `headline` has not already said? Live, a finished notice showed
 * the same sentence twice, as its headline and as its detail. */
export function repeats(headline: string, detail: string): boolean {
  const [h, d] = [plain(headline), plain(detail)];
  if (!d) return true;
  if (!h) return false;
  return h === d || h.startsWith(d) || (d.startsWith(h) && d.length - h.length <= 3);
}

/** The detail to draw under a headline: nothing when it only repeats it; else without a first
 * sentence that is the headline again. */
export function detailOf(headline: string, detail: string): string {
  const text = (detail ?? "").trim();
  if (repeats(headline, text)) return "";
  const first = text.match(/^[^.!?]+[.!?]+\s+/);
  return first && repeats(headline, first[0]) ? text.slice(first[0].length).trim() : text;
}

/** Notices that are a worked answer wherever they come from: Ledger's reading of a sheet, a bill
 * split between people. */
const WORKED_IDS = new Set(["sheet-answer", "split-bill"]);

/**
 * Is this notice more than a sentence: a worked answer with a breakdown, which gets the result
 * sheet (ResultSheet.tsx) instead of the notch's one-line card? Only when the sheet can do all
 * the notice needs: nothing to open but a link, no file, nothing to mend.
 */
export function isWorked(n: Notice): boolean {
  if (!n.ok || n.files.length > 0 || n.actions.length > 0) return false;
  return n.changes.length >= 2 && (WORKED_IDS.has(n.job_id) || n.changes.length >= 3);
}

const sentences = (text: string) => (text.match(/[^.!?]+(?:[.!?]+(?=\s|$)|$)/g) ?? []).map((s) => s.trim()).filter(Boolean);

/** The things to check, one a line: the notice's own notes; or, when it has none and its detail
 * is several sentences (a sheet's cautions arrive joined into one string), those sentences.
 * Each once, the headline's repeat left out. */
export function checklist(n: Pick<Notice, "title" | "body" | "notes">): string[] {
  const out: string[] = [];
  const add = (line: string) => {
    const text = line.trim();
    if (text && !repeats(n.title, text) && !out.some((o) => plain(o) === plain(text))) out.push(text);
  };
  const own = n.notes.filter((x) => x.trim());
  const said = sentences(detailOf(n.title, n.body));
  (own.length ? own : said.length >= 2 ? said : []).forEach(add);
  return out.slice(0, 6);
}

/** The line under the headline: the detail, without what is already shown as things to check. */
export function summaryOf(n: Pick<Notice, "title" | "body" | "notes">): string {
  let text = detailOf(n.title, n.body);
  if (!n.notes.some((x) => x.trim())) return sentences(text).length >= 2 ? "" : text;
  for (const note of n.notes) {
    const at = text.indexOf(note.trim());
    if (note.trim() && at >= 0) text = (text.slice(0, at) + text.slice(at + note.trim().length)).replace(/\s{2,}/g, " ").trim();
  }
  return text;
}

/** How long a finished job's pill stays when nothing else is showing its result. */
const DONE_S = 12;

interface StripJob {
  id: string;
  role: string;
  status: string;
  created_at: number;
  ended_at?: number | null;
}

/**
 * The jobs the strip beside the notch shows (Team.tsx): what is running or waiting, and what
 * has just finished and is not being shown anywhere else (`shownElsewhere`: the jobs whose
 * result the notch or the result sheet has up). Live, a finished job was on screen twice, as
 * the notch's result and as a chip in the corner. Four at most, the newest last.
 */
export function stripJobs<T extends StripJob>(jobs: T[], now: number, shownElsewhere: Set<string>): T[] {
  return jobs
    .filter((j) => j.role !== "model")
    .filter((j) => {
      if (j.status === "running" || j.status === "queued") return true;
      return !shownElsewhere.has(j.id) && now - (j.ended_at ?? j.created_at ?? 0) < DONE_S;
    })
    .slice(-4);
}

/** Is anything on this screen that Clear would take away (ClearChip.tsx)? A mark counts until
 * its time runs out. */
export function somethingDrawn(s: { annotations: { bornAt: number; ttl_s: number }[]; notes: unknown; sketch: unknown; answerCard: unknown; places: unknown; products?: unknown; quiz?: unknown; worked: unknown; scene: unknown; object: unknown; pins: unknown[] }, now: number): boolean {
  return s.annotations.some((a) => now - a.bornAt < a.ttl_s * 1000) || !!s.notes || !!s.sketch || !!s.answerCard || !!s.places || !!s.products || !!s.quiz || !!s.worked || !!s.scene || !!s.object || s.pins.length > 0;
}

/** A task's name on the job strip: its first line, short. A long string (live, a paragraph of
 * instruction) never sets the strip's size: it is cut on a word, with an ellipsis. */
export function shortTask(task: string, limit = 64): string {
  const line = (task ?? "").split("\n").map((l) => l.trim()).find(Boolean) ?? "";
  if (line.length <= limit) return line;
  const cut = line.slice(0, limit);
  const at = cut.lastIndexOf(" ");
  return `${(at > limit * 0.6 ? cut.slice(0, at) : cut).replace(/[\s,;:.]+$/, "")}…`;
}
