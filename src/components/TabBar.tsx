"use client";

import type { ReactNode } from "react";

export type Tab = "chat" | "wishes" | "vault" | "settings";

const TABS: Array<{ id: Tab; label: string; icon: ReactNode }> = [
  {
    id: "chat",
    label: "Genie",
    icon: (
      <path d="M4 5h16v11H9l-5 4V5z" />
    ),
  },
  {
    id: "wishes",
    label: "Wishes",
    icon: (
      <path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8L12 3zM19 16l.8 2.2L22 19l-2.2.8L19 22l-.8-2.2L16 19l2.2-.8L19 16z" />
    ),
  },
  {
    id: "vault",
    label: "Vault",
    icon: (
      <path d="M6 3h11a2 2 0 0 1 2 2v14H8a2 2 0 0 0-2 2V3zM6 3v16M10 8h6M10 12h6" />
    ),
  },
  {
    id: "settings",
    label: "Settings",
    icon: (
      <path d="M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z" />
    ),
  },
];

export function TabBar({ tab, onChange, wishCount }: { tab: Tab; onChange: (t: Tab) => void; wishCount: number }) {
  return (
    <nav className="glass safe-bottom grid grid-cols-4 rounded-t-3xl px-2 pt-2" aria-label="Main">
      {TABS.map((t) => {
        const active = tab === t.id;
        return (
          <button
            key={t.id}
            onClick={() => onChange(t.id)}
            aria-current={active ? "page" : undefined}
            className={`relative flex flex-col items-center gap-1 rounded-2xl py-1.5 text-[11px] transition ${
              active ? "text-gold-soft" : "text-mist/55 hover:text-mist"
            }`}
          >
            <span className={`grid h-8 w-12 place-items-center rounded-full transition ${active ? "bg-gold/15 ring-1 ring-gold/30" : ""}`}>
              <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinejoin="round" strokeLinecap="round" aria-hidden>
                {t.icon}
              </svg>
            </span>
            {t.label}
            {t.id === "wishes" && wishCount > 0 && (
              <span className="absolute right-4 top-0 rounded-full bg-ember px-1.5 text-[10px] font-semibold text-night">{wishCount}</span>
            )}
          </button>
        );
      })}
    </nav>
  );
}
