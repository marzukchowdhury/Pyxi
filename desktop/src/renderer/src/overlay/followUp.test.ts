import { describe, expect, it } from "vitest";
import { listenAgain, worthSending, type FollowUpCheck } from "./followUp";

const ready: FollowUpCheck = {
  keepListening: true,
  askedByVoice: true,
  answeredAloud: true,
  state: "idle",
  voiceBusy: false,
  micBusy: false,
  connected: true,
  paused: false,
};

describe("keep listening", () => {
  it("opens the microphone once a spoken answer has finished", () => {
    expect(listenAgain(ready)).toBe(true);
  });

  it("stays shut when the setting is off, the question was typed, or nothing was said aloud", () => {
    expect(listenAgain({ ...ready, keepListening: false })).toBe(false);
    expect(listenAgain({ ...ready, askedByVoice: false })).toBe(false);
    expect(listenAgain({ ...ready, answeredAloud: false })).toBe(false);
  });

  it("never talks over Pyxi, a dictation, or a paused or offline Pyxi", () => {
    expect(listenAgain({ ...ready, voiceBusy: true })).toBe(false);
    expect(listenAgain({ ...ready, state: "speaking" })).toBe(false);
    expect(listenAgain({ ...ready, micBusy: true })).toBe(false);
    expect(listenAgain({ ...ready, paused: true })).toBe(false);
    expect(listenAgain({ ...ready, connected: false })).toBe(false);
  });

  it("in a hands-free session opens after every turn, still never over anything", () => {
    const session = { ...ready, handsFree: true, keepListening: false, askedByVoice: false, answeredAloud: false };
    expect(listenAgain(session)).toBe(true);
    expect(listenAgain({ ...session, voiceBusy: true })).toBe(false);
    expect(listenAgain({ ...session, state: "thinking" })).toBe(false);
    expect(listenAgain({ ...session, micBusy: true })).toBe(false);
    expect(listenAgain({ ...session, paused: true })).toBe(false);
    expect(listenAgain({ ...session, connected: false })).toBe(false);
  });

  it("sends only a follow-up with speech in it", () => {
    expect(worthSending(true, 1500)).toBe(true);
    expect(worthSending(false, 6000)).toBe(false);
    expect(worthSending(true, 200)).toBe(false);
  });
});
