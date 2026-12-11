import { describe, expect, it } from "vitest";
import { detectLanguage, isWishMessage, stripWishPrefix } from "../util/lang";

describe("detectLanguage", () => {
  it("detects Sinhala script", () => {
    expect(detectLanguage("ආයුබෝවන්, ඔයා කොහොමද?")).toBe("si");
  });
  it("detects plain English", () => {
    expect(detectLanguage("Please summarise this article for me")).toBe("en");
  });
  it("detects code-mixed Sinhala script + English", () => {
    expect(detectLanguage("මට report එක email කරන්න")).toBe("mixed");
  });
  it("detects Singlish (romanised Sinhala) as mixed", () => {
    expect(detectLanguage("machan mata oya report eka email karanna puluwanda?")).toBe("mixed");
  });
  it("treats a single Singlish word as English", () => {
    expect(detectLanguage("ayubowan")).toBe("en");
  });
});

describe("isWishMessage", () => {
  it.each([
    "I wish you could plan my trip to Ella",
    "wish: make a poster for my bakery",
    "මට මේක කරන්න, කැලැන්ඩරයට දාන්න",
    "mata me report eka research karala email karanna ganna",
  ])("flags %s as a wish", (text) => {
    expect(isWishMessage(text)).toBe(true);
  });
  it.each(["hello", "what time is it?", "calculate 2+2", "ස්තූතියි"])("does not flag %s", (text) => {
    expect(isWishMessage(text)).toBe(false);
  });
  it("strips the wish prefix", () => {
    expect(stripWishPrefix("I wish you could plan my trip")).toBe("plan my trip");
  });
});
