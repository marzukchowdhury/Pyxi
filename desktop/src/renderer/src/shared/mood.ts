// The opened panel's mood, live: the choice kept by the app (Settings changes it) and the mood
// it comes to on this PC right now (Windows' light or dark setting when the choice is to follow it).
import { useEffect, useState } from "react";
import { bridge } from "./bridge";
import { type Mood, type MoodChoice, resolveMood } from "./moodChoice";

export function useMoodChoice(): [MoodChoice, (choice: MoodChoice) => void] {
  const [choice, setChoice] = useState<MoodChoice>("system");
  useEffect(() => {
    void bridge.mood().then(setChoice);
    return bridge.onMood(setChoice);
  }, []);
  const change = (next: MoodChoice) => {
    setChoice(next);
    bridge.setMood(next);
  };
  return [choice, change];
}

export function useMood(): Mood {
  const [choice] = useMoodChoice();
  const [systemDark, setSystemDark] = useState(() => matchMedia("(prefers-color-scheme: dark)").matches);
  useEffect(() => {
    const query = matchMedia("(prefers-color-scheme: dark)");
    const heard = () => setSystemDark(query.matches);
    query.addEventListener("change", heard);
    return () => query.removeEventListener("change", heard);
  }, []);
  return resolveMood(choice, systemDark);
}
