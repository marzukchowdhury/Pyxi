import { describe, expect, it } from "vitest";
import { abilities, hasMail, markFor } from "./integrationText";

describe("what a connected account can read and do", () => {
  it("knows the three accounts the app can connect, and no others", () => {
    expect(abilities("google", "Google")).not.toBeNull();
    expect(abilities("discord", "Discord")).not.toBeNull();
    expect(abilities("linkedin", "LinkedIn")).not.toBeNull();
    for (const id of ["notion", "slack", "github", "drive", "linear", "figma"]) expect(abilities(id, id)).toBeNull();
  });

  it("Google with the mailbox: mail is read at once, sending asks first", () => {
    const g = abilities("google", "Google")!;
    expect(g.parts).toEqual(["Gmail", "Calendar", "Docs", "Sheets", "Slides"]);
    expect(g.read.join(" ")).toMatch(/mail/i);
    expect(g.act).toEqual(["Send an email or a reply", "Invite people to an event"]);
  });

  it("Google without the mailbox says nothing about mail", () => {
    const name = "Google (Calendar, Docs, Sheets, Slides)";
    expect(hasMail(name)).toBe(false);
    const g = abilities("google", name)!;
    expect(g.parts).toEqual(["Calendar", "Docs", "Sheets", "Slides"]);
    expect([...g.read, ...g.act, ...g.own].join(" ")).not.toMatch(/mail/i);
    expect(g.act).toEqual(["Invite people to an event"]);
  });

  it("keeps what needs no card apart from what asks first", () => {
    // An event with no guests, a new Doc and an edit to a named file change only your own
    // account, so the connector does them without a card: they are never listed under Allow.
    const g = abilities("google", "Google")!;
    expect(g.own.length).toBeGreaterThan(0);
    for (const line of g.own) expect(g.act).not.toContain(line);
  });

  it("Discord reads channels and posts only after Allow; LinkedIn only posts", () => {
    expect(abilities("discord")!.act).toEqual(["Post a message in a channel"]);
    expect(abilities("discord")!.read).toHaveLength(2);
    expect(abilities("linkedin")!.read).toEqual([]);
    expect(abilities("linkedin")!.act).toEqual(["Post on your profile"]);
  });

  it("marks are plain letters", () => {
    expect(markFor("google", "Google")).toBe("Go");
    expect(markFor("discord", "Discord")).toBe("Di");
    expect(markFor("linkedin", "LinkedIn")).toBe("In");
    expect(markFor("other", "Example Mail")).toBe("Ex");
    expect(markFor("other", "")).toBe("?");
  });
});
