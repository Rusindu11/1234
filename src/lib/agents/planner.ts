/**
 * Wish planner (SERVER ONLY). Asks the model for a JSON plan, validates it with
 * zod, and falls back to the keyword planner when the model's output is unusable.
 */
import { z } from "zod";
import { PLANNER_SYSTEM_PROMPT } from "../prompts/planner-prompt";
import type { LLMProvider } from "../llm/types";
import { newId } from "../util/ids";
import type { WishStep } from "../types";
import { heuristicPlan, type PlannedStep } from "./heuristics";

const PlanSchema = z.object({
  goal: z.string().min(1).max(300),
  steps: z
    .array(
      z.object({
        agent: z.enum(["research", "coding", "creative", "task"]),
        title: z.string().min(1).max(80),
        instruction: z.string().min(1).max(2000),
      }),
    )
    .min(1)
    .max(6),
});

/** Extracts the first JSON object from a model reply (tolerates stray prose). */
export function parseJsonObject(text: string): unknown {
  const start = text.indexOf("{");
  const end = text.lastIndexOf("}");
  if (start < 0 || end <= start) throw new Error("no JSON object found");
  return JSON.parse(text.slice(start, end + 1));
}

export interface PlanResult {
  goal: string;
  steps: WishStep[];
  source: "llm" | "heuristic";
}

export async function planWish(goal: string, llm: LLMProvider): Promise<PlanResult> {
  let planned: PlannedStep[] | null = null;
  let goalText = goal;
  try {
    const res = await llm.complete({
      purpose: "plan",
      agent: "genie",
      messages: [
        { role: "system", content: PLANNER_SYSTEM_PROMPT },
        { role: "user", content: `GOAL:\n${goal}` },
      ],
    });
    const parsed = PlanSchema.parse(parseJsonObject(res.content));
    planned = parsed.steps;
    goalText = parsed.goal;
    return toResult(goalText, planned, "llm");
  } catch {
    return toResult(goal, heuristicPlan(goal), "heuristic");
  }
}

function toResult(goal: string, planned: PlannedStep[], source: PlanResult["source"]): PlanResult {
  return {
    goal,
    source,
    steps: planned.slice(0, 6).map((s) => ({
      id: newId("step"),
      agent: s.agent,
      title: s.title,
      instruction: s.instruction,
      status: "pending",
    })),
  };
}
