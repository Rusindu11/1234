"use client";

import type { ChatMessage } from "@/lib/types";
import { WishCard } from "./WishCard";

/** Every wish the Genie has granted (or is granting), newest first. */
export function WishesPanel({ messages, onOpenChat }: { messages: ChatMessage[]; onOpenChat: () => void }) {
  const wishes = messages
    .filter((m) => m.wish)
    .map((m) => m.wish!)
    .reverse();

  return (
    <div className="space-y-3 px-4 pb-4 pt-3">
      <div className="glass rounded-2xl p-4">
        <h2 className="gold-text font-display text-lg font-bold tracking-wide">Wish log</h2>
        <p className="mt-1 text-xs leading-relaxed text-mist/65">
          Say <span className="text-gold-soft">“I wish…”</span> or <span className="text-gold-soft">“මට මේක කරන්න…”</span> and the
          Genie plans it, hands each step to a specialist, and reports back here.
        </p>
      </div>
      {wishes.length === 0 ? (
        <div className="py-12 text-center text-sm text-mist/55">
          <p>No wishes yet.</p>
          <button onClick={onOpenChat} className="mt-3 rounded-full border border-gold/30 px-4 py-2 text-gold-soft hover:bg-gold/10">
            Make your first wish
          </button>
        </div>
      ) : (
        wishes.map((plan) => <WishCard key={plan.id} plan={plan} />)
      )}
    </div>
  );
}
