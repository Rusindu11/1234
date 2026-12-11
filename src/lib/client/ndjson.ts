import type { StreamEvent } from "../types";

/** Parses an NDJSON response body into typed stream events. Browser-safe. */
export async function* readNdjson(res: Response): AsyncGenerator<StreamEvent> {
  if (!res.body) throw new Error("empty response");
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  const parse = (line: string): StreamEvent | null => {
    const trimmed = line.trim();
    if (!trimmed) return null;
    try {
      return JSON.parse(trimmed) as StreamEvent;
    } catch {
      return null;
    }
  };
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let nl: number;
    while ((nl = buffer.indexOf("\n")) >= 0) {
      const ev = parse(buffer.slice(0, nl));
      buffer = buffer.slice(nl + 1);
      if (ev) yield ev;
    }
  }
  const tail = parse(buffer);
  if (tail) yield tail;
}
