import type { AgentId, Attachment, Lang, Memory } from "../types";
import type { SpecialistId } from "../agents/definitions";
import type { ToolSpec } from "../llm/types";

export interface ToolContext {
  agent: AgentId;
  lang: Lang;
  now: Date;
  /** Present only for the Genie: runs a specialist and returns its final text. */
  delegate?: (agent: SpecialistId, task: string) => Promise<string>;
  attachments: Attachment[];
}

export interface ToolOutput {
  /** Human-readable result. This is what the model (and the user) reads. */
  text: string;
  /** Optional link to a generated artifact, e.g. an image. */
  artifactUrl?: string;
  /** Set when a memory was stored, so the UI can show it. */
  memory?: Memory;
}

export interface ToolDef {
  name: string;
  description: string;
  parameters: ToolSpec["parameters"];
  run: (args: Record<string, unknown>, ctx: ToolContext) => Promise<ToolOutput>;
}

/** Small helpers so each tool file stays readable. */
export const str = (description: string, extra: { enum?: string[] } = {}) => ({
  type: "string",
  description,
  ...extra,
});

export const obj = (
  properties: ToolSpec["parameters"]["properties"],
  required: string[] = [],
): ToolSpec["parameters"] => ({ type: "object", properties, required });
