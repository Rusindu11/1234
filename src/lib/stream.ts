/** NDJSON streaming helper (SERVER ONLY). One JSON object per line. */
import type { StreamEvent } from "./types";

export function ndjsonResponse(
  producer: (emit: (event: StreamEvent) => void) => Promise<void>,
): Response {
  const encoder = new TextEncoder();
  const stream = new ReadableStream<Uint8Array>({
    async start(controller) {
      const emit = (event: StreamEvent) => {
        try {
          controller.enqueue(encoder.encode(`${JSON.stringify(event)}\n`));
        } catch {
          /* client disconnected */
        }
      };
      try {
        await producer(emit);
      } catch (err) {
        console.error("[aladdin] turn failed:", err);
        emit({ type: "error", message: friendlyError(err) });
      } finally {
        try {
          controller.close();
        } catch {
          /* already closed */
        }
      }
    },
  });
  return new Response(stream, {
    headers: {
      "Content-Type": "application/x-ndjson; charset=utf-8",
      "Cache-Control": "no-cache, no-transform",
      "X-Accel-Buffering": "no",
    },
  });
}

/** Never leak keys or stack traces to the browser. */
export function friendlyError(err: unknown): string {
  const raw = err instanceof Error ? err.message : String(err);
  if (/LLM request failed \(401|403\)/.test(raw)) return "The language model rejected the API key. Check GENIE_LLM_API_KEY on the server.";
  if (/LLM request failed \(429\)/.test(raw)) return "The language model is busy right now (rate limit). Please try again in a moment.";
  if (/aborted|timeout/i.test(raw)) return "That took too long. Please try again, or ask for something smaller.";
  if (/LLM request failed/.test(raw)) return "The language model could not be reached. Try again shortly.";
  return "Something went wrong on my side. Please try again.";
}
