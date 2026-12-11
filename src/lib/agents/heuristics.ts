/**
 * Pure, dependency-free heuristics. They power:
 *  - the offline (no-API-key) model's routing and planning, and
 *  - the fallback plan when a real LLM returns invalid JSON.
 * Being pure means they are easy to unit test and safe to import anywhere.
 */
import { evaluateExpression } from "../tools/calc";
import type { SpecialistId } from "./definitions";

const RESEARCH_RE =
  /\b(search|find out|look up|lookup|research|news|latest|price|prices|compare|who is|what is|when did|where is|weather|rates?|google)\b|සොයන්න|හොයන්න|තොරතුරු|මිල|පුවත්/i;
const CODING_RE =
  /\b(code|coding|script|javascript|typescript|python|function|bug|debug|program|algorithm|sql|compute)\b|කේත|ක්‍රමලේඛ/i;
const CREATIVE_RE =
  /\b(image|picture|photo|draw|painting|logo|story|poem|caption|post|blog|song|design|creative)\b|රූප|සිතුවම|පින්තූර|කතාව|කවිය|ලිපිය|පෝස්ට්/i;
const TASK_RE =
  /\b(remind|reminder|calendar|schedule|meeting|appointment|todo|to-do|task|checklist|note|notes|book)\b|කැලැන්ඩර|හමුව|මතක් කර|සටහන|වැඩ/i;
const REMEMBER_RE = /^\s*(please\s+)?(remember|note that)\b|මතක තියාගන්න/i;
const RECALL_RE =
  /(what did i (say|tell)|do you remember|what do you know about|what('?s| is) my|මම කිව්ව|මතකද|මගේ .* මොකක්ද)/i;
const URL_RE = /https?:\/\/[^\s)]+/i;
const CODE_BLOCK_RE = /```(?:[a-zA-Z]*)\n?([\s\S]*?)```/;

export const hasResearchIntent = (t: string) => RESEARCH_RE.test(t);
export const hasCodingIntent = (t: string) => CODING_RE.test(t);
export const hasCreativeIntent = (t: string) => CREATIVE_RE.test(t);
export const hasTaskIntent = (t: string) => TASK_RE.test(t);

/** Returns the specialist the text most obviously belongs to, or null. */
export function specialistFor(text: string): SpecialistId | null {
  if (hasCodingIntent(text)) return "coding";
  if (hasCreativeIntent(text)) return "creative";
  if (hasTaskIntent(text)) return "task";
  if (hasResearchIntent(text)) return "research";
  return null;
}

export interface PlannedStep {
  agent: SpecialistId;
  title: string;
  instruction: string;
}

const INSTRUCTION_PREFIX: Record<SpecialistId, string> = {
  research: "Find up-to-date information for",
  coding: "Write or check the code or calculations needed for",
  creative: "Create the creative content for",
  task: "Schedule, remind or note",
};

const TITLES: Record<SpecialistId, string> = {
  research: "Research",
  coding: "Build & check",
  creative: "Create",
  task: "Organise & schedule",
};

/** Keyword planner used offline and as the fallback when LLM planning fails. */
export function heuristicPlan(goal: string): PlannedStep[] {
  const order: SpecialistId[] = ["research", "coding", "creative", "task"];
  const hits = new Set<SpecialistId>();
  if (hasResearchIntent(goal)) hits.add("research");
  if (hasCodingIntent(goal)) hits.add("coding");
  if (hasCreativeIntent(goal)) hits.add("creative");
  if (hasTaskIntent(goal)) hits.add("task");
  if (hits.size === 0) hits.add("task");

  return order
    .filter((a) => hits.has(a))
    .slice(0, 4)
    .map((agent) => ({
      agent,
      title: TITLES[agent],
      instruction: `${INSTRUCTION_PREFIX[agent]}: ${goal}`,
    }));
}

export function extractUrl(text: string): string | null {
  return text.match(URL_RE)?.[0] ?? null;
}

export function extractCode(text: string): string | null {
  const m = text.match(CODE_BLOCK_RE);
  return m ? m[1].trim() : null;
}

/** True when the text is a pure arithmetic expression such as "12*(3+4)" or "sqrt(81)+2". */
export function mathExpression(text: string): string | null {
  const candidate = text
    .replace(/^(calculate|calc|compute|what is|what's|kiyanna|කියන්න|ගණනය කර)\s*/i, "")
    .replace(/[=?]+\s*$/, "")
    .trim();
  if (!/\d/.test(candidate) || !/^[\d+\-*/%^().,\s]*(sqrt|abs|round|min|max)?[\d+\-*/%^().,\s]*$/i.test(candidate)) {
    return null;
  }
  try {
    evaluateExpression(candidate);
    return candidate;
  } catch {
    return null;
  }
}

/**
 * Parses simple Asia/Colombo times such as "tomorrow at 9am", "today 18:30",
 * "2026-12-24 10:00". Returns an ISO string (UTC) or null.
 */
export function parseWhen(text: string, now: Date = new Date()): string | null {
  const lower = text.toLowerCase();
  const iso = lower.match(/(\d{4})-(\d{2})-(\d{2})/);
  const timeAmPm = lower.match(/(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b/);
  const timeHm = lower.match(/\b(?:at\s+)?(\d{1,2}):(\d{2})\b/);
  const timeMatch = timeAmPm ?? timeHm;

  let dayOffset: number | null = null;
  const weekday = iso ? null : lower.match(/\b(sunday|monday|tuesday|wednesday|thursday|friday|saturday)\b/);
  if (iso) dayOffset = null;
  else if (/\btomorrow\b|හෙට/.test(lower)) dayOffset = 1;
  else if (/\btoday\b|අද/.test(lower)) dayOffset = 0;
  else if (weekday) dayOffset = -1; // resolved below, once the Colombo date is known
  if (!iso && dayOffset === null && !timeMatch) return null;

  // Colombo wall clock (UTC+05:30) without relying on the host timezone.
  const COLOMBO_MS = 5.5 * 3600_000;
  const local = new Date(now.getTime() + COLOMBO_MS);
  let y = local.getUTCFullYear();
  let mo = local.getUTCMonth();
  let d = local.getUTCDate();

  if (iso) {
    y = Number(iso[1]);
    mo = Number(iso[2]) - 1;
    d = Number(iso[3]);
  } else if (dayOffset === -1 && weekday) {
    // Next occurrence of that weekday; "Friday" said on a Friday means a week ahead.
    const names = ["sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday"];
    const today = new Date(Date.UTC(y, mo, d)).getUTCDay();
    const diff = ((names.indexOf(weekday[1]) - today + 7) % 7) || 7;
    const next = new Date(Date.UTC(y, mo, d + diff));
    y = next.getUTCFullYear();
    mo = next.getUTCMonth();
    d = next.getUTCDate();
  } else if (dayOffset) {
    const next = new Date(Date.UTC(y, mo, d + dayOffset));
    y = next.getUTCFullYear();
    mo = next.getUTCMonth();
    d = next.getUTCDate();
  }

  let h = 9;
  let mi = 0;
  if (timeMatch) {
    h = Number(timeMatch[1]);
    mi = Number(timeMatch[2] ?? 0);
    const ampm = (timeMatch[3] ?? "").toLowerCase();
    if (ampm === "pm" && h < 12) h += 12;
    if (ampm === "am" && h === 12) h = 0;
    if (h > 23 || mi > 59) return null;
  }
  // Colombo wall time → UTC.
  return new Date(Date.UTC(y, mo, d, h, mi) - COLOMBO_MS).toISOString();
}

/**
 * Short, user-facing title from a request or a step brief: drops the internal
 * step prefixes and trailing time phrases ("… on Friday at 6pm").
 */
export function cleanTitle(text: string): string {
  let t = text.split("\n")[0].trim();
  for (const prefix of Object.values(INSTRUCTION_PREFIX)) {
    if (t.toLowerCase().startsWith(prefix.toLowerCase() + ":")) t = t.slice(prefix.length + 1).trim();
  }
  t = t
    .replace(/\s+(on|at|by|for)\s+(sunday|monday|tuesday|wednesday|thursday|friday|saturday|tomorrow|today|\d{4}-\d{2}-\d{2}|\d{1,2}(:\d{2})?\s*(am|pm)).*$/i, "")
    .replace(/\s+(tomorrow|today)\b.*$/i, "")
    .replace(/[.,;:!?]+$/, "")
    .trim();
  return (t || text.trim()).slice(0, 120);
}

/** Strips common command verbs so the remainder can be used as a search query. */
export function cleanQuery(text: string): string {
  return text
    .replace(/^\s*(please\s+)?(search( for| up)?|find( out)?|look up|google|research|tell me about|what is|who is)\s+/i, "")
    .replace(/[?]+$/, "")
    .trim()
    .slice(0, 300) || text.trim().slice(0, 300);
}
