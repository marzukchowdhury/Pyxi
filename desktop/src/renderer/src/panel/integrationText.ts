// What each connected account can read, and what it can do once you press Allow, in plain
// words. Written from what the connectors' own tools do (src/pyxi/connectors/google.py,
// discord.py, linkedin.py), not from what the services could offer: when a tool is added or
// taken away there, this list changes with it.
// (Nothing is imported here: the tests load it without the app around it.)

export interface Abilities {
  /** A plain mark for the card: two letters, never a company's logo. */
  mark: string;
  /** The parts of the service this one sign-in covers. */
  parts: string[];
  /** Read at once, with no card. */
  read: string[];
  /** Reaches other people: always an Allow card first, showing exactly what goes out. */
  act: string[];
  /** Done when asked, with no card, because nothing leaves your own account. */
  own: string[];
}

/** The brain names Google without its mailbox "Google (Calendar, Docs, Sheets, Slides)": Gmail
 * is listed only where the mailbox is really within reach (google.py, shown_name). */
export function hasMail(name: string): boolean {
  return !/\(/.test(name);
}

export function abilities(id: string, name = ""): Abilities | null {
  if (id === "google") {
    const mail = hasMail(name);
    return {
      mark: "Go",
      parts: [...(mail ? ["Gmail"] : []), "Calendar", "Docs", "Sheets", "Slides"],
      read: [
        ...(mail ? ["Your mail, and the files attached to it"] : []),
        "What is on your calendar",
        "A Doc or a Sheet you point it to",
      ],
      act: [...(mail ? ["Send an email or a reply"] : []), "Invite people to an event"],
      own: ["Add an event to your own calendar", "Make a new Doc", "Edit a Doc, Sheet or deck you name"],
    };
  }
  if (id === "discord")
    return {
      mark: "Di",
      parts: [],
      read: ["The channels its bot is in", "Recent messages in a channel"],
      act: ["Post a message in a channel"],
      own: [],
    };
  if (id === "linkedin")
    return {
      mark: "In",
      parts: [],
      read: [],
      act: ["Post on your profile"],
      own: [],
    };
  return null;
}

/** A mark for an account this list does not know: its first two letters. */
export function markFor(id: string, name: string): string {
  const known = abilities(id, name);
  if (known) return known.mark;
  const letters = name.replace(/[^A-Za-z]/g, "").slice(0, 2);
  return letters ? letters[0].toUpperCase() + letters.slice(1).toLowerCase() : "?";
}
