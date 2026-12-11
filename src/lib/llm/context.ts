import type { LLMMessage } from "./types";

/** Rough size of a message list in characters (tool arguments included). */
export function messageChars(messages: LLMMessage[]): number {
  return messages.reduce(
    (sum, m) =>
      sum + (m.content?.length ?? 0) + (m.tool_calls?.reduce((s, c) => s + c.name.length + c.arguments.length, 0) ?? 0),
    0,
  );
}

/**
 * Keeps the prompt under `maxChars` by dropping the OLDEST conversation turns.
 *  - System messages are never dropped.
 *  - Whole turns are removed, so an assistant tool call is never separated from
 *    its tool results (providers reject orphaned tool messages).
 *  - The kept conversation always starts at a user message.
 */
export function trimMessages(messages: LLMMessage[], maxChars = 24_000): LLMMessage[] {
  if (messageChars(messages) <= maxChars) return messages;

  const system = messages.filter((m) => m.role === "system");
  const convo = messages.filter((m) => m.role !== "system");
  const budget = Math.max(0, maxChars - messageChars(system));

  // Index where each user-started turn begins.
  const starts: number[] = [];
  convo.forEach((m, i) => {
    if (m.role === "user") starts.push(i);
  });
  if (starts.length === 0) return messages;

  // Walk turns from newest to oldest, keeping as many as fit in the budget.
  let kept: LLMMessage[] = [];
  let used = 0;
  for (let t = starts.length - 1; t >= 0; t--) {
    const from = starts[t];
    const to = t + 1 < starts.length ? starts[t + 1] : convo.length;
    const turn = convo.slice(from, to);
    const size = messageChars(turn);
    if (used + size > budget && kept.length > 0) break;
    kept = [...turn, ...kept];
    used += size;
  }

  // Always keep the latest user message even if it alone exceeds the budget.
  if (kept.length === 0) kept = convo.slice(starts[starts.length - 1]);
  return [...system, ...kept];
}
