// The words of Chat's Recent list (Recent.tsx).
import type { RecentItem } from "../shared/protocol";

const BADGE: Record<RecentItem["kind"], string> = { booking: "BOOK", dining: "EAT", places: "MAP", products: "SHOP", answer: "INFO", written: "TEXT", quiz: "QUIZ", file: "FILE", link: "LINK" };
export function badgeOf(kind: RecentItem["kind"]): string {
  return BADGE[kind] ?? "CARD";
}

/** "3 cards, 1 file". */
export function barLabel(items: RecentItem[]): string {
  const files = items.filter((i) => i.kind === "file" || i.kind === "link").length;
  const cards = items.length - files;
  const say = (n: number, one: string) => (n ? `${n} ${one}${n === 1 ? "" : "s"}` : "");
  return [say(cards, "card"), say(files, "file")].filter(Boolean).join(", ");
}
