import type { Lang } from "../types";

/** Sinhala Unicode block: U+0D80–U+0DFF. */
const SINHALA_RE = /[\u0D80-\u0DFF]/g;
const LATIN_RE = /[A-Za-z]/g;

/**
 * Common romanised Sinhala ("Singlish") words. Two or more of these in a
 * Latin-only message is a strong signal of code-mixing.
 */
const SINGLISH_MARKERS = new Set([
  "mata", "mage", "oya", "oyata", "eka", "ekak", "karanna", "karanwa", "puluwanda",
  "puluwan", "machan", "machang", "ganna", "kiyanna", "kiyala", "ape", "api", "mama",
  "kohomada", "mokada", "ekata", "wenawa", "danne", "ayubowan", "bane", "naha",
  "nehe", "ganin", "ekka", "eke", "thiyenawa", "wenne", "denna", "dena", "kela",
]);

export function detectLanguage(text: string): Lang {
  const sinhala = (text.match(SINHALA_RE) ?? []).length;
  const latin = (text.match(LATIN_RE) ?? []).length;

  if (sinhala > 0 && latin > 0) return "mixed";
  if (sinhala > 0) return "si";
  if (latin === 0) return "en";

  const words = text.toLowerCase().match(/[a-z]+/g) ?? [];
  const markers = words.filter((w) => SINGLISH_MARKERS.has(w)).length;
  return markers >= 2 ? "mixed" : "en";
}

/**
 * Detects "wish" messages: explicit triggers ("I wish", "wish:"), Sinhala
 * "මට … කරන්න" requests, and Singlish "mata … karanna" requests of some length.
 */
export function isWishMessage(text: string): boolean {
  const t = text.trim();
  if (!t) return false;
  if (/^\s*(i\s+wish\b|wish\s*[:：-]|make\s+a\s+wish\b)/i.test(t)) return true;
  if (/\bi\s+wish\b/i.test(t)) return true;
  if (/ආශාවක්|මගේ ආශාව|ආශාව/.test(t)) return true;
  if (/මට.*(කරන්න|කරලා|ලබා|හදන්න)/.test(t)) return true;
  if (/\b(mata|mage)\b.*\b(karanna|karala|hadanna|denna|ganna)\b/i.test(t) && t.length > 40) return true;
  return false;
}

/** Strips the wish trigger word so the planner sees the actual goal. */
export function stripWishPrefix(text: string): string {
  const goal = text
    .replace(/^\s*(i\s+wish\b|wish\s*[:：-]|make\s+a\s+wish\b)\s*/i, "")
    .replace(/^(you could|you can|could you|can you|please)\s+/i, "")
    .trim();
  return goal || text.trim();
}

