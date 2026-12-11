/**
 * Provider for any OpenAI-compatible Chat Completions endpoint (OpenAI, Azure
 * OpenAI proxies, OpenRouter, Groq, Together, LM Studio, Ollama's /v1, …).
 * Streams tokens and accumulates streamed tool-call deltas. SERVER ONLY.
 */
import type { LLMMessage, LLMProvider, LLMRequest, LLMResult, LLMToolCall } from "./types";

interface StreamDelta {
  content?: string | null;
  tool_calls?: Array<{
    index: number;
    id?: string;
    function?: { name?: string; arguments?: string };
  }>;
}

export class OpenAICompatibleProvider implements LLMProvider {
  readonly name: string;

  constructor(
    private readonly opts: { apiKey: string; baseUrl: string; model: string; timeoutMs?: number },
  ) {
    this.name = `openai:${opts.model}`;
  }

  async complete(req: LLMRequest, onToken?: (text: string) => void): Promise<LLMResult> {
    const body: Record<string, unknown> = {
      model: this.opts.model,
      messages: req.messages.map(toWire),
      stream: true,
      temperature: req.temperature ?? (req.purpose === "plan" ? 0.2 : 0.7),
    };
    if (req.tools?.length) {
      body.tools = req.tools.map((t) => ({ type: "function", function: t }));
      body.tool_choice = "auto";
    }

    const res = await fetch(`${this.opts.baseUrl.replace(/\/$/, "")}/chat/completions`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${this.opts.apiKey}`,
        Accept: "text/event-stream",
      },
      body: JSON.stringify(body),
      signal: AbortSignal.timeout(this.opts.timeoutMs ?? 120_000),
    });

    if (!res.ok || !res.body) {
      const detail = await res.text().catch(() => "");
      throw new Error(`LLM request failed (${res.status}): ${detail.slice(0, 300)}`);
    }

    let content = "";
    const calls = new Map<number, LLMToolCall>();
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    const handleLine = (line: string) => {
      const trimmed = line.trim();
      if (!trimmed.startsWith("data:")) return;
      const payload = trimmed.slice(5).trim();
      if (!payload || payload === "[DONE]") return;
      let json: { choices?: Array<{ delta?: StreamDelta }> };
      try {
        json = JSON.parse(payload);
      } catch {
        return; // ignore keep-alive / malformed frames
      }
      const delta = json.choices?.[0]?.delta;
      if (!delta) return;
      if (delta.content) {
        content += delta.content;
        onToken?.(delta.content);
      }
      for (const tc of delta.tool_calls ?? []) {
        const existing = calls.get(tc.index) ?? { id: "", name: "", arguments: "" };
        if (tc.id) existing.id = tc.id;
        if (tc.function?.name) existing.name += tc.function.name;
        if (tc.function?.arguments) existing.arguments += tc.function.arguments;
        calls.set(tc.index, existing);
      }
    };

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let nl: number;
      while ((nl = buffer.indexOf("\n")) >= 0) {
        handleLine(buffer.slice(0, nl));
        buffer = buffer.slice(nl + 1);
      }
    }
    if (buffer) handleLine(buffer);

    const toolCalls = [...calls.values()]
      .filter((c) => c.name)
      .map((c, i) => ({ ...c, id: c.id || `call_${i}_${Date.now()}` }));
    return { content, toolCalls };
  }
}

function toWire(m: LLMMessage) {
  const out: Record<string, unknown> = { role: m.role, content: m.content ?? "" };
  if (m.tool_calls?.length) {
    out.tool_calls = m.tool_calls.map((c) => ({
      id: c.id,
      type: "function",
      function: { name: c.name, arguments: c.arguments },
    }));
    if (!m.content) out.content = null;
  }
  if (m.tool_call_id) out.tool_call_id = m.tool_call_id;
  if (m.name && m.role === "tool") out.name = m.name;
  return out;
}
