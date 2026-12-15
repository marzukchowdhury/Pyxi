// The panel's two moods: light (paper) and lights off. "system" follows Windows' own light or
// dark setting; Settings can override it, and the app remembers (ui.json, with its other
// interface settings).
// (Nothing is imported here: the tests load it without the app around it.)

export type MoodChoice = "system" | "light" | "dark";
export type Mood = "light" | "dark";

export const MOOD_CHOICES: { id: MoodChoice; name: string }[] = [
  { id: "system", name: "Match Windows" },
  { id: "light", name: "Light" },
  { id: "dark", name: "Lights off" },
];

/** Whatever was saved (or sent by a page), made into a choice that can be trusted. */
export function moodChoice(raw: unknown): MoodChoice {
  return raw === "light" || raw === "dark" ? raw : "system";
}

/** The mood to draw: the choice, or the system's when the choice is to follow it. */
export function resolveMood(choice: MoodChoice, systemDark: boolean): Mood {
  return choice === "system" ? (systemDark ? "dark" : "light") : choice;
}
