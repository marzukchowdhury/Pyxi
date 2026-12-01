// One press, one tab. A link asked for again within a few seconds of the same link is the same
// ask: a second press while the browser was still coming up, a key held down on the button, the
// same card drawn in two windows, or the brain opening the address the card's button just did.
// (Live, one press on an answer card's button left four or five tabs of the same page.)
// (Nothing is imported here: the tests load it without the app around it.)

/** How long the same address counts as the same ask. */
export const SAME_ASK_MS = 5000;
const KEPT = 50;

/** Says whether an address may be opened now. Every way the app opens a link asks it first. */
export class OpenOnce {
  private readonly last = new Map<string, number>();

  constructor(private readonly within: number = SAME_ASK_MS) {}

  /** True the first time; false for the same address again inside the window. */
  allow(url: string, now: number = Date.now()): boolean {
    const before = this.last.get(url);
    if (before !== undefined && now - before >= 0 && now - before < this.within) return false;
    // (A refused ask does not push the window out: a press every few seconds still opens.)
    this.last.delete(url);
    this.last.set(url, now);
    if (this.last.size > KEPT) {
      const oldest = this.last.keys().next().value;
      if (oldest !== undefined) this.last.delete(oldest);
    }
    return true;
  }
}
