"use client";

import type { WishPlan, WishStep } from "@/lib/types";
import { AGENT_STYLE } from "./ActivityList";

const STEP_ICON: Record<WishStep["status"], string> = {
  pending: "○",
  running: "◌",
  done: "✓",
  failed: "✕",
};

/** A wish as a card: goal, progress, and each agent's step with its result. */
export function WishCard({ plan }: { plan: WishPlan }) {
  const done = plan.steps.filter((s) => s.status === "done").length;
  const pct = plan.steps.length ? Math.round(((done + plan.steps.filter((s) => s.status === "failed").length) / plan.steps.length) * 100) : 0;
  const headline =
    plan.status === "done" ? "Wish granted" : plan.status === "failed" ? "The wish faltered" : "Granting your wish…";

  return (
    <section className="glass mt-3 overflow-hidden rounded-2xl p-3.5">
      <header className="mb-2 flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="text-[10px] uppercase tracking-[0.2em] text-gold/80">✦ {headline}</p>
          <p className="mt-0.5 text-sm font-medium text-mist">{plan.goal}</p>
        </div>
        <span className="shrink-0 text-xs text-mist/60">
          {done}/{plan.steps.length}
        </span>
      </header>
      <div className="mb-3 h-1.5 w-full overflow-hidden rounded-full bg-white/10">
        <div
          className="h-full rounded-full bg-gradient-to-r from-gold-soft via-gold to-ember transition-all duration-500"
          style={{ width: `${pct}%` }}
        />
      </div>
      <ol className="space-y-2">
        {plan.steps.map((step, i) => {
          const style = AGENT_STYLE[step.agent];
          return (
            <li key={step.id} className="flex gap-2.5">
              <span
                className={`mt-0.5 grid h-5 w-5 shrink-0 place-items-center rounded-full text-[11px] ring-1 ${
                  step.status === "done"
                    ? "bg-emerald-400/20 text-emerald-200 ring-emerald-300/40"
                    : step.status === "failed"
                      ? "bg-rose-400/20 text-rose-200 ring-rose-300/40"
                      : step.status === "running"
                        ? "animate-pulse bg-gold/20 text-gold ring-gold/50"
                        : "text-mist/50 ring-white/15"
                }`}
                aria-label={step.status}
              >
                {STEP_ICON[step.status]}
              </span>
              <div className="min-w-0 flex-1">
                <p className="text-sm text-mist">
                  <span className="mr-1 text-mist/50">{i + 1}.</span>
                  {step.title}
                  <span className={`ml-2 rounded-full px-1.5 py-0.5 text-[10px] ring-1 ${style.tint}`}>{style.label}</span>
                </p>
                {step.output && step.status !== "running" && (
                  <details className="mt-1 text-xs text-mist/65">
                    <summary className="cursor-pointer select-none hover:text-gold-soft">
                      {step.status === "failed" ? "what went wrong" : "result"}
                    </summary>
                    <p className="mt-1 max-h-48 overflow-auto whitespace-pre-wrap rounded-lg bg-black/25 p-2">{step.output}</p>
                  </details>
                )}
              </div>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
