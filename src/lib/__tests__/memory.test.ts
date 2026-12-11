import { describe, expect, it } from "vitest";
import { extractMemories, isSensitive } from "../memory/extract";
import { retrieveMemories, tokenize } from "../memory/retrieval";
import type { Memory } from "../types";

const mem = (id: string, text: string, kind: Memory["kind"] = "fact", updatedAt = new Date().toISOString()): Memory => ({
  id,
  kind,
  text,
  tags: [],
  createdAt: updatedAt,
  updatedAt,
});

describe("extractMemories", () => {
  it("captures name, likes and goals in English", () => {
    const out = extractMemories("My name is Nimal. I love hoppers. My goal is to learn Rust this year.");
    expect(out.map((m) => m.text)).toEqual([
      "The user's name is Nimal.",
      "Likes: hoppers.",
      "Goal: to learn Rust this year.",
    ]);
  });
  it("captures Sinhala self-disclosure", () => {
    const out = extractMemories("මගේ නම සමන්");
    expect(out[0]).toMatchObject({ kind: "fact" });
    expect(out[0].text).toContain("සමන්");
  });
  it("never stores secrets", () => {
    expect(extractMemories("remember that my password is hunter2")).toEqual([]);
    expect(isSensitive("my OTP is 123456")).toBe(true);
  });
});

describe("retrieveMemories", () => {
  const all = [
    mem("1", "Likes: hoppers.", "preference"),
    mem("2", "Goal: learn Rust this year.", "goal"),
    mem("3", "The dog is called Kalu."),
  ];
  it("ranks keyword matches first", () => {
    expect(retrieveMemories("what is my dog called", all)[0].id).toBe("3");
  });
  it("keeps standing goals and preferences when nothing matches", () => {
    const ids = retrieveMemories("weather tomorrow", all).map((m) => m.id);
    expect(ids).toContain("2");
    expect(ids).toContain("1");
    expect(ids).not.toContain("3");
  });
  it("tokenises Sinhala words with combining marks intact", () => {
    expect(tokenize("මගේ නම සමන්")).toContain("නම");
  });
});
