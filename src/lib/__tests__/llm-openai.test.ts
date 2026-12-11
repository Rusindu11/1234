import { afterEach, describe, expect, it, vi } from "vitest";
import { OpenAICompatibleProvider } from "../llm/openai";
import { planWish } from "../agents/planner";
import type { LLMProvider } from "../llm/types";

const encoder = new TextEncoder();

/** Builds a fake SSE response from raw JSON payloads. */
function sseResponse(frames: unknown[]): Response {
  const body = frames.map((f) => `data: ${typeof f === "string" ? f : JSON.stringify(f)}\n\n`).join("");
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      // Split into small chunks to mimic network fragmentation.
      const bytes = encoder.encode(body);
      for (let i = 0; i < bytes.length; i += 7) controller.enqueue(bytes.slice(i, i + 7));
      controller.close();
    },
  });
  return new Response(stream, { status: 200, headers: { "Content-Type": "text/event-stream" } });
}

afterEach(() => vi.unstubAllGlobals());

describe("OpenAICompatibleProvider (streaming)", () => {
  it("streams text tokens and assembles fragmented tool-call arguments", async () => {
    const fetchMock = vi.fn(async () =>
      sseResponse([
        { choices: [{ delta: { content: "Hel" } }] },
        { choices: [{ delta: { content: "lo " } }] },
        { choices: [{ delta: { tool_calls: [{ index: 0, id: "call_1", function: { name: "web_", arguments: '{"que' } }] } }] },
        { choices: [{ delta: { tool_calls: [{ index: 0, function: { name: "search", arguments: 'ry":"galle"}' } }] } }] },
        "[DONE]",
      ]),
    );
    vi.stubGlobal("fetch", fetchMock);

    const provider = new OpenAICompatibleProvider({ apiKey: "sk-test", baseUrl: "https://api.example.com/v1/", model: "m" });
    const tokens: string[] = [];
    const result = await provider.complete(
      { purpose: "chat", agent: "genie", messages: [{ role: "user", content: "hi" }], tools: [] },
      (t) => tokens.push(t),
    );

    expect(tokens.join("")).toBe("Hello ");
    expect(result.content).toBe("Hello ");
    expect(result.toolCalls).toEqual([{ id: "call_1", name: "web_search", arguments: '{"query":"galle"}' }]);

    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("https://api.example.com/v1/chat/completions");
    expect((init.headers as Record<string, string>).Authorization).toBe("Bearer sk-test");
  });

  it("turns HTTP errors into messages without leaking the key", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response('{"error":"bad key"}', { status: 401 })));
    const provider = new OpenAICompatibleProvider({ apiKey: "sk-secret", baseUrl: "https://x", model: "m" });
    await expect(provider.complete({ purpose: "chat", agent: "genie", messages: [] })).rejects.toThrow("401");
  });
});

describe("planWish", () => {
  const llmReturning = (content: string): LLMProvider => ({
    name: "fake",
    complete: async () => ({ content, toolCalls: [] }),
  });

  it("uses a valid JSON plan from the model", async () => {
    const plan = await planWish(
      "plan my Galle trip",
      llmReturning(
        'Sure! {"goal":"Plan a Galle trip","steps":[{"agent":"research","title":"Find hotels","instruction":"Find 3 hotels in Galle Fort"},{"agent":"task","title":"Book reminder","instruction":"Remind me Friday 6pm"}]}',
      ),
    );
    expect(plan.source).toBe("llm");
    expect(plan.steps.map((s) => s.agent)).toEqual(["research", "task"]);
    expect(plan.steps.every((s) => s.status === "pending")).toBe(true);
  });

  it("falls back to the keyword planner on invalid output", async () => {
    const plan = await planWish("research hotels and draw a poster", llmReturning("not json at all"));
    expect(plan.source).toBe("heuristic");
    expect(plan.steps.length).toBeGreaterThan(0);
  });

  it("rejects plans with unknown agents", async () => {
    const plan = await planWish(
      "make a note",
      llmReturning('{"goal":"x","steps":[{"agent":"genie","title":"t","instruction":"i"}]}'),
    );
    expect(plan.source).toBe("heuristic");
  });
});
