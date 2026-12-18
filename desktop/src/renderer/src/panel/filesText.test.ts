import { describe, expect, it } from "vitest";
import type { MadeFile } from "../shared/bridge";
import { dayGroup, grouped, matching } from "./filesText";

const NOW = new Date(2026, 11, 18, 15, 0).getTime();
const DAY = 86_400_000;
const f = (name: string, ago: number, folderName = "Pyxi"): MadeFile => ({
  path: `C:\\Users\\Sam\\Documents\\${folderName}\\${name}`, name, folder: `C:\\Users\\Sam\\Documents\\${folderName}`, folderName, size: 1000, modified: NOW - ago,
});

describe("the Files tab", () => {
  it("groups files by when they were made, newest first", () => {
    const files = [f("a.docx", 3_600_000), f("b.xlsx", DAY), f("c.pdf", 3 * DAY), f("d.pptx", 40 * DAY)];
    expect(grouped(files, NOW).map(([g, l]) => [g, l.length])).toEqual([
      ["Today", 1], ["Yesterday", 1], ["This week", 1], [dayGroup(NOW - 40 * DAY, NOW), 1],
    ]);
    expect(dayGroup(NOW - 40 * DAY, NOW)).not.toMatch(/Today|Yesterday|week/);
  });

  it("finds a file by any words of its name or folder", () => {
    const files = [f("Interview Prep Brief Northwind.docx", 0), f("sales.xlsx", 0, "Reports")];
    expect(matching(files, "northwind brief").map((x) => x.name)).toEqual(["Interview Prep Brief Northwind.docx"]);
    expect(matching(files, "reports").map((x) => x.name)).toEqual(["sales.xlsx"]);
    expect(matching(files, "  ")).toHaveLength(2);
  });
});
