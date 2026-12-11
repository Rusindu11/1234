import { describe, expect, it } from "vitest";
import { resolveLLMConfig } from "../llm/config";
import { messageChars, trimMessages } from "../llm/context";
import type { LLMMessage } from "../llm/types";

describe("resolveLLMConfig", () => {
  it("runs offline with no key", () => {
    expect(resolveLLMConfig({})).toMatchObject({ mode: "offline" });
  });
  it("treats a bare key as a custom OpenAI-compatible endpoint", () => {
    const c = resolveLLMConfig({ GENIE_LLM_API_KEY: "sk-1" });
    expect(c).toMatchObject({ mode: "openai", provider: "custom", baseUrl: "https://api.openai.com/v1", model: "gpt-4o-mini" });
  });
  it("uses the OpenRouter preset with its own model", () => {
    const c = resolveLLMConfig({ GENIE_LLM_PROVIDER: "openrouter", GENIE_LLM_API_KEY: "k" });
    expect(c).toMatchObject({ mode: "openai", baseUrl: "https://openrouter.ai/api/v1", model: "openai/gpt-4o-mini" });
  });
  it("allows keyless local providers such as Ollama", () => {
    const c = resolveLLMConfig({ GENIE_LLM_PROVIDER: "ollama" });
    expect(c).toMatchObject({ mode: "openai", baseUrl: "http://localhost:11434/v1", apiKey: "not-needed" });
  });
  it("lets env override the preset endpoint and model", () => {
    const c = resolveLLMConfig({
      GENIE_LLM_PROVIDER: "groq",
      GENIE_LLM_API_KEY: "k",
      GENIE_LLM_MODEL: "my-model",
      GENIE_LLM_BASE_URL: "https://proxy.example/v1",
    });
    expect(c).toMatchObject({ baseUrl: "https://proxy.example/v1", model: "my-model" });
  });
  it("explains why it fell back to offline", () => {
    expect(resolveLLMConfig({ GENIE_LLM_PROVIDER: "groq" })).toEqual({
      mode: "offline",
      reason: "Groq needs GENIE_LLM_API_KEY",
    });
    expect(resolveLLMConfig({ GENIE_LLM_PROVIDER: "nope", GENIE_LLM_API_KEY: "k" })).toMatchObject({ mode: "offline" });
  });
  it("ignores invalid numeric settings", () => {
    const c = resolveLLMConfig({ GENIE_LLM_API_KEY: "k", GENIE_LLM_TEMPERATURE: "9", GENIE_LLM_MAX_TOKENS: "512" });
    expect(c).toMatchObject({ temperature: undefined, maxTokens: 512 });
  });
});

describe("trimMessages", () => {
  const turn = (i: number, size: number): LLMMessage[] => [
    { role: "user", content: `q${i} ` + "x".repeat(size) },
    { role: "assistant", content: null, tool_calls: [{ id: `c${i}`, name: "calculate", arguments: "{}" }] },
    { role: "tool", tool_call_id: `c${i}`, name: "calculate", content: "= 1" },
    { role: "assistant", content: `a${i}` },
  ];

  it("returns the input untouched when it already fits", () => {
    const msgs: LLMMessage[] = [{ role: "system", content: "s" }, ...turn(1, 10)];
    expect(trimMessages(msgs, 10_000)).toBe(msgs);
  });

  it("drops the oldest whole turns and keeps the system prompt", () => {
    const msgs: LLMMessage[] = [{ role: "system", content: "SYS" }, ...turn(1, 500), ...turn(2, 500), ...turn(3, 500)];
    const out = trimMessages(msgs, 1400);
    expect(out[0]).toEqual({ role: "system", content: "SYS" });
    expect(out.some((m) => m.content?.startsWith("q1"))).toBe(false);
    expect(out.some((m) => m.content?.startsWith("q3"))).toBe(true);
    expect(messageChars(out)).toBeLessThanOrEqual(1400 + 200);
  });

  it("never leaves a tool result without its tool call, or starts on a non-user message", () => {
    const msgs: LLMMessage[] = [{ role: "system", content: "S" }, ...turn(1, 300), ...turn(2, 300)];
    const out = trimMessages(msgs, 700);
    const convo = out.filter((m) => m.role !== "system");
    expect(convo[0].role).toBe("user");
    for (const m of convo) {
      if (m.role === "tool") expect(convo.some((c) => c.tool_calls?.some((t) => t.id === m.tool_call_id))).toBe(true);
    }
  });
});
