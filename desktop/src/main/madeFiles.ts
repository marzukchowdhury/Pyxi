// Every document Pyxi has made, for the panel's Files tab: newest first, only files still on
// the PC. Taken from three places: the list the brain keeps of what it made (made.json, which
// also covers files saved beside their originals), Documents\Pyxi, and the "for you" folder of
// teammates' results. Programs and scripts are never listed (they are never opened either).
import { readdirSync, readFileSync, statSync } from "node:fs";
import { basename, dirname, join, resolve } from "node:path";

export interface MadeFile {
  path: string;
  name: string;
  folder: string;
  folderName: string;
  size: number;
  modified: number; // ms since 1970
}

const RUNNABLE = /\.(exe|com|bat|cmd|scr|pif|cpl|msi|msp|msc|ps1|psm1|vbs|vbe|js|jse|wsf|wsh|hta|lnk|url|reg|jar|appx|appref-ms|application|gadget|scf|inf|chm|dll|sys)$/i;
const HIDDEN = /^(~\$|\.|desktop\.ini$|thumbs\.db$)/i; // Office's lock files, system files
const MAX = 400;

/** Files under ``dir``, a few folders deep at most. */
function walk(dir: string, depth: number, out: string[]): void {
  if (out.length >= MAX * 2) return;
  let entries: import("node:fs").Dirent[];
  try {
    entries = readdirSync(dir, { withFileTypes: true });
  } catch {
    return;
  }
  for (const e of entries) {
    if (HIDDEN.test(e.name)) continue;
    const full = join(dir, e.name);
    if (e.isDirectory()) {
      if (depth > 0) walk(full, depth - 1, out);
    } else if (e.isFile()) out.push(full);
  }
}

/** ``home``: where the brain runs (its paths are from there); ``documents``: Windows' Documents;
 * ``data``: where it keeps its lists. */
export function madeFiles(home: string, documents: string, data = join(home, ".pyxi")): MadeFile[] {
  const found: string[] = [];
  try {
    const list = JSON.parse(readFileSync(join(data, "made.json"), "utf-8"));
    if (Array.isArray(list)) for (const p of list) if (typeof p === "string" && p) found.push(resolve(home, p));
  } catch {
    // nothing made yet
  }
  walk(join(documents, "Pyxi"), 3, found);
  walk(join(data, "outputs", "for you"), 3, found);
  const seen = new Set<string>();
  const files: MadeFile[] = [];
  for (const path of found) {
    const key = path.toLowerCase();
    if (seen.has(key) || RUNNABLE.test(path) || HIDDEN.test(basename(path))) continue;
    seen.add(key);
    try {
      const st = statSync(path);
      if (!st.isFile()) continue;
      const folder = dirname(path);
      files.push({ path, name: basename(path), folder, folderName: basename(folder) || folder, size: st.size, modified: st.mtimeMs });
    } catch {
      // moved or deleted since: not listed
    }
  }
  return files.sort((a, b) => b.modified - a.modified).slice(0, MAX);
}
