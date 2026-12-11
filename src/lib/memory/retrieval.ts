import type { Memory } from "../types";

/** Splits text into lowercase tokens. Keeps Sinhala combining marks inside words. */
export function tokenize(text: string): string[] {
  return text
    .toLowerCase()
    .split(/[^\p{L}\p{M}\p{N}]+/u)
    .filter((t) => t.length > 1);
}

const KIND_BOOST: Record<Memory["kind"], number> = {
  goal: 0.35,
  preference: 0.25,
  person: 0.2,
  fact: 0.15,
  episode: 0,
};

/**
 * Keyword-overlap ranking with a recency decay and a kind boost.
 * Swap this for embeddings (pgvector / sqlite-vec) later without changing callers.
 */
export function retrieveMemories(
  query: string,
  memories: Memory[],
  limit = 8,
  now: Date = new Date(),
): Memory[] {
  const q = new Set(tokenize(query));
  const scored = memories.map((m) => {
    const tokens = tokenize(`${m.text} ${m.tags.join(" ")}`);
    const overlap = tokens.filter((t) => q.has(t)).length;
    const ageDays = Math.max(0, (now.getTime() - new Date(m.updatedAt).getTime()) / 86_400_000);
    const recency = Math.exp(-ageDays / 60) * 0.2;
    const relevance = q.size ? overlap / Math.sqrt(tokens.length + 1) : 0;
    return { m, score: relevance + KIND_BOOST[m.kind] + recency, overlap };
  });

  // With a query, prefer relevant hits; always keep a few standing goals/preferences.
  const relevant = scored.filter((s) => s.overlap > 0).sort((a, b) => b.score - a.score);
  const standing = scored
    .filter((s) => s.overlap === 0 && (s.m.kind === "goal" || s.m.kind === "preference"))
    .sort((a, b) => b.score - a.score)
    .slice(0, 3);

  const picked = [...relevant, ...standing].slice(0, limit).map((s) => s.m);
  return picked;
}
