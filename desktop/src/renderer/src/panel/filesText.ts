// Words and grouping for the panel's Files tab (Files.tsx).
import type { MadeFile } from "../shared/bridge";

/** Files whose name or folder has every word typed. */
export function matching(files: MadeFile[], query: string): MadeFile[] {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return files;
  return files.filter((f) => {
    const hay = `${f.name} ${f.folderName}`.toLowerCase();
    return words.every((w) => hay.includes(w));
  });
}

/** "Today", "Yesterday", "This week", "Earlier this month", then "March 2026". */
export function dayGroup(modified: number, now = Date.now()): string {
  const start = new Date(now);
  start.setHours(0, 0, 0, 0);
  const day = 86_400_000;
  const t = start.getTime();
  if (modified >= t) return "Today";
  if (modified >= t - day) return "Yesterday";
  if (modified >= t - 6 * day) return "This week";
  const d = new Date(modified);
  if (d.getFullYear() === start.getFullYear() && d.getMonth() === start.getMonth()) return "Earlier this month";
  return d.toLocaleDateString(undefined, { month: "long", year: "numeric" });
}

/** The files in their groups, keeping the newest-first order. */
export function grouped(files: MadeFile[], now = Date.now()): [string, MadeFile[]][] {
  const out: [string, MadeFile[]][] = [];
  for (const f of files) {
    const g = dayGroup(f.modified, now);
    const last = out[out.length - 1];
    if (last && last[0] === g) last[1].push(f);
    else out.push([g, [f]]);
  }
  return out;
}

/** "3:42 PM" today, "Dec 15" before. */
export function whenText(modified: number, now = Date.now()): string {
  const d = new Date(modified);
  const today = new Date(now);
  if (d.toDateString() === today.toDateString()) return d.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
  return d.toLocaleDateString(undefined, { month: "short", day: "numeric" });
}
