import type { AgentId } from "../types";
import { AGENT_ROLE_PROMPTS } from "../prompts/build-prompt";

export interface AgentDefinition {
  id: AgentId;
  label: string;
  /** Short description shown in the UI. */
  blurb: string;
  /** Names of tools (see tools/registry.ts) this agent may call. */
  tools: string[];
  /** Role prompt prepended to the agent's system prompt. Genie's prompt is built separately. */
  role?: string;
}

/**
 * The agent roster. The Genie is the only agent that may delegate; specialists
 * receive a single brief and return a result. This keeps the call graph shallow.
 */
export const AGENTS: Record<AgentId, AgentDefinition> = {
  genie: {
    id: "genie",
    label: "Genie",
    blurb: "Talks to you, plans wishes and hands jobs to specialists.",
    tools: ["delegate_to_agent", "remember", "recall", "calculate", "read_file"],
  },
  research: {
    id: "research",
    label: "Research Agent",
    blurb: "Searches the web, reads pages and cites sources.",
    tools: ["web_search", "browse_url", "recall"],
    role: AGENT_ROLE_PROMPTS.research,
  },
  coding: {
    id: "coding",
    label: "Coding Agent",
    blurb: "Writes, runs and checks code and calculations.",
    tools: ["run_code", "calculate", "read_file"],
    role: AGENT_ROLE_PROMPTS.coding,
  },
  creative: {
    id: "creative",
    label: "Creative Agent",
    blurb: "Creates images, stories, posts and captions.",
    tools: ["generate_image", "note_create", "recall", "read_file"],
    role: AGENT_ROLE_PROMPTS.creative,
  },
  task: {
    id: "task",
    label: "Task Agent",
    blurb: "Manages calendar events, notes and reminders.",
    tools: ["calendar_add", "calendar_list", "note_create", "note_search", "remember", "recall"],
    role: AGENT_ROLE_PROMPTS.task,
  },
};

export const SPECIALIST_IDS = ["research", "coding", "creative", "task"] as const;
export type SpecialistId = (typeof SPECIALIST_IDS)[number];

export function isSpecialist(id: string): id is SpecialistId {
  return (SPECIALIST_IDS as readonly string[]).includes(id);
}
