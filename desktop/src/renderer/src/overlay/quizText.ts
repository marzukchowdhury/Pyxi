// The quiz card's words (QuizCard.tsx).
import type { QuizCard } from "../shared/protocol";

export const LETTERS = "ABCDEFGH";

/** What each dot of the progress row is. */
export function dots(card: Pick<QuizCard, "marks" | "total" | "n" | "state">): ("right" | "wrong" | "now" | "todo")[] {
  return Array.from({ length: card.total }, (_, i) => {
    if (i < card.marks.length) return card.marks[i] ? "right" : "wrong";
    return i === card.n - 1 && card.state !== "done" ? "now" : "todo";
  });
}

/** How a choice looks: plain until the question is marked, then the right one stands out, a wrong
 * pick is crossed and the rest step back. */
export function tileTone(card: Pick<QuizCard, "state" | "answer" | "picked">, i: number): "" | "right" | "wrong" | "rest" {
  if (card.state !== "marked") return "";
  if (i === card.answer) return "right";
  return i === card.picked ? "wrong" : "rest";
}

export function markLine(card: Pick<QuizCard, "marks">): string {
  return card.marks.at(-1) ? "That's right" : "Not quite";
}

export function endLine(card: Pick<QuizCard, "right" | "total">): string {
  const share = card.total ? card.right / card.total : 0;
  if (share === 1) return "Every one right. You know this.";
  if (share >= 0.7) return "Good work. A few left to go over.";
  if (share >= 0.4) return "Getting there. Go again on the ones you missed.";
  return "A good one to practise. Go again on the ones you missed.";
}

/** Long choices sit one under another; short ones two by two. */
export function wide(choices: string[]): boolean {
  return choices.some((c) => c.length > 38);
}

export function saveLabel(card: Pick<QuizCard, "saving" | "files">, form: "slides" | "word"): string {
  const name = form === "slides" ? "slides" : "Word";
  if (card.saving === form) return "Saving";
  return card.files[form] ? `Open ${name}` : `Save as ${name}`;
}
