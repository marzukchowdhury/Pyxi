// The book card (BookLadder.tsx), the parts that are words.
import type { BookFound, BookRung } from "../shared/protocol";
import { webLink } from "./answerCardText";

/** Where it is sold and what comes with it: "AbeBooks, with postage. International edition". */
export function rungLine(r: Pick<BookRung, "store" | "ship" | "note">): string {
  const where = [r.store, r.ship].filter(Boolean).join(", ");
  const note = r.note?.trim();
  return note ? `${where}. ${note[0]!.toUpperCase()}${note.slice(1)}` : where;
}

/** At most four, each with a price and a real web address. */
export function tidyRungs(book: BookFound): BookRung[] {
  return (Array.isArray(book.rungs) ? book.rungs : []).filter((r) => r && r.label?.trim() && r.price?.trim() && webLink(r.url)).slice(0, 4);
}
