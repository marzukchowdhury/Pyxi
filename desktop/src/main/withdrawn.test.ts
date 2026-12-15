import { describe, expect, it } from "vitest";
import { askWithdrawn, isWithdrawn, SERVER, serverUrl } from "./withdrawn";

describe("a withdrawn release", () => {
  it("is one whose version is on the server's list", () => {
    expect(isWithdrawn({ blocked_versions: ["0.1.23"] }, "0.1.23")).toBe(true);
    expect(isWithdrawn({ blocked_versions: ["v0.1.23", "0.1.20"] }, "0.1.23")).toBe(true);
    expect(isWithdrawn({ blocked_versions: ["0.1.23"] }, "0.1.24")).toBe(false);
    expect(isWithdrawn({ blocked_versions: ["0.1.2"] }, "0.1.23")).toBe(false);
    expect(isWithdrawn({ blocked_versions: [] }, "0.1.23")).toBe(false);
  });

  it("is matched whole for an early build: it and its public release are withdrawn apart", () => {
    expect(isWithdrawn({ blocked_versions: ["0.1.25"] }, "0.1.25-beta.1")).toBe(false);
    expect(isWithdrawn({ blocked_versions: ["0.1.25-beta.1"] }, "0.1.25")).toBe(false);
    expect(isWithdrawn({ blocked_versions: ["0.1.25-beta.1"] }, "0.1.25-beta.2")).toBe(false);
    expect(isWithdrawn({ blocked_versions: ["0.1.25-beta.1"] }, "0.1.25-beta.1")).toBe(true);
  });

  it("is never guessed from a broken or odd answer", () => {
    for (const body of [null, undefined, "0.1.23", 5, [], {}, { blocked_versions: "0.1.23" }, { blocked_versions: [null, 1, {}] }, { blocked: ["0.1.23"] }])
      expect(isWithdrawn(body, "0.1.23")).toBe(false);
    expect(isWithdrawn({ blocked_versions: Array.from({ length: 500 }, () => "0.1.23") }, "0.1.23")).toBe(false);
    expect(isWithdrawn({ blocked_versions: [""] }, "")).toBe(false);
    expect(isWithdrawn({ blocked_versions: ["dev"] }, "dev")).toBe(false);
  });

  it("asks Pyxi's own server over https, whatever the environment says", () => {
    expect(serverUrl(undefined)).toBe(SERVER);
    expect(serverUrl("")).toBe(SERVER);
    expect(serverUrl("https://staging.example.com/")).toBe("https://staging.example.com");
    expect(serverUrl("http://plain.example.com")).toBe(SERVER);
    expect(serverUrl("https://user:pw@example.com")).toBe(SERVER);
    expect(serverUrl("not an address")).toBe(SERVER);
  });

  it("asks /api/config, and a server that is down or wrong changes nothing", async () => {
    const asked: string[] = [];
    const answering = (body: unknown, status = 200) =>
      (async (url: string | URL) => {
        asked.push(String(url));
        return new Response(JSON.stringify(body), { status });
      }) as unknown as typeof fetch;
    expect(await askWithdrawn("0.1.23", undefined, answering({ sign_in: true, blocked_versions: ["0.1.23"] }))).toBe(true);
    expect(asked).toEqual([`${SERVER}/api/config`]);
    expect(await askWithdrawn("0.1.23", undefined, answering({ sign_in: true, blocked_versions: [] }))).toBe(false);
    expect(await askWithdrawn("0.1.23", undefined, answering({ blocked_versions: ["0.1.23"] }, 500))).toBe(false);
    const down = (async () => {
      throw new Error("no internet");
    }) as unknown as typeof fetch;
    expect(await askWithdrawn("0.1.23", undefined, down)).toBe(false);
    const html = (async () => new Response("<html>", { status: 200 })) as unknown as typeof fetch;
    expect(await askWithdrawn("0.1.23", undefined, html)).toBe(false);
  });
});
