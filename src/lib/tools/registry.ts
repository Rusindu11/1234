/**
 * Tool registry (SERVER ONLY). Maps names to implementations, validates the
 * model's JSON arguments, and turns exceptions into readable error results so
 * the model can recover instead of crashing the turn.
 */
import type { ToolSpec } from "../llm/types";
import { calendarTools, noteTools } from "./productivity";
import { webTools } from "./web";
import { codeTools } from "./code";
import { creativeTools } from "./creative";
import { memoryTools } from "./memory-tools";
import { fileTools } from "./files";
import { delegateTools } from "./delegate";
import type { ToolContext, ToolDef, ToolOutput } from "./types";

const ALL_TOOLS: ToolDef[] = [
  ...webTools,
  ...codeTools,
  ...noteTools,
  ...calendarTools,
  ...creativeTools,
  ...memoryTools,
  ...fileTools,
  ...delegateTools,
];

const BY_NAME = new Map(ALL_TOOLS.map((t) => [t.name, t]));

export function toolSpecs(names: string[]): ToolSpec[] {
  return names
    .map((n) => BY_NAME.get(n))
    .filter((t): t is ToolDef => Boolean(t))
    .map(({ name, description, parameters }) => ({ name, description, parameters }));
}

export function toolExists(name: string): boolean {
  return BY_NAME.has(name);
}

function validate(def: ToolDef, args: Record<string, unknown>): string | null {
  for (const key of def.parameters.required ?? []) {
    if (args[key] === undefined || args[key] === null || args[key] === "") {
      return `missing required argument "${key}"`;
    }
  }
  for (const [key, spec] of Object.entries(def.parameters.properties)) {
    const v = args[key];
    if (v === undefined || v === null) continue;
    if (spec.type === "string" && typeof v !== "string") return `"${key}" must be a string`;
    if (spec.type === "number" && typeof v !== "number") return `"${key}" must be a number`;
    if (spec.type === "boolean" && typeof v !== "boolean") return `"${key}" must be a boolean`;
    if (spec.enum && !spec.enum.includes(String(v))) return `"${key}" must be one of: ${spec.enum.join(", ")}`;
  }
  return null;
}

export interface ExecutedTool {
  ok: boolean;
  output: ToolOutput;
}

/** Executes a tool call. Never throws; errors come back as `ok: false` text. */
export async function executeTool(name: string, rawArgs: string, ctx: ToolContext): Promise<ExecutedTool> {
  const def = BY_NAME.get(name);
  if (!def) return { ok: false, output: { text: `Error: unknown tool "${name}".` } };

  let args: Record<string, unknown>;
  try {
    const parsed = rawArgs.trim() ? JSON.parse(rawArgs) : {};
    if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) throw new Error("not an object");
    args = parsed as Record<string, unknown>;
  } catch {
    return { ok: false, output: { text: `Error: arguments for ${name} were not valid JSON.` } };
  }

  const problem = validate(def, args);
  if (problem) return { ok: false, output: { text: `Error: ${problem}.` } };

  try {
    const output = await def.run(args, ctx);
    return { ok: true, output };
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    return { ok: false, output: { text: `Error: ${message}` } };
  }
}
