/**
 * Client for any OpenAI-compatible Chat Completions endpoint (OpenAI, OpenRouter,
 * Groq, Ollama, LM Studio, vLLM, …). Streams tokens, assembles streamed tool
 * calls, retries transient failures, and trims history to a safe size.
 * SERVER ONLY.
 */
import { trimMessages } from "./context";
import type { LLMMessage, LLMProvider, LLMRequest, LLMResult, LLMToolCall } from "./types";

export interface OpenAIOptions {
  apiKey: string;
  baseUrl: string;
  model: string;
  /** Sent only when set; some models reject custom values. */
  temperature?: number;
  maxTokens?: number;
  /** Prompt size budget in characters (default 24k ≈ 6k tokens). */
  maxPromptChars?: number;
  timeoutMs?: number;
  /** Retries for 429 / 5xx before the stream starts. */
  maxRetries?: number;
  /** Base delay for exponential backoff; overridable for tests. */
  retryBaseMs?: number;
}

interface StreamDelta {
  content?: string | null;
  tool_calls?: Array<{
    index?: number;
    id?: string;
    function?: { name?: string; arguments?: string };
  }>;
}

export class OpenAICompatibleProvider implements LLMProvider {
  readonly name: string;

  constructor(private readonly opts: OpenAIOptions) {
    this.name = `openai:${opts.model}`;
  }

  async complete(req: LLMRequest, onToken?: (text: string) => void): Promise<LLMResult> {
    const messages = trimMessages(req.messages, this.opts.maxPromptChars);
    const body: Record<string, unknown> = {
      model: this.opts.model,
      messages: messages.map(toWire),
      stream: true,
    };
    if (this.opts.temperature !== undefined) body.temperature = this.opts.temperature;
    if (this.opts.maxTokens !== undefined) body.max_tokens = this.opts.maxTokens;
    if (req.tools?.length) {
      body.tools = req.tools.map((t) => ({ type: "function", function: t }));
      body.tool_choice = "auto";
    }

    const res = await this.send(body);
    return this.readStream(res, onToken);
  }

  /** POSTs with retries for rate limits and transient server errors. */
  private async send(body: Record<string, unknown>): Promise<Response> {
    const maxRetries = this.opts.maxRetries ?? 2;
    const base = this.opts.retryBaseMs ?? 800;
    let attempt = 0;
    while (true) {
      const res = await fetch(`${this.opts.baseUrl.replace(/\/$/, "")}/chat/completions`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Accept: "text/event-stream",
          ...(this.opts.apiKey && this.opts.apiKey !== "not-needed" ? { Authorization: `Bearer ${this.opts.apiKey}` } : {}),
        },
        body: JSON.stringify(body),
        signal: AbortSignal.timeout(this.opts.timeoutMs ?? 120_000),
      });
      if (res.ok && res.body) return res;

      const retryable = res.status === 429 || res.status >= 500;
      if (retryable && attempt < maxRetries) {
        const retryAfter = Number(res.headers.get("retry-after"));
        const wait = Number.isFinite(retryAfter) && retryAfter > 0
          ? Math.min(retryAfter * 1000, 5000)
          : base * 2 ** attempt;
        await res.body?.cancel().catch(() => undefined);
        await new Promise((r) => setTimeout(r, wait));
        attempt++;
        continue;
      }
      const detail = await res.text().catch(() => "");
      throw new Error(`LLM request failed (${res.status}): ${detail.slice(0, 300)}`);
    }
  }

  private async readStream(res: Response, onToken?: (text: string) => void): Promise<LLMResult> {
    let content = "";
    const calls = new Map<number, LLMToolCall>();
    const reader = res.body!.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    const handleLine = (line: string) => {
      const trimmed = line.trim();
      if (!trimmed.startsWith("data:")) return;
      const payload = trimmed.slice(5).trim();
      if (!payload || payload === "[DONE]") return;
      let json: { choices?: Array<{ delta?: StreamDelta }>; error?: { message?: string } | string };
      try {
        json = JSON.parse(payload);
      } catch {
        return; // keep-alive or partial frame
      }
      if (json.error) {
        const message = typeof json.error === "string" ? json.error : json.error.message ?? "stream error";
        throw new Error(`LLM stream error: ${message}`);
      }
      const delta = json.choices?.[0]?.delta;
      if (!delta) return;
      if (delta.content) {
        content += delta.content;
        onToken?.(delta.content);
      }
      for (const tc of delta.tool_calls ?? []) {
        // Some servers omit `index`; a new id means a new call.
        const key =
          tc.index !== undefined
            ? tc.index
            : tc.id && ![...calls.values()].some((c) => c.id === tc.id)
              ? calls.size
              : Math.max(0, calls.size - 1);
        const existing = calls.get(key) ?? { id: "", name: "", arguments: "" };
        if (tc.id) existing.id = tc.id;
        if (tc.function?.name) existing.name += tc.function.name;
        if (tc.function?.arguments) existing.arguments += tc.function.arguments;
        calls.set(key, existing);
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
      .map((c, i) => ({ ...c, id: c.id || `call_${i}_${Date.now()}`, arguments: c.arguments || "{}" }));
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
