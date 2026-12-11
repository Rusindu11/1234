/**
 * Generic agent runner (SERVER ONLY). Every agent — Genie or specialist — is
 * the same loop: call the model, execute any tool calls, feed results back,
 * repeat until the model answers in plain text (or the round budget runs out).
 */
import { buildGeniePrompt } from "../prompts/build-prompt";
import { retrieveMemories } from "../memory/retrieval";
import type { LLMMessage, LLMProvider } from "../llm/types";
import { executeTool, toolSpecs } from "../tools/registry";
import type { AgentId, Attachment, Lang, Memory, StreamEvent } from "../types";
import { AGENTS, type SpecialistId } from "./definitions";
import { detectLanguage } from "../util/lang";

export const MAX_TOOL_ROUNDS = 4;

export interface RunEnv {
  llm: LLMProvider;
  emit: (event: StreamEvent) => void;
  lang: Lang;
  now: Date;
  /** Every stored memory; the runner picks the relevant ones per call. */
  memories: Memory[];
  attachments: Attachment[];
  /** The user's latest message, used for memory retrieval. */
  query: string;
  /** Streams the Genie's tokens to the client. Specialists never stream. */
  onToken?: (text: string) => void;
}

export function systemPromptFor(agent: AgentId, env: RunEnv, query: string): string {
  const relevant = retrieveMemories(query, env.memories, 8, env.now);
  if (agent === "genie") {
    return buildGeniePrompt({
      lang: env.lang,
      now: env.now,
      memories: relevant,
      attachments: env.attachments,
    });
  }
  const def = AGENTS[agent];
  const memories = relevant.length
    ? relevant.map((m) => `- ${m.text}`).join("\n")
    : "- (nothing relevant)";
  const files = env.attachments.length
    ? env.attachments.map((a) => `- ${a.name} (id: ${a.id})`).join("\n")
    : "- (none)";
  return [
    def.role ?? "",
    "",
    `Current time (Asia/Colombo): ${env.now.toISOString()}`,
    `User language: ${env.lang} (reply in the same language mix)`,
    "What you know about the user:",
    memories,
    "Attached files:",
    files,
    "Return a concise final answer for the Genie to present. Do not address the user as a stranger.",
  ].join("\n");
}

/**
 * Runs one agent to completion and returns its final text.
 * Throws only for unrecoverable model failures; tool errors go back to the model.
 */
export async function runAgent(
  agent: AgentId,
  history: LLMMessage[],
  env: RunEnv,
  opts: { tools?: string[]; query?: string } = {},
): Promise<string> {
  const def = AGENTS[agent];
  const query = opts.query ?? env.query;
  const toolNames = opts.tools ?? def.tools;
  const specs = toolSpecs(toolNames);
  const messages: LLMMessage[] = [{ role: "system", content: systemPromptFor(agent, env, query) }, ...history];

  env.emit({ type: "agent", agent, status: "start", label: def.label });
  let finalText = "";
  try {
    for (let round = 0; round <= MAX_TOOL_ROUNDS; round++) {
      const result = await env.llm.complete(
        { purpose: agent === "genie" ? "chat" : "agent", agent, messages, tools: specs },
        agent === "genie" ? env.onToken : undefined,
      );
      finalText = result.content.trim();
      if (!result.toolCalls.length) break;

      messages.push({ role: "assistant", content: result.content || null, tool_calls: result.toolCalls });
      for (const call of result.toolCalls) {
        env.emit({ type: "tool", agent, tool: call.name, status: "start", id: call.id });
        const exec = await executeTool(call.name, call.arguments, {
          agent,
          lang: env.lang,
          now: env.now,
          attachments: env.attachments,
          delegate: agent === "genie" ? (sub, task) => delegate(sub, task, env) : undefined,
        });
        if (exec.output.memory) env.emit({ type: "memory", memory: exec.output.memory });
        env.emit({
          type: "tool",
          agent,
          tool: call.name,
          status: exec.ok ? "end" : "error",
          id: call.id,
          summary: exec.output.text.slice(0, 240),
          artifactUrl: exec.output.artifactUrl,
        });
        messages.push({ role: "tool", tool_call_id: call.id, name: call.name, content: exec.output.text });
      }
      if (round === MAX_TOOL_ROUNDS) finalText = finalText || "I've used all my tool steps for this request.";
    }
    env.emit({ type: "agent", agent, status: "end", label: def.label });
    return finalText;
  } catch (err) {
    env.emit({ type: "agent", agent, status: "end", label: def.label });
    throw err;
  }
}

/** The Genie's delegate tool: runs a specialist with a fresh, non-streaming environment. */
export function delegate(agent: SpecialistId, task: string, env: RunEnv): Promise<string> {
  return runAgent(agent, [{ role: "user", content: task }], { ...env, onToken: undefined, query: task, lang: detectLanguage(task) }, {
    query: task,
  });
}
