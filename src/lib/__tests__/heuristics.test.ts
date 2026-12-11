import { describe, expect, it } from "vitest";
import { cleanQuery, cleanTitle, extractCode, heuristicPlan, mathExpression, parseWhen, specialistFor } from "../agents/heuristics";
import { parseJsonObject } from "../agents/planner";

describe("parseWhen (Asia/Colombo)", () => {
  // 2026-12-11 08:00 Colombo == 02:30 UTC
  const now = new Date("2026-12-11T02:30:00Z");
  it("resolves 'tomorrow at 9am' to 09:00 +05:30", () => {
    expect(parseWhen("meeting tomorrow at 9am", now)).toBe("2026-12-12T03:30:00.000Z");
  });
  it("accepts 24-hour time and explicit dates", () => {
    expect(parseWhen("2026-12-24 18:30 dinner", now)).toBe("2026-12-24T13:00:00.000Z");
  });
  it("resolves the next weekday, a week ahead when it is the same day", () => {
    // 2026-12-11 is a Friday in Colombo.
    expect(parseWhen("remind me on Friday at 6pm", now)).toBe("2026-12-18T12:30:00.000Z");
    expect(parseWhen("on Monday at 9am", now)).toBe("2026-12-14T03:30:00.000Z");
  });
  it("returns null when there is no time information", () => {
    expect(parseWhen("buy milk", now)).toBeNull();
  });
});

describe("cleanTitle", () => {
  it("removes internal step prefixes and trailing time phrases", () => {
    expect(cleanTitle("Schedule, remind or note: research Galle hotels and remind me on Friday at 6pm\n\nOverall wish")).toBe(
      "research Galle hotels and remind me",
    );
    expect(cleanTitle("remind me about the dentist tomorrow at 10am")).toBe("remind me about the dentist");
  });
});

describe("routing helpers", () => {
  it("maps intents to specialists", () => {
    expect(specialistFor("research the best rice cookers")).toBe("research");
    expect(specialistFor("write a python script for tax")).toBe("coding");
    expect(specialistFor("draw a picture of Ella at sunrise")).toBe("creative");
    expect(specialistFor("remind me to call mom")).toBe("task");
    expect(specialistFor("hi there")).toBeNull();
  });
  it("detects pure arithmetic only", () => {
    expect(mathExpression("calculate 12*(3+4)")).toBe("12*(3+4)");
    expect(mathExpression("tell me a joke about 3 cats")).toBeNull();
  });
  it("extracts fenced code and cleans search queries", () => {
    expect(extractCode("run this ```js\nconsole.log(1)\n```")).toBe("console.log(1)");
    expect(cleanQuery("search for sri lanka rupee rate")).toBe("sri lanka rupee rate");
  });
  it("plans wishes with the keyword planner", () => {
    const steps = heuristicPlan("research Ella hotels, draw a poster and remind me on Friday");
    expect(steps.map((s) => s.agent)).toEqual(["research", "creative", "task"]);
  });
  it("parses JSON even with surrounding prose", () => {
    expect(parseJsonObject('Here you go: {"a":1} thanks')).toEqual({ a: 1 });
  });
});
