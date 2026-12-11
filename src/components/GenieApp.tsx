"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useGenieChat } from "@/hooks/useGenieChat";
import { useOnlineStatus } from "@/hooks/useOnlineStatus";
import { useSettings } from "@/hooks/useSettings";
import { useSpeechOutput, useSpeechRecognition } from "@/hooks/useSpeech";
import { toSpeechText } from "@/lib/client/markdown";
import { detectLanguage } from "@/lib/util/lang";
import type { Attachment, Memory } from "@/lib/types";
import { ChatView } from "./ChatView";
import { Composer } from "./Composer";
import { Header, type HealthInfo } from "./Header";
import { ParticleField } from "./ParticleField";
import { SettingsPanel } from "./SettingsPanel";
import { TabBar, type Tab } from "./TabBar";
import { VaultPanel } from "./VaultPanel";
import { WishesPanel } from "./WishesPanel";

interface Toast {
  id: number;
  text: string;
  tone: "gold" | "error";
}

const MAX_FILE_BYTES = 512 * 1024;

/** The whole app shell: header, tabs, chat, voice, attachments and toasts. */
export function GenieApp() {
  const { settings, update } = useSettings();
  const [tab, setTab] = useState<Tab>("chat");
  const [draft, setDraft] = useState("");
  const [attachments, setAttachments] = useState<Attachment[]>([]);
  const [health, setHealth] = useState<HealthInfo | null>(null);
  const [toasts, setToasts] = useState<Toast[]>([]);
  const toastSeq = useRef(0);
  const settingsRef = useRef(settings);
  settingsRef.current = settings;

  const pushToast = useCallback((text: string, tone: Toast["tone"] = "gold") => {
    const id = ++toastSeq.current;
    setToasts((prev) => [...prev.slice(-2), { id, text, tone }]);
    setTimeout(() => setToasts((prev) => prev.filter((t) => t.id !== id)), 3500);
  }, []);

  const speech = useSpeechOutput();

  const onMemory = useCallback((m: Memory) => pushToast(`Remembered: ${m.text}`), [pushToast]);

  const onReply = useCallback(
    (text: string) => {
      const s = settingsRef.current;
      if (!s.voiceOutput || !text) return;
      const lang = detectLanguage(text) === "en" ? "en-US" : "si-LK";
      speech.speak(toSpeechText(text), { lang, rate: s.speechRate });
    },
    [speech],
  );

  const chat = useGenieChat({ onMemory, onReply });

  const refreshHealth = useCallback(() => {
    fetch("/api/health", { cache: "no-store" })
      .then((r) => (r.ok ? r.json() : null))
      .then((h: HealthInfo | null) => setHealth(h))
      .catch(() => setHealth(null));
  }, []);

  useEffect(() => refreshHealth(), [refreshHealth]);
  const online = useOnlineStatus(refreshHealth);

  const send = useCallback(
    async (text?: string) => {
      const message = (text ?? draft).trim();
      if (!message && attachments.length === 0) return;
      const files = attachments;
      setDraft("");
      setAttachments([]);
      await chat.send(message || "Please read the attached file and help me with it.", files);
    },
    [attachments, chat, draft],
  );

  const mic = useSpeechRecognition({
    lang: settings.voiceLang,
    onInterim: (text) => setDraft(text),
    onFinal: (text) => {
      if (settingsRef.current.autoSend) void send(text);
      else setDraft(text);
    },
  });

  const onAttach = useCallback(
    async (file: File) => {
      if (file.size > MAX_FILE_BYTES) {
        pushToast("That file is larger than 512 KB.", "error");
        return;
      }
      try {
        const content = await file.text();
        const res = await fetch("/api/files", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ name: file.name, content }),
        });
        const json = (await res.json()) as { file?: { id: string; name: string }; error?: string };
        if (!res.ok || !json.file) throw new Error(json.error ?? "upload failed");
        setAttachments((prev) => [...prev, { id: json.file!.id, name: json.file!.name }]);
        pushToast(`Attached ${json.file.name}`);
      } catch (err) {
        pushToast(err instanceof Error ? err.message : "Could not attach the file.", "error");
      }
    },
    [pushToast],
  );

  const wishCount = useMemo(() => chat.messages.filter((m) => m.wish).length, [chat.messages]);

  const toggleMic = useCallback(() => {
    if (mic.listening) mic.stop();
    else mic.start();
  }, [mic]);

  return (
    <div className="genie-bg relative h-dvh overflow-hidden">
      <ParticleField />
      <main className="relative z-10 mx-auto flex h-dvh max-w-2xl flex-col">
        <Header online={online} busy={chat.busy} health={health} speaking={speech.speaking} />

        <div className="no-scrollbar flex-1 overflow-y-auto overscroll-contain" id="genie-scroll">
          {tab === "chat" && (
            <ChatView messages={chat.messages} busy={chat.busy} onSuggest={(s) => void send(s)} />
          )}
          {tab === "wishes" && <WishesPanel messages={chat.messages} onOpenChat={() => setTab("chat")} />}
          {tab === "vault" && <VaultPanel />}
          {tab === "settings" && (
            <SettingsPanel
              settings={settings}
              onChange={update}
              health={health}
              speechInput={mic.supported}
              speechOutput={speech.supported}
              onClear={chat.clear}
            />
          )}
        </div>

        {tab === "chat" && (
          <div className="px-3 pb-2 pt-2">
            {chat.queuedCount > 0 && (
              <p className="mb-2 rounded-xl bg-amber-300/10 px-3 py-1.5 text-center text-[11px] text-amber-200 ring-1 ring-amber-300/25">
                {chat.queuedCount} message{chat.queuedCount > 1 ? "s" : ""} waiting for a connection. They will send automatically.
              </p>
            )}
            <Composer
              value={draft}
              onChange={setDraft}
              onSend={() => void send()}
              disabled={chat.busy}
              attachments={attachments}
              onRemoveAttachment={(id) => setAttachments((prev) => prev.filter((a) => a.id !== id))}
              onAttach={onAttach}
              voice={{
                enabled: settings.voiceInput,
                supported: mic.supported,
                listening: mic.listening,
                onToggle: toggleMic,
              }}
            />
          </div>
        )}

        <TabBar tab={tab} onChange={setTab} wishCount={wishCount} />
      </main>

      <div className="pointer-events-none fixed inset-x-0 top-[max(env(safe-area-inset-top),0.75rem)] z-50 flex flex-col items-center gap-2 px-4">
        {toasts.map((t) => (
          <div
            key={t.id}
            role="status"
            className={`glass rise max-w-md rounded-2xl px-4 py-2 text-center text-xs shadow-xl ${
              t.tone === "error" ? "text-rose-200 ring-1 ring-rose-300/40" : "text-gold-soft"
            }`}
          >
            {t.text}
          </div>
        ))}
      </div>
    </div>
  );
}
