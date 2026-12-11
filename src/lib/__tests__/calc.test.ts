import { describe, expect, it } from "vitest";
import { evaluateExpression } from "../tools/calc";

describe("evaluateExpression", () => {
  it("respects precedence and parentheses", () => {
    expect(evaluateExpression("2+3*4")).toBe(14);
    expect(evaluateExpression("(2+3)*4")).toBe(20);
  });
  it("handles power, modulo, unary minus and functions", () => {
    expect(evaluateExpression("2^3^2")).toBe(512);
    expect(evaluateExpression("17 % 5")).toBe(2);
    expect(evaluateExpression("-3 + sqrt(81)")).toBe(6);
    expect(evaluateExpression("max(1, 7, 3)")).toBe(7);
  });
  it("rejects code and unknown names", () => {
    expect(() => evaluateExpression("process.exit(1)")).toThrow();
    expect(() => evaluateExpression("constructor()")).toThrow();
    expect(() => evaluateExpression("1 / 0")).toThrow("Division by zero");
  });
});
