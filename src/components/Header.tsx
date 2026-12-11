"use client";

import { LampOrb } from "./LampOrb";

export interface HealthInfo {
  provider: string;
  offline: boolean;
  search: string;
  imageGeneration: boolean;
  codeExecution: boolean;
}

export function Header({
  online,
  busy,
  health,
  speaking,
}: {
  online: boolean;
  busy: boolean;
  health: HealthInfo | null;
  speaking: boolean;
}) {
  const status = !online
    ? { text: "Offline", tone: "bg-rose-400/15 text-rose-200 ring-rose-300/30" }
    : !health
      ? { text: "Waking up…", tone: "bg-white/5 text-mist/60 ring-white/10" }
      : health.offline
        ? { text: "Demo mode", tone: "bg-amber-300/10 text-amber-200 ring-amber-300/30" }
        : { text: "Connected", tone: "bg-emerald-400/10 text-emerald-200 ring-emerald-300/30" };

  return (
    <header className="glass flex items-center gap-3 rounded-b-3xl px-4 pb-3 pt-[max(env(safe-area-inset-top),0.75rem)]">
      <LampOrb size={44} state={busy ? "thinking" : speaking ? "speaking" : "idle"} />
      <div className="min-w-0 flex-1">
        <h1 className="gold-text font-display text-lg font-bold leading-tight tracking-wider">Aladdin AI</h1>
        <p className="truncate text-[11px] text-mist/55">
          {busy ? "Granting your wish…" : speaking ? "Speaking…" : "සිංහල · English · Singlish"}
        </p>
      </div>
      <span className={`shrink-0 rounded-full px-2.5 py-1 text-[11px] ring-1 ${status.tone}`}>{status.text}</span>
    </header>
  );
}
