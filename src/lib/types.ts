/**
 * Shared domain types. Imported by the server (agents, tools, store) AND the
 * browser (UI, hooks). Keep this file free of server-only imports.
 */

export type Lang = "si" | "en" | "mixed";

export type AgentId = "genie" | "research" | "coding" | "creative" | "task";

export type MemoryKind = "preference" | "fact" | "goal" | "person" | "episode";

export interface Memory {
  id: string;
  kind: MemoryKind;
  text: string;
  tags: string[];
  createdAt: string;
  updatedAt: string;
}

export interface Note {
  id: string;
  title: string;
  body: string;
  createdAt: string;
}

export interface CalendarEvent {
  id: string;
  title: string;
  /** ISO 8601 timestamp (UTC). */
  startsAt: string;
  endsAt?: string;
  notes?: string;
  createdAt: string;
}

export interface FileMeta {
  id: string;
  name: string;
  size: number;
  createdAt: string;
}

export type WishStepStatus = "pending" | "running" | "done" | "failed";

export interface WishStep {
  id: string;
  agent: Exclude<AgentId, "genie">;
  title: string;
  instruction: string;
  status: WishStepStatus;
  output?: string;
}

export interface WishPlan {
  id: string;
  goal: string;
  status: "planning" | "running" | "done" | "failed";
  steps: WishStep[];
  createdAt: string;
}

export interface ToolActivity {
  id: string;
  /** "agent" rows show a specialist working; "tool" rows show a tool call. */
  kind: "agent" | "tool";
  agent: AgentId;
  /** Tool name, or the agent label for kind "agent". */
  tool: string;
  status: "running" | "done" | "failed";
  summary?: string;
  /** Optional rich artifact, e.g. a generated image URL. */
  artifactUrl?: string;
}

export interface Attachment {
  id: string;
  name: string;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant" | "system";
  content: string;
  createdAt: string;
  attachments?: Attachment[];
  activity?: ToolActivity[];
  wish?: WishPlan;
  /** Set on assistant messages produced while offline (queued/offline reply). */
  offline?: boolean;
  error?: boolean;
  pending?: boolean;
}

/**
 * Events streamed from /api/chat as NDJSON (one JSON object per line).
 */
export type StreamEvent =
  | { type: "token"; text: string }
  | { type: "agent"; agent: AgentId; status: "start" | "end"; label: string }
  | { type: "tool"; agent: AgentId; tool: string; status: "start" | "end" | "error"; id: string; summary?: string; artifactUrl?: string }
  | { type: "wish"; plan: WishPlan }
  | { type: "wish_step"; wishId: string; step: WishStep }
  | { type: "memory"; memory: Memory }
  | { type: "error"; message: string }
  | { type: "done"; provider: string; lang: Lang };

export interface ChatRequestBody {
  message: string;
  /** Recent history, oldest first. Only role + content are used. */
  history: Array<Pick<ChatMessage, "role" | "content">>;
  attachmentIds?: string[];
  lang?: Lang;
}
