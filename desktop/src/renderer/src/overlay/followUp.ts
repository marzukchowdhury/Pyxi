// Keep listening (Voice settings): after Pyxi answers a spoken question out loud, the
// microphone opens once more for a few seconds, so a conversation needs no key press between
// questions. Nobody speaking closes it without a sound, and nothing is sent.

/** How long the reopened microphone waits for the first word. */
export const FOLLOW_UP_WAIT_MS = 6000;
/** In a hands-free session: two minutes with nobody speaking ends it. */
export const HANDS_FREE_WAIT_MS = 120_000;

export type FollowUpCheck = {
  /** The setting is on. */
  keepListening: boolean;
  /** The question that was just answered was spoken (not typed or clicked). */
  askedByVoice: boolean;
  /** Pyxi answered out loud this turn. */
  answeredAloud: boolean;
  state: string;
  voiceBusy: boolean;
  /** The microphone is already in use (a question, a dictation). */
  micBusy: boolean;
  connected: boolean;
  paused: boolean;
  /** A hands-free session is on: open again after every turn, spoken, typed or none. */
  handsFree?: boolean;
};

/** Open the microphone again now? Only once Pyxi is quiet and idle, and never over anything. */
export function listenAgain(c: FollowUpCheck): boolean {
  return (
    (c.handsFree || (c.keepListening && c.askedByVoice && c.answeredAloud)) &&
    c.state === "idle" &&
    !c.voiceBusy &&
    !c.micBusy &&
    c.connected &&
    !c.paused
  );
}

/** What a follow-up recording is worth sending: only one with speech in it. */
export function worthSending(spoke: boolean, ms: number): boolean {
  return spoke && ms > 400;
}
