/**
 * The tour's first line may name what is under the firefly ("That's Excel under me"). It says
 * so before anybody has signed in, so it works from the front window's title alone, on this PC,
 * and it only ever says the name of a well-known app: never a document, a site, a person or a
 * chat. Anything else (an empty title, a long one, one it does not know) gets the general line.
 * (Nothing is imported here: the tests load it without the app around it.)
 */

/** The apps it will name. A short list on purpose: a name that is not here is never shown. */
const APPS = [
  "Excel", "Word", "PowerPoint", "Outlook", "OneNote", "Microsoft Teams", "Teams", "Notepad", "Paint", "Calculator", "File Explorer", "Photos", "Settings",
  "Google Chrome", "Chrome", "Microsoft Edge", "Edge", "Mozilla Firefox", "Firefox", "Brave", "Opera", "Vivaldi", "Arc",
  "Visual Studio Code", "Visual Studio", "Windows Terminal", "Terminal", "Cursor",
  "Spotify", "Slack", "Discord", "Zoom", "Notion", "Obsidian", "Figma", "Steam", "VLC media player",
  "Adobe Photoshop", "Photoshop", "Adobe Illustrator", "Illustrator", "Adobe Premiere Pro", "Premiere Pro", "Adobe Acrobat", "Acrobat", "Blender",
  "LibreOffice Writer", "LibreOffice Calc", "LibreOffice Impress", "GenOffice",
];
const KNOWN = new Map(APPS.map((a) => [a.toLowerCase(), a]));
/** Shorter, as a person says it. */
const SHORT: Record<string, string> = {
  "Google Chrome": "Chrome", "Microsoft Edge": "Edge", "Mozilla Firefox": "Firefox", "Microsoft Teams": "Teams", "Visual Studio Code": "VS Code",
  "Adobe Photoshop": "Photoshop", "Adobe Illustrator": "Illustrator", "Adobe Premiere Pro": "Premiere Pro", "Adobe Acrobat": "Acrobat", "VLC media player": "VLC",
  "Windows Terminal": "Terminal",
};
/** A window that says it is private is never named, whatever app it is. */
const PRIVATE = /\b(inprivate|incognito|private browsing|private window)\b/i;
/** Marks that do not print: zero-width spaces and joiners, direction marks, soft hyphens (Edge
 * puts one in its own name). */
const UNSEEN = new RegExp("[\\u200b-\\u200f\\u2060\\ufeff\\u00ad]", "g");
const MAX_TITLE = 200;

/** The app's name from a window title ("Q3 budget.xlsx - Excel" gives "Excel"), or "" when
 * there is nothing it is sure is safe to say. */
export function safeTitle(raw: unknown): string {
  if (typeof raw !== "string") return "";
  const title = raw.replace(UNSEEN, "").replace(/\s+/g, " ").trim();
  if (!title || title.length > MAX_TITLE || PRIVATE.test(title)) return "";
  // An app puts its own name last, after a dash, a dot or a bar: only that part is ever used.
  const parts = title.split(/\s+[-–—·|]\s+/);
  const last = parts[parts.length - 1].trim();
  const app = KNOWN.get(last.toLowerCase());
  return app ? SHORT[app] ?? app : "";
}
