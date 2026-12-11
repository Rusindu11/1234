import type { AgentId } from "../types";

export type LLMRole = "system" | "user" | "assistant" | "tool";

export interface LLMToolCall {
  id: string;
  name: string;
  /** Raw JSON string, exactly as the model produced it. */
  arguments: string;
}

export interface LLMMessage {
  role: LLMRole;
  content: string | null;
  tool_calls?: LLMToolCall[];
  tool_call_id?: string;
  name?: string;
}

export interface ToolSpec {
  name: string;
  description: string;
  parameters: {
    type: "object";
    properties: Record<string, { type: string; description: string; enum?: string[] }>;
    required?: string[];
  };
}

export type LLMPurpose = "chat" | "agent" | "plan";

export interface LLMRequest {
  purpose: LLMPurpose;
  agent: AgentId;
  messages: LLMMessage[];
  tools?: ToolSpec[];
  temperature?: number;
}

export interface LLMResult {
  content: string;
  toolCalls: LLMToolCall[];
}

export interface LLMProvider {
  readonly name: string;
  /** Streams text through `onToken` and resolves with the full result. */
  complete(req: LLMRequest, onToken?: (text: string) => void): Promise<LLMResult>;
}
