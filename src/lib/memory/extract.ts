import type { MemoryKind } from "../types";

export interface ExtractedMemory {
  kind: MemoryKind;
  text: string;
}

const clean = (s: string) =>
  s.replace(/[.!?。,;]+$/u, "").replace(/\s+/g, " ").trim();

/**
 * Heuristic, privacy-conscious extraction of lasting facts from a user message.
 * Only fires on explicit self-disclosure ("my name is…", "I like…", "remember…").
 * Secrets are refused in `isSensitive`.
 */
const RULES: Array<{ re: RegExp; kind: MemoryKind; format: (m: RegExpMatchArray) => string }> = [
  { re: /\bmy name is\s+([\p{L}\p{M}'-]+(?: [\p{L}\p{M}'-]+){0,2})/iu, kind: "fact", format: (m) => `The user's name is ${clean(m[1])}.` },
  { re: /\bmage nama\s+([\p{L}\p{M}'-]+(?: [\p{L}\p{M}'-]+){0,2})/iu, kind: "fact", format: (m) => `The user's name is ${clean(m[1])}.` },
  { re: /මගේ නම\s+([\p{L}\p{M}'-]+(?: [\p{L}\p{M}'-]+){0,2})/u, kind: "fact", format: (m) => `The user's name is ${clean(m[1])}.` },
  { re: /\bi (?:really )?(?:like|love|prefer|enjoy)\s+([^.!?\n]{3,120})/i, kind: "preference", format: (m) => `Likes: ${clean(m[1])}.` },
  { re: /\bi (?:hate|dislike|don'?t like)\s+([^.!?\n]{3,120})/i, kind: "preference", format: (m) => `Dislikes: ${clean(m[1])}.` },
  { re: /\bmata\s+([^.!?\n]{3,120}?)\s+(?:kamathi|kamai|ishtha)\b/i, kind: "preference", format: (m) => `Likes: ${clean(m[1])}.` },
  { re: /මට\s+([^.!?\n]{2,100}?)\s+(?:කැමතියි|ප්‍රිය|ප්‍රියයි)/u, kind: "preference", format: (m) => `Likes: ${clean(m[1])}.` },
  { re: /\bmy goal is\s+([^.!?\n]{3,160})/i, kind: "goal", format: (m) => `Goal: ${clean(m[1])}.` },
  { re: /\bmage ilakkaya\s+([^.!?\n]{3,160})/i, kind: "goal", format: (m) => `Goal: ${clean(m[1])}.` },
  { re: /මගේ ඉලක්කය\s+([^.!?\n]{3,160})/u, kind: "goal", format: (m) => `Goal: ${clean(m[1])}.` },
  { re: /\b(?:remember|note) that\s+([^\n]{3,240})/i, kind: "fact", format: (m) => clean(m[1]) + "." },
  { re: /මතක තියාගන්න\s+([^\n]{3,240})/u, kind: "fact", format: (m) => clean(m[1]) + "." },
];

const SENSITIVE_RE = /\b(password|passcode|pin|otp|cvv|card number|secret key|api[_ -]?key|token)\b|පාස්වර්ඩ්/i;

export function isSensitive(text: string): boolean {
  return SENSITIVE_RE.test(text);
}

export function extractMemories(userText: string): ExtractedMemory[] {
  const found: ExtractedMemory[] = [];
  const seen = new Set<string>();
  for (const rule of RULES) {
    const m = userText.match(rule.re);
    if (!m) continue;
    const text = rule.format(m);
    if (text.length < 6 || isSensitive(text)) continue;
    const key = text.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    found.push({ kind: rule.kind, text });
  }
  return found;
}
