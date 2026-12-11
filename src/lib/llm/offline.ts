/**
 * OFFLINE DEMO MODEL (SERVER ONLY).
 *
 * A deterministic, rule-based stand-in for a hosted LLM. It speaks the same
 * `LLMProvider` interface and emits real tool calls, so the whole agent loop,
 * every tool and every UI state works without an API key.
 *
 * It is NOT a replacement for a real model: it cannot write essays or hold a
 * conversation. Use it for demos, offline testing and as a graceful fallback.
 */
import { detectLanguage, stripWishPrefix } from "../util/lang";
import { cleanQuery, cleanTitle, extractCode, extractUrl, heuristicPlan, hasCreativeIntent, mathExpression, parseWhen, specialistFor } from "../agents/heuristics";
import { t } from "../i18n/phrases";
import type { Lang } from "../types";
import type { LLMMessage, LLMProvider, LLMRequest, LLMResult, LLMToolCall } from "./types";

const GREET_RE = /^\s*(hi|hello|hey|hiya|helo|good (morning|evening|afternoon)|ayubowan)\b|ආයුබෝවන්|හෙලෝ/i;
const THANKS_RE = /thank|thanks|ස්තූතියි|ස්තුතියි/i;
const HELP_RE = /\b(help|what can you do|capabilit\w*|what do you do)\b|කරන්න පුළුවන්|මොනවද|මොනවා/i;
const TIME_RE = /\b(what time|time now|current time|what day|date today|time eka|dan time)\b|වෙලාව|දැන් කීයද/i;
const REMEMBER_RE = /^\s*(please\s+)?(remember|note that)\b|මතක තියාගන්න/i;
const RECALL_RE = /(what did i (say|tell)|do you remember|what do you know about|what('?s| is) my|මම කිව්ව|මතකද)/i;
const IMAGE_RE = /\b(image|picture|photo|draw|logo|painting)\b|රූප|සිතුවම|පින්තූර/i;
const LIST_CAL_RE = /\b(list|show|what).*(calendar|schedule|events|meetings)\b|කැලැන්ඩර්/i;
const FIND_NOTE_RE = /\b(find|search|look for)\b.*\bnotes?\b|\bnotes?\b.*\b(find|search)\b/i;
const REMIND_RE = /\b(remind|reminder|meeting|appointment)\b|හමුව|මතක් කර/i;
const FILE_ID_RE = /file_[a-f0-9]{8,}/;

function lastUserText(messages: LLMMessage[]): string {
  for (let i = messages.length - 1; i >= 0; i--) {
    if (messages[i].role === "user" && messages[i].content) return messages[i].content as string;
  }
  return "";
}

function systemText(messages: LLMMessage[]): string {
  return messages.filter((m) => m.role === "system").map((m) => m.content ?? "").join("\n");
}

/** Tool messages produced since the last assistant turn. */
function trailingToolResults(messages: LLMMessage[]): LLMMessage[] {
  const out: LLMMessage[] = [];
  for (let i = messages.length - 1; i >= 0 && messages[i].role === "tool"; i--) out.unshift(messages[i]);
  return out;
}

function call(name: string, args: Record<string, unknown>): LLMToolCall {
  return { id: `off_${name}_${Math.random().toString(36).slice(2, 8)}`, name, arguments: JSON.stringify(args) };
}

function colomboNowText(): string {
  return new Date().toLocaleTimeString("en-GB", { timeZone: "Asia/Colombo", hour: "2-digit", minute: "2-digit" });
}

/** Chooses one tool call for the given agent, or null when no tool fits. */
export function chooseToolCall(
  agent: LLMRequest["agent"],
  text: string,
  toolNames: Set<string>,
  system: string,
): LLMToolCall | null {
  const fileId = system.match(FILE_ID_RE)?.[0];
  if (fileId && toolNames.has("read_file") && /\b(file|attached|document|pdf|txt|read)\b|ෆයිල්|ලේඛනය/i.test(text)) {
    return call("read_file", { file_id: fileId });
  }

  if (agent === "genie") {
    if (REMEMBER_RE.test(text) && toolNames.has("remember")) {
      return call("remember", { text: text.replace(REMEMBER_RE, "").trim() || text, kind: "fact" });
    }
    if (RECALL_RE.test(text) && toolNames.has("recall")) return call("recall", { query: text });
    const math = mathExpression(text);
    if (math && toolNames.has("calculate")) return call("calculate", { expression: math });
    const specialist = specialistFor(text);
    if (specialist && toolNames.has("delegate_to_agent")) {
      return call("delegate_to_agent", { agent: specialist, task: stripWishPrefix(text) });
    }
    return null;
  }

  if (agent === "research") {
    const url = extractUrl(text);
    if (url && toolNames.has("browse_url")) return call("browse_url", { url });
    if (toolNames.has("web_search")) return call("web_search", { query: cleanQuery(text) });
    return null;
  }

  if (agent === "coding") {
    const code = extractCode(text);
    if (code && toolNames.has("run_code")) return call("run_code", { code });
    const math = mathExpression(text);
    if (math && toolNames.has("calculate")) return call("calculate", { expression: math });
    return null;
  }

  if (agent === "creative") {
    if (IMAGE_RE.test(text) && toolNames.has("generate_image")) {
      return call("generate_image", { prompt: text.slice(0, 1000) });
    }
    if (hasCreativeIntent(text) && toolNames.has("note_create")) {
      const request = cleanTitle(text);
      return call("note_create", {
        title: request.slice(0, 80),
        body: t(detectLanguage(text), "creativeOutline", { text: request }),
      });
    }
    return null;
  }

  // task
  if (REMEMBER_RE.test(text) && toolNames.has("remember")) {
    return call("remember", { text: text.replace(REMEMBER_RE, "").trim() || text, kind: "fact" });
  }
  if (LIST_CAL_RE.test(text) && toolNames.has("calendar_list")) return call("calendar_list", {});
  if (FIND_NOTE_RE.test(text) && toolNames.has("note_search")) {
    return call("note_search", { query: text.replace(FIND_NOTE_RE, "").trim() || text });
  }
  // An explicit "note" wins over a bare date ("make a note … on Saturday").
  // Judge intent on the user's own words, not on the internal step prefix.
  const core = cleanTitle(text);
  const noteIntent = /\b(note|write down|jot)\b|සටහන/i.test(core);
  const when = parseWhen(text);
  if (!noteIntent && toolNames.has("calendar_add") && (when || REMIND_RE.test(core))) {
    return call("calendar_add", {
      title: cleanTitle(text),
      starts_at: when ?? new Date(Date.now() + 3_600_000).toISOString(),
    });
  }
  if (noteIntent && toolNames.has("note_create")) {
    return call("note_create", { title: cleanTitle(text).split(/\s+/).slice(0, 6).join(" "), body: text });
  }
  return null;
}

/** Turns tool results into a readable reply. */
function summariseTools(results: LLMMessage[], lang: Lang): string {
  return results
    .map((r) => {
      const body = (r.content ?? "").trim();
      if (body.startsWith("Error:")) return t(lang, "stepFailed", { error: body.slice(6).trim() });
      if (r.name === "web_search") return `${t(lang, "foundResults")}\n${body}`;
      return body;
    })
    .filter(Boolean)
    .join("\n\n");
}

function respondWithoutTool(agent: LLMRequest["agent"], text: string, lang: Lang): string {
  if (agent !== "genie") return t(lang, "noTool");
  if (GREET_RE.test(text)) return t(lang, "greet");
  if (THANKS_RE.test(text)) return t(lang, "thanks");
  if (HELP_RE.test(text)) return t(lang, "help");
  if (TIME_RE.test(text)) return t(lang, "time", { time: colomboNowText() });
  return `${t(lang, "fallback")}\n\n${t(lang, "offlineNotice")}`;
}

/** Plans a wish with the keyword planner and returns the JSON the orchestrator expects. */
function planAsJson(messages: LLMMessage[]): string {
  const raw = lastUserText(messages);
  const goal = raw.replace(/^\s*GOAL:\s*/i, "").trim() || stripWishPrefix(raw);
  return JSON.stringify({ goal, steps: heuristicPlan(goal) });
}

export function decideOffline(req: LLMRequest): { content?: string; toolCalls?: LLMToolCall[] } {
  if (req.purpose === "plan") return { content: planAsJson(req.messages) };

  const text = lastUserText(req.messages);
  const lang = detectLanguage(text);
  const toolNames = new Set((req.tools ?? []).map((t) => t.name));

  const results = trailingToolResults(req.messages);
  if (results.length) return { content: summariseTools(results, lang) };

  // Wish synthesis: the orchestrator passes step results and no tools.
  if (toolNames.size === 0 && text.includes("Step results:")) {
    const from = text.indexOf("Step results:") + "Step results:".length;
    const to = text.indexOf("\n\nTell me, in my language");
    const block = text.slice(from, to > from ? to : undefined).trim();
    return { content: `${t(lang, "wishDone")}\n\n${block.slice(0, 1500)}` };
  }

  if (toolNames.size > 0) {
    const chosen = chooseToolCall(req.agent, text, toolNames, systemText(req.messages));
    if (chosen) return { toolCalls: [chosen] };
  }
  return { content: respondWithoutTool(req.agent, text, lang) };
}

/** Streams a string word-group by word-group so the UI animates like a real model. */
async function streamText(text: string, onToken: (chunk: string) => void): Promise<void> {
  const parts = text.match(/\S+\s*|\s+/g) ?? [];
  for (let i = 0; i < parts.length; i += 3) {
    onToken(parts.slice(i, i + 3).join(""));
    await new Promise((r) => setTimeout(r, 12));
  }
}

export class OfflineProvider implements LLMProvider {
  readonly name = "offline-demo";

  async complete(req: LLMRequest, onToken?: (text: string) => void): Promise<LLMResult> {
    const decision = decideOffline(req);
    const content = decision.content ?? "";
    if (onToken && content) await streamText(content, onToken);
    return { content, toolCalls: decision.toolCalls ?? [] };
  }
}

