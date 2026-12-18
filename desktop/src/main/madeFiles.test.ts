import { mkdirSync, mkdtempSync, utimesSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { madeFiles } from "./madeFiles";

describe("files Pyxi made", () => {
  it("lists what it made from its list and its folders, newest first, and nothing it shouldn't", () => {
    const home = mkdtempSync(join(tmpdir(), "pyxi-home-"));
    const docs = mkdtempSync(join(tmpdir(), "pyxi-docs-"));
    const forYou = join(home, ".pyxi", "outputs", "for you", "job_1-quill");
    mkdirSync(forYou, { recursive: true });
    mkdirSync(join(docs, "Pyxi"), { recursive: true });
    const elsewhere = mkdtempSync(join(tmpdir(), "pyxi-else-"));
    const write = (path: string, ageS: number) => {
      writeFileSync(path, "x");
      const t = Date.now() / 1000 - ageS;
      utimesSync(path, t, t);
      return path;
    };
    write(join(forYou, "Brief.docx"), 10);
    write(join(docs, "Pyxi", "Sales.xlsx"), 100);
    write(join(docs, "Pyxi", "~$Sales.xlsx"), 5); // Office's lock file
    write(join(docs, "Pyxi", "run.bat"), 5); // never listed
    const beside = write(join(elsewhere, "budget (edited by Pyxi).xlsx"), 1000);
    // made.json names its files as the brain does: sometimes from its own folder.
    writeFileSync(join(home, ".pyxi", "made.json"), JSON.stringify([beside, join(".pyxi", "outputs", "for you", "job_1-quill", "Brief.docx"), join(elsewhere, "gone.pdf")]));
    expect(madeFiles(home, docs).map((x) => x.name)).toEqual(["Brief.docx", "Sales.xlsx", "budget (edited by Pyxi).xlsx"]);
  });
});
