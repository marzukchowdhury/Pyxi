import { describe, expect, it } from "vitest";
import { safeTitle } from "./title";

describe("the window it may name before sign-in", () => {
  it("names a well-known app, and only the app", () => {
    expect(safeTitle("Q3 budget.xlsx - Excel")).toBe("Excel");
    expect(safeTitle("Letter to Dana.docx  -  Word")).toBe("Word");
    expect(safeTitle("Inbox - dana@example.com - Outlook")).toBe("Outlook");
    expect(safeTitle("Calculator")).toBe("Calculator");
    expect(safeTitle("notes.txt – Notepad")).toBe("Notepad");
    expect(safeTitle("main.ts — wisp — Visual Studio Code")).toBe("VS Code");
  });

  it("says a browser's name, never the page", () => {
    expect(safeTitle("Harbour Bank: your accounts - Google Chrome")).toBe("Chrome");
    expect(safeTitle("Test results and 3 more pages - Personal - Microsoft​ Edge")).toBe("Edge");
    expect(safeTitle("Inbox (4) — Mozilla Firefox")).toBe("Firefox");
    // Marks that do not print (Edge's own name has one), written by number so they can be seen here.
    const mark = (code: number) => String.fromCharCode(code);
    expect(safeTitle(`Page - Microsoft${mark(0x200b)} Edge`)).toBe("Edge");
    expect(safeTitle(`Page - Google${mark(0xad)} Chrome${mark(0xfeff)}`)).toBe("Chrome");
  });

  it("never names a private window", () => {
    expect(safeTitle("New InPrivate tab - Microsoft Edge")).toBe("");
    expect(safeTitle("Something - Google Chrome (Incognito)")).toBe("");
    expect(safeTitle("Mozilla Firefox Private Browsing")).toBe("");
  });

  it("falls back for anything it does not know", () => {
    expect(safeTitle("")).toBe("");
    expect(safeTitle("   ")).toBe("");
    expect(safeTitle(null)).toBe("");
    expect(safeTitle(undefined)).toBe("");
    expect(safeTitle(42)).toBe("");
    expect(safeTitle("Dana Whitlock")).toBe(""); // a chat, a person
    expect(safeTitle("Payslip March.pdf")).toBe(""); // a document's name by itself
    expect(safeTitle("Harbour Bank - Sign in")).toBe(""); // a site
    expect(safeTitle("Tax return 2025 - Some Unknown App")).toBe("");
    expect(safeTitle(`${"a".repeat(240)} - Excel`)).toBe(""); // very long
  });

  it("never returns anything that was not on its own list", () => {
    for (const raw of ["<b>Excel</b>", "Excel\n- Word", "x - EXCEL", "x | word"]) expect(["", "Excel", "Word"]).toContain(safeTitle(raw));
    expect(safeTitle("x - EXCEL")).toBe("Excel"); // its own spelling, not theirs
  });
});
