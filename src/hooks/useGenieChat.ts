"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { readNdjson } from "@/lib/client/ndjson";
import { offlineReply } from "@/lib/client/offline-reply";
import { loadMessages, saveMessages, clearMessages } from "@/lib/client/storage";
import { t } from "@/lib/i18n/phrases";
import { detectLanguage } from "@/lib/util/lang";
import { newId } from "@/lib/util/ids";
import type { Attachment, ChatMessage, Memory, StreamEvent, ToolActivity, WishPlan } from "@/lib/types";

const HISTORY_LIMIT = 20;

export interface GenieChat {
  messages: ChatMessage[];
  busy: boolean;
  send: (text: string, attachments?: Attachment[]) => Promise<void>;
  clear: () => void;
  queuedCount: number;
}

/**
 * Owns the conversation: streams /api/chat, applies every event to the
 * assistant message, persists history, and queues messages while offline.
 */
export function useGenieChat(opts: {
  onMemory?: (memory: Memory) => void;
  onReply?: (text: string) => void;
}): GenieChat {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [busy, setBusy] = useState(false);
  const [ready, setReady] = useState(false);
  const messagesRef = useRef<ChatMessage[]>([]);
  const optsRef = useRef(opts);
  optsRef.current = opts;
  const flushingRef = useRef(false);

  useEffect(() => {
    const loaded = loadMessages();
    messagesRef.current = loaded;
    setMessages(loaded);
    setReady(true);
  }, []);

  useEffect(() => {
    messagesRef.current = messages;
    if (ready) saveMessages(messages);
  }, [messages, ready]);

  const patch = useCallback((id: string, fn: (m: ChatMessage) => ChatMessage) => {
    setMessages((prev) => prev.map((m) => (m.id === id ? fn(m) : m)));
  }, []);

  /** Streams one turn from the server into a new assistant message. */
  const streamTurn = useCallback(
    async (userMsg: ChatMessage, history: ChatMessage[]) => {
      const assistantId = newId("msg");
      setMessages((prev) => [
        ...prev,
        { id: assistantId, role: "assistant", content: "", createdAt: new Date().toISOString(), activity: [], pending: true },
      ]);
      setBusy(true);

      const apply = (ev: StreamEvent) => {
        switch (ev.type) {
          case "token":
            patch(assistantId, (m) => ({ ...m, content: m.content + ev.text }));
            break;
          case "agent":
            patch(assistantId, (m) => {
              const activity = [...(m.activity ?? [])];
              if (ev.status === "start") {
                activity.push({ id: newId("act"), kind: "agent", agent: ev.agent, tool: ev.label, status: "running" });
              } else {
                let idx = -1;
                for (let i = activity.length - 1; i >= 0; i--) {
                  if (activity[i].kind === "agent" && activity[i].agent === ev.agent && activity[i].status === "running") {
                    idx = i;
                    break;
                  }
                }
                if (idx >= 0) activity[idx] = { ...activity[idx], status: "done" };
              }
              return { ...m, activity };
            });
            break;
          case "tool":
            patch(assistantId, (m) => {
              const activity: ToolActivity[] = [...(m.activity ?? [])];
              if (ev.status === "start") {
                activity.push({ id: ev.id, kind: "tool", agent: ev.agent, tool: ev.tool, status: "running" });
              } else {
                const idx = activity.findIndex((a) => a.id === ev.id);
                const next: ToolActivity = {
                  id: ev.id,
                  kind: "tool",
                  agent: ev.agent,
                  tool: ev.tool,
                  status: ev.status === "end" ? "done" : "failed",
                  summary: ev.summary,
                  artifactUrl: ev.artifactUrl,
                };
                if (idx >= 0) activity[idx] = next;
                else activity.push(next);
              }
              return { ...m, activity };
            });
            break;
          case "wish":
            patch(assistantId, (m) => ({ ...m, wish: ev.plan as WishPlan }));
            break;
          case "wish_step":
            patch(assistantId, (m) => {
              if (!m.wish) return m;
              const steps = m.wish.steps.map((s) => (s.id === ev.step.id ? ev.step : s));
              return { ...m, wish: { ...m.wish, steps } };
            });
            break;
          case "memory":
            optsRef.current.onMemory?.(ev.memory);
            break;
          case "error":
            patch(assistantId, (m) => ({
              ...m,
              error: true,
              content: m.content ? `${m.content}\n\n${ev.message}` : ev.message,
            }));
            break;
          case "done":
            break;
        }
      };

      try {
        const res = await fetch("/api/chat", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            message: userMsg.content,
            history: history.slice(-HISTORY_LIMIT).map((m) => ({ role: m.role, content: m.content })),
            attachmentIds: userMsg.attachments?.map((a) => a.id),
          }),
        });
        if (!res.ok) throw new Error(`server ${res.status}`);
        for await (const ev of readNdjson(res)) apply(ev);
      } catch {
        // Network failure mid-turn: answer locally and keep the message queued.
        const { reply } = offlineReply(userMsg.content);
        patch(assistantId, (m) => ({
          ...m,
          offline: true,
          content: m.content || reply,
        }));
        patch(userMsg.id, (m) => ({ ...m, pending: true }));
      } finally {
        let finalText = "";
        setMessages((prev) =>
          prev.map((m) => {
            if (m.id !== assistantId) return m;
            finalText = m.content || t(detectLanguage(userMsg.content), "fallback");
            return { ...m, pending: false, content: finalText || m.content };
          }),
        );
        setBusy(false);
        optsRef.current.onReply?.(finalText);
      }
    },
    [patch],
  );

  const send = useCallback(
    async (text: string, attachments: Attachment[] = []) => {
      const trimmed = text.trim();
      if (!trimmed || busy) return;
      const history = messagesRef.current;
      const userMsg: ChatMessage = {
        id: newId("msg"),
        role: "user",
        content: trimmed,
        createdAt: new Date().toISOString(),
        attachments: attachments.length ? attachments : undefined,
      };

      if (typeof navigator !== "undefined" && !navigator.onLine) {
        // Offline: store the message, answer what we can, and queue the rest.
        const { reply, queued } = offlineReply(trimmed);
        const reply_msg: ChatMessage = {
          id: newId("msg"),
          role: "assistant",
          content: reply,
          createdAt: new Date().toISOString(),
          offline: true,
        };
        setMessages((prev) => [...prev, { ...userMsg, pending: queued }, reply_msg]);
        return;
      }

      setMessages((prev) => [...prev, userMsg]);
      await streamTurn(userMsg, history);
    },
    [busy, streamTurn],
  );

  /** When the connection returns, send every queued message in order. */
  const flushQueue = useCallback(async () => {
    if (flushingRef.current) return;
    flushingRef.current = true;
    try {
      const queued = messagesRef.current.filter((m) => m.role === "user" && m.pending);
      for (const q of queued) {
        setMessages((prev) => prev.map((m) => (m.id === q.id ? { ...m, pending: false } : m)));
        await streamTurn({ ...q, pending: false }, messagesRef.current.filter((m) => m.id !== q.id));
      }
    } finally {
      flushingRef.current = false;
    }
  }, [streamTurn]);

  // Auto-flush when the browser reports the connection is back.
  useEffect(() => {
    const onOnline = () => void flushQueue();
    window.addEventListener("online", onOnline);
    return () => window.removeEventListener("online", onOnline);
  }, [flushQueue]);

  const clear = useCallback(() => {
    clearMessages();
    messagesRef.current = [];
    setMessages([]);
  }, []);

  return {
    messages,
    busy,
    send,
    clear,
    queuedCount: messages.filter((m) => m.role === "user" && m.pending).length,
  };
}
