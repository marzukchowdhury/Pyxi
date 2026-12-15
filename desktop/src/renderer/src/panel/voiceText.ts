// What the Voice tab says about getting a voice working. Kept apart from the drawing so every
// line can be tested: nothing here may send someone to a settings file or a command.
import type { VoicePack, VoicePublic } from "../shared/protocol";

export type Engine = VoicePublic["engine"];

// In the order the tab shows them: Google's voices are the ones Pyxi speaks with for anyone
// signed in, on every plan; the voice on this PC is what speaks when they can't be reached.
export const ENGINES: { id: Engine; name: string; blurb: string; site?: string }[] = [
  { id: "gemini", name: "Google Gemini", blurb: "Expressive, acts out the tone of each line. In every plan when you're signed in. Without an account, it uses your own Google AI key.", site: "https://aistudio.google.com/apikey" },
  { id: "kokoro", name: "On this PC", blurb: "Works offline. Private, and it takes over by itself whenever Google's voices can't be reached." },
  { id: "elevenlabs", name: "ElevenLabs", blurb: "The most human-sounding. Uses your own ElevenLabs account and its credits.", site: "https://elevenlabs.io/app/settings/api-keys" },
];

/** The small word on the tab of the voice on this PC. */
export const OFFLINE_MARK = "Works offline";
/** Under Google's voices when they come with Pyxi here (no key of the person's own). */
export const INCLUDED_LINE = "Included with Pyxi in every plan: no key needed. Each line you hear counts a little toward your allowance, and its words are sent to Google to be spoken. Teammates keep their own voices, and if Google's voice can't be reached, the voice on this PC speaks instead.";

export const PACK_SIZE = "about 350 MB";

/** The voice pack's button: what it says, and whether it can be pressed. */
export function packButton(pack: VoicePack | null, installed: boolean): { label: string; busy: boolean } {
  if (pack?.state === "downloading") return { label: `Downloading, ${pack.percent} percent`, busy: true };
  if (installed) return { label: "Download the voice again", busy: false };
  return { label: pack?.state === "failed" ? "Try the download again" : `Download the voice (${PACK_SIZE})`, busy: false };
}

/** The line under the button: how it is going, or why it failed and what to do. */
export function packLine(pack: VoicePack | null, installed: boolean): { text: string; tone: "plain" | "good" | "warn" } {
  if (pack?.state === "downloading") return { text: "You can keep using Pyxi while it downloads. The Windows voice talks until it is here.", tone: "plain" };
  if (pack?.state === "failed") return { text: pack.message || "The voice couldn't be downloaded just now. Press the button to try again.", tone: "warn" };
  if (pack?.state === "ready") return { text: pack.message || "Pyxi's voice is ready.", tone: "good" };
  if (installed) return { text: "If the voice sounds broken or won't play, this fetches a fresh copy.", tone: "plain" };
  return { text: "Pyxi's own voice runs on this PC. It downloads once, and the Windows voice talks until it is here.", tone: "plain" };
}

/** The steps for a cloud voice: all done in the browser and in this box. */
export function keySteps(name: string): string[] {
  return [
    `Press Open ${name} and sign in to your own ${name} account.`,
    "Create a key there and copy it.",
    "Paste it below and press Save. It is kept encrypted on this PC and never shown again.",
  ];
}

/** A pasted key that is worth sending to be saved (the brain checks it properly). */
export function looksLikeKey(text: string): boolean {
  const t = text.trim();
  return t.length >= 12 && !/\s/.test(t);
}

/** Should the Voice tab play this preview? Only one that was asked for since the tab was
 * opened. The last preview stays in the panel's store, and playing whatever is there made the
 * tab speak by itself every time it was opened. */
export function previewToPlay(preview: { at: number } | null, openedAt: number, lastPlayedAt: number): boolean {
  return !!preview && preview.at >= openedAt && preview.at !== lastPlayedAt;
}
