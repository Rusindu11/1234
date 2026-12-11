/**
 * End-to-end test of the REAL model path: the orchestrator talks to a local fake
 * OpenAI-compatible server over HTTP (SSE streaming, streamed tool calls, retries).
 */
import http from "node:http";
import { promises as fs } from "node:fs";
import os from "node:os";
import path from "node:path";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import type { StreamEvent } from "../types";

interface Seen {
  auth?: string;
  body: { tools?: Array<{ function: { name: string } }>; temperature?: number; messages: Array<{ role: string; content: string | null }> };
}

const seen: Seen[] = [];
let server: http.Server;
let baseUrl = "";
let reject429Once = true;

function sse(res: http.ServerResponse, frames: unknown[]) {
  res.writeHead(200, { "Content-Type": "text/event-stream" });
  for (const f of frames) res.write(`data: ${JSON.stringify(f)}\n\n`);
  res.write("data: [DONE]\n\n");
  res.end();
}

const chunk = (delta: Record<string, unknown>) => ({ choices: [{ delta }] });

let runGenieTurn: typeof import("../agents/orchestrator").runGenieTurn;

beforeAll(async () => {
  server = http.createServer(async (req, res) => {
    let raw = "";
    for await (const c of req) raw += c;
    const body = JSON.parse(raw) as Seen["body"];
    seen.push({ auth: req.headers.authorization, body });

    if (reject429Once) {
      reject429Once = false;
      res.writeHead(429, { "Content-Type": "application/json", "Retry-After": "0" });
      res.end('{"error":"rate limited"}');
      return;
    }
    const last = body.messages[body.messages.length - 1];
    const userText = [...body.messages].reverse().find((m) => m.role === "user")?.content ?? "";

    if (last.role === "tool") {
      return sse(res, [chunk({ content: "The answer " }), chunk({ content: "is 84." })]);
    }
    if (/force error/i.test(userText)) {
      return sse(res, [{ error: { message: "quota exceeded" } }]);
    }
    if (/calculate/i.test(userText)) {
      // Tool call streamed WITHOUT `index`, the way some local servers do it.
      return sse(res, [
        chunk({ tool_calls: [{ id: "call_abc", function: { name: "calculate", arguments: "" } }] }),
        chunk({ tool_calls: [{ function: { arguments: '{"expre' } }] }),
        chunk({ tool_calls: [{ function: { arguments: 'ssion":"12*(3+4)"}' } }] }),
      ]);
    }
    return sse(res, [chunk({ content: "Hello " }), chunk({ content: "from the fake model." })]);
  });
  await new Promise<void>((r) => server.listen(0, "127.0.0.1", () => r()));
  const port = (server.address() as { port: number }).port;
  baseUrl = `http://127.0.0.1:${port}/v1`;

  process.env.GENIE_LLM_PROVIDER = "openai";
  process.env.GENIE_LLM_API_KEY = "sk-fake-123";
  process.env.GENIE_LLM_BASE_URL = baseUrl;
  process.env.GENIE_LLM_MODEL = "fake-model";
  delete process.env.GENIE_LLM_TEMPERATURE;
  process.env.GENIE_DATA_DIR = await fs.mkdtemp(path.join(os.tmpdir(), "aladdin-e2e-"));
  ({ runGenieTurn } = await import("../agents/orchestrator"));
});

afterAll(() => new Promise<void>((r) => server.close(() => r())));

async function turn(message: string) {
  const events: StreamEvent[] = [];
  const result = await runGenieTurn({ message, history: [], attachments: [] }, (e) => events.push(e));
  return { events, result };
}

describe("real model path (fake OpenAI-compatible server)", () => {
  it("streams text, retries a 429, and sends the API key", async () => {
    const { events, result } = await turn("hello there");
    const text = events.map((e) => (e.type === "token" ? e.text : "")).join("");
    expect(text).toBe("Hello from the fake model.");
    expect(result.provider).toBe("openai:fake-model");
    expect(seen[0].auth).toBe("Bearer sk-fake-123");
    // First request was rejected with 429, the retry went through.
    expect(seen.length).toBeGreaterThanOrEqual(2);
  });

  it("offers the Genie's tools and omits temperature when it is not configured", () => {
    const req = seen[seen.length - 1];
    const names = (req.body.tools ?? []).map((t) => t.function.name);
    expect(names).toEqual(expect.arrayContaining(["delegate_to_agent", "remember", "recall", "calculate"]));
    expect(req.body.temperature).toBeUndefined();
  });

  it("runs a streamed tool call (without index), executes it, and answers from the result", async () => {
    const before = seen.length;
    const { events } = await turn("please calculate 12*(3+4)");
    const ended = events.find((e) => e.type === "tool" && e.tool === "calculate" && e.status === "end");
    expect(ended && ended.type === "tool" && ended.summary).toContain("= 84");
    const text = events.map((e) => (e.type === "token" ? e.text : "")).join("");
    expect(text).toBe("The answer is 84.");
    // Two model calls: the tool call, then the answer after the tool result.
    expect(seen.length - before).toBe(2);
    const second = seen[seen.length - 1].body.messages;
    expect(second.some((m) => m.role === "tool" && m.content?.includes("= 84"))).toBe(true);
  });

  it("surfaces an error frame from the stream as a thrown error", async () => {
    await expect(turn("force error please")).rejects.toThrow("quota exceeded");
  });
});
