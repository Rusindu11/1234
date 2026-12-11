/**
 * THE GENIE ORCHESTRATOR (SERVER ONLY).
 *
 *  1. Stores lasting facts the user revealed (auto memory).
 *  2. Wish?  → plan → run each step with its specialist → synthesise the result.
 *     Chat?  → the Genie answers directly and may delegate to specialists.
 *  3. Streams every token and progress event to the client as it happens.
 */
import { getLLM } from "../llm";
import type { LLMMessage } from "../llm/types";
import { extractMemories } from "../memory/extract";
import { memoryRepo } from "../store/store";
import { detectLanguage, isWishMessage, stripWishPrefix } from "../util/lang";
import { newId } from "../util/ids";
import type { Attachment, ChatMessage, Lang, StreamEvent, WishPlan, WishStep } from "../types";
import { AGENTS, type SpecialistId } from "./definitions";
import { planWish } from "./planner";
import { runAgent, type RunEnv } from "./runner";

export interface TurnInput {
  message: string;
  history: Array<Pick<ChatMessage, "role" | "content">>;
  attachments: Attachment[];
}

export interface TurnResult {
  provider: string;
  lang: Lang;
}

const MAX_WISH_STEPS = 6;

export async function runGenieTurn(input: TurnInput, emit: (event: StreamEvent) => void): Promise<TurnResult> {
  const llm = getLLM();
  const lang = detectLanguage(input.message);
  const now = new Date();

  // 1. Automatic memory from explicit self-disclosure.
  for (const fact of extractMemories(input.message)) {
    const { memory, created } = await memoryRepo.add({ kind: fact.kind, text: fact.text });
    if (created) emit({ type: "memory", memory });
  }
  const memories = await memoryRepo.list();

  const env: RunEnv = {
    llm,
    emit,
    lang,
    now,
    memories,
    attachments: input.attachments,
    query: input.message,
    onToken: (text) => emit({ type: "token", text }),
  };

  const history: LLMMessage[] = input.history
    .slice(-12)
    .filter((m) => m.role === "user" || m.role === "assistant")
    .map((m) => ({ role: m.role as "user" | "assistant", content: m.content }));

  if (isWishMessage(input.message)) {
    await runWish(input.message, history, env);
  } else {
    await runAgent("genie", [...history, { role: "user", content: input.message }], env);
  }
  return { provider: llm.name, lang };
}

async function runWish(message: string, history: LLMMessage[], env: RunEnv): Promise<void> {
  const goal = stripWishPrefix(message);
  const { emit } = env;

  emit({ type: "agent", agent: "genie", status: "start", label: "Planning your wish" });
  const planned = await planWish(goal, env.llm);
  emit({ type: "agent", agent: "genie", status: "end", label: "Planning your wish" });

  const wish: WishPlan = {
    id: newId("wish"),
    goal,
    status: "running",
    steps: planned.steps.slice(0, MAX_WISH_STEPS),
    createdAt: new Date().toISOString(),
  };
  emit({ type: "wish", plan: wish });

  const finished: string[] = [];
  let anyDone = false;

  for (const step of wish.steps) {
    setStep(step, { status: "running" });
    emit({ type: "wish_step", wishId: wish.id, step: { ...step } });

    const earlier = finished.length ? `\n\nResults of earlier steps:\n${finished.join("\n\n")}` : "";
    const brief = `${step.instruction}\n\nOverall wish from the user: ${goal}${earlier}`;
    try {
      const output = await runAgent(step.agent as SpecialistId, [{ role: "user", content: brief }], env, {
        query: brief,
      });
      setStep(step, { status: "done", output: output.slice(0, 4000) });
      finished.push(`### ${step.title} (${AGENTS[step.agent].label})\n${output.slice(0, 1500)}`);
      anyDone = true;
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      setStep(step, { status: "failed", output: message });
      finished.push(`### ${step.title}: failed (${message})`);
    }
    emit({ type: "wish_step", wishId: wish.id, step: { ...step } });
  }

  wish.status = anyDone ? "done" : "failed";
  emit({ type: "wish", plan: wish });

  // Synthesis: the Genie reads all step results and speaks to the user.
  const summary = wish.steps
    .map((s) => `- ${s.title} [${s.status}]: ${(s.output ?? "").slice(0, 800)}`)
    .join("\n");
  const synthesisPrompt = `My wish: ${goal}\n\nStep results:\n${summary}\n\nTell me, in my language, what was done, what was saved, and what I still need to decide.`;
  await runAgent("genie", [...history, { role: "user", content: synthesisPrompt }], env, {
    tools: [],
    query: goal,
  });
}

function setStep(step: WishStep, patch: Partial<WishStep>) {
  Object.assign(step, patch);
}
