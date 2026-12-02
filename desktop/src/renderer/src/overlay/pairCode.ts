// The pairing code on Pyxi's own card, while Pyxi's browser add-on is being added
// (overlay/PairCodeCard.tsx; pyxi/companion/browsersetup.py). Live, the walk-through pointed at the
// add-on's code box and the person had to go and find a code in Settings. Now the code is on
// screen from the moment the install starts, until the browser connects or the code runs out.

export interface PairCodeView {
  code: string;
  /** When it stops working, on the overlay's own clock (performance.now()). */
  until: number;
}

/** What a "browser" event from the brain says about the code. */
export interface PairNews {
  connected: boolean;
  code?: string;
  expires_in?: number;
  /** Put the code on Pyxi's card: a setup they started is under way. */
  card?: boolean;
}

/** The card after a "browser" event. A browser connecting takes it away. So does a newer code
 * that is not for the card (Settings made one: the old code no longer works). Any other news
 * leaves it up until its time is over, also when the walk-through has ended: the code is
 * still good, and still theirs to paste. */
export function pairCodeAfter(was: PairCodeView | null, e: PairNews, now: number): PairCodeView | null {
  if (e.connected) return null;
  if (e.code) return e.card ? { code: e.code, until: now + Math.max(0, e.expires_in ?? 300) * 1000 } : null;
  return was && now < was.until ? was : null;
}

/** Whole minutes left, said in words ("4 minutes", "1 minute", "less than a minute"). */
export function timeLeft(view: PairCodeView, now: number): string {
  const minutes = Math.floor((view.until - now) / 60000);
  return minutes >= 2 ? `${minutes} minutes` : minutes === 1 ? "1 minute" : "less than a minute";
}
