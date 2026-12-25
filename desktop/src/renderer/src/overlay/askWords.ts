/**
 * What an Allow card says, split so it can be taken in at a glance: one short headline, and the
 * rest under it in ordinary text. Live, 24 December: a whole job ("Use your mouse and keyboard
 * to: Open Windows Settings (Start menu, then...") stood on the card as twelve bold lines.
 * Nothing is left out: whatever is not in the headline is in the detail.
 */
const LONG = 96;

export function askWords(action: string): { head: string; detail: string } {
  const text = action.trim();
  if (text.length <= LONG) return { head: text, detail: "" };
  const lead = /^([^:\n]{8,70}):\s+(.+)$/s.exec(text);
  if (lead) return { head: `${lead[1].replace(/\s+to$/i, "")}?`, detail: upper(lead[2]) };
  const first = /^(.{12,96}?[.?!])\s+(.+)$/s.exec(text);
  if (first) return { head: first[1], detail: first[2] };
  return { head: `${text.slice(0, LONG).replace(/\s+\S*$/, "")}\u2026`, detail: text };
}

const upper = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);
