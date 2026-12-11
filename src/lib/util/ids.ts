/** Random id that works in Node, in browsers on plain http, and in tests. */
export function newId(prefix?: string): string {
  const bytes = new Uint8Array(12);
  globalThis.crypto.getRandomValues(bytes);
  const body = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
  return prefix ? `${prefix}_${body}` : body;
}
