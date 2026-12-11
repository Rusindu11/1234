"use client";

import { useEffect, useRef } from "react";
import type { ChatMessage } from "@/lib/types";
import { LampOrb } from "./LampOrb";
import { MessageBubble } from "./MessageBubble";

const SUGGESTIONS = [
  "I wish you could plan my week in Colombo",
  "මට මේක කරන්න: කෝපි ෂොප් එකක් ගැන research කරලා note එකක් ගහන්න",
  "Remember that I love hoppers",
  "Calculate 12*(3+4)",
  "What can you do?",
  "Write a short story about a lamp in Galle",
];

export function ChatView({
  messages,
  busy,
  onSuggest,
}: {
  messages: ChatMessage[];
  busy: boolean;
  onSuggest: (text: string) => void;
}) {
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages]);

  if (!messages.length) {
    return (
      <div className="flex min-h-full flex-col items-center justify-center px-6 py-10 text-center">
        <LampOrb size={150} state={busy ? "thinking" : "idle"} />
        <h1 className="gold-text mt-6 font-display text-3xl font-bold tracking-wide">Your wish is my command</h1>
        <p className="mt-3 max-w-sm text-sm leading-relaxed text-mist/70">
          Speak or type in Sinhala, English or both. I can research, write, code, plan and remember — for you, safely.
        </p>
        <div className="mt-7 flex flex-wrap justify-center gap-2">
          {SUGGESTIONS.map((s) => (
            <button
              key={s}
              onClick={() => onSuggest(s)}
              className="glass rounded-full px-3.5 py-2 text-left text-xs text-mist/85 transition hover:border-gold/40 hover:text-gold-soft active:scale-[0.98]"
            >
              {s}
            </button>
          ))}
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-4 px-4 pb-4 pt-3">
      {messages.map((m) => (
        <MessageBubble key={m.id} message={m} />
      ))}
      <div ref={endRef} />
    </div>
  );
}
