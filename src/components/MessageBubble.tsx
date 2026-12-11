"use client";

import { memo } from "react";
import { renderMarkdown } from "@/lib/client/markdown";
import type { ChatMessage } from "@/lib/types";
import { ActivityList } from "./ActivityList";
import { WishCard } from "./WishCard";

function MessageBubbleImpl({ message }: { message: ChatMessage }) {
  if (message.role === "user") {
    return (
      <div className="rise flex justify-end">
        <div className="bubble-user max-w-[85%] rounded-2xl rounded-br-md px-4 py-2.5 text-[15px] leading-relaxed text-white shadow-lg shadow-violet-950/50">
          <p className="whitespace-pre-wrap break-words">{message.content}</p>
          {message.attachments?.length ? (
            <div className="mt-1.5 flex flex-wrap gap-1.5">
              {message.attachments.map((a) => (
                <span key={a.id} className="rounded-full bg-black/25 px-2 py-0.5 text-[11px] text-amber-100">
                  📎 {a.name}
                </span>
              ))}
            </div>
          ) : null}
          {message.pending && <p className="mt-1 text-[11px] text-amber-200/80">Saved — will send when you're online</p>}
        </div>
      </div>
    );
  }

  const isWaiting = message.pending && !message.content;
  return (
    <div className="rise flex items-start gap-2.5">
      <div className="mt-1 grid h-7 w-7 shrink-0 place-items-center rounded-full bg-gold/15 text-sm ring-1 ring-gold/30" aria-hidden>
        🪔
      </div>
      <div className={`bubble-genie min-w-0 max-w-[88%] flex-1 rounded-2xl rounded-bl-md px-4 py-3 text-[15px] text-mist ${message.error ? "ring-1 ring-rose-400/40" : ""}`}>
        {message.activity?.length ? <ActivityList items={message.activity} /> : null}
        {isWaiting ? (
          <p className="shimmer-text text-sm">The genie is thinking…</p>
        ) : (
          <div className="leading-relaxed">{renderMarkdown(message.content)}</div>
        )}
        {message.wish && <WishCard plan={message.wish} />}
        {message.offline && (
          <p className="mt-2 inline-flex items-center gap-1 rounded-full bg-amber-300/10 px-2 py-0.5 text-[11px] text-amber-200 ring-1 ring-amber-300/25">
            offline reply
          </p>
        )}
      </div>
    </div>
  );
}

export const MessageBubble = memo(MessageBubbleImpl);
