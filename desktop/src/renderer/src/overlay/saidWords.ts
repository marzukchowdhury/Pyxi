// Which words of the line being spoken have been said so far, so the caption can light them
// one by one. Nothing here knows the real timing of each word (the voice gives only the
// line's length): a word is given time for its letters, and a little more after a comma or
// a full stop, where the voice breathes. Close enough to read along with; no drawing here,
// so it can be tested.

/** The line as words and the spaces between them, in order. */
export function wordsOf(text: string): string[] {
  return text.split(/(\s+)/).filter((part) => part !== "");
}

const weight = (word: string): number =>
  /^\s+$/.test(word) ? 0 : word.length + (/[.!?…]["')\]]?$/.test(word) ? 5 : /[,;:—-]["')\]]?$/.test(word) ? 2.5 : 0) + 1;

/** How many of `wordsOf(text)` have started by `elapsedMs` into a line `totalMs` long. Before
 * the line starts none have; from its end (or with no length known) all have. */
export function saidCount(text: string, totalMs: number, elapsedMs: number): number {
  const parts = wordsOf(text);
  if (!(totalMs > 0) || elapsedMs >= totalMs) return parts.length;
  if (elapsedMs < 0) return 0;
  const weights = parts.map(weight);
  const all = weights.reduce((a, b) => a + b, 0) || 1;
  let before = 0;
  let said = 0;
  for (let i = 0; i < parts.length; i++) {
    // a word counts from the moment it starts; the space after it comes along with it
    if ((before / all) * totalMs <= elapsedMs) said = i + 1;
    else break;
    before += weights[i];
  }
  return said;
}
