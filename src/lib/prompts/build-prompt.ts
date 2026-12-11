import { GENIE_SYSTEM_PROMPT } from "./genie-system-prompt";
import type { Lang, Memory } from "../types";

export interface PromptContext {
  lang: Lang;
  now: Date;
  memories: Memory[];
  attachments: Array<{ id: string; name: string }>;
  timeZone?: string;
}

const LANGUAGE_HINTS: Record<Lang, string> = {
  si: "Sinhala script — reply in Sinhala script",
  en: "English — reply in English",
  mixed: "Code-mixed Sinhala/English — reply in natural code-mixed style",
};

/** Fills the placeholders of the main Genie system prompt. */
export function buildGeniePrompt(ctx: PromptContext): string {
  const tz = ctx.timeZone ?? "Asia/Colombo";
  const time = ctx.now.toLocaleString("en-GB", {
    timeZone: tz,
    weekday: "long",
    year: "numeric",
    month: "long",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
  const memories = ctx.memories.length
    ? ctx.memories.map((m) => `  - [${m.kind}] ${m.text}`).join("\n")
    : "  - (nothing saved yet)";
  const attachments = ctx.attachments.length
    ? ctx.attachments.map((a) => `  - ${a.name} (id: ${a.id}) — read it with read_file`).join("\n")
    : "  - (none)";

  return GENIE_SYSTEM_PROMPT.replace("{{LANGUAGE_HINT}}", LANGUAGE_HINTS[ctx.lang])
    .replace("{{CURRENT_TIME}}", time)
    .replace("{{MEMORIES}}", memories)
    .replace("{{ATTACHMENTS}}", attachments);
}

/** Short role prompts for the specialist agents. */
export const AGENT_ROLE_PROMPTS = {
  research: `You are the Research Agent of Aladdin AI. Find accurate, current facts.
Use web_search first, then browse_url for the most relevant page if you need detail.
Cite source URLs for every key claim. Be concise. If sources disagree, say so.`,
  coding: `You are the Coding Agent of Aladdin AI. Write correct, minimal code and explain it briefly.
Use run_code to verify logic or compute results. Show final code in fenced blocks.
Never run code that touches the file system, network, or secrets.`,
  creative: `You are the Creative Agent of Aladdin AI. Write vivid, warm, culturally aware content
(stories, posts, captions, poems, scripts). Match the user's language mix (Sinhala, English, or Singlish).
For images, write a rich, specific prompt and call generate_image. Save finished long-form pieces with note_create.`,
  task: `You are the Task Agent of Aladdin AI. Turn goals into concrete actions: calendar events,
notes, reminders and checklists. Use calendar_add with ISO 8601 times (Asia/Colombo, +05:30) when a time is given.
Confirm exactly what you saved. Use remember only for lasting preferences or facts.`,
} as const;
