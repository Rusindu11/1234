"use client";

import { useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import type { Attachment } from "@/lib/types";

export function Composer({
  value,
  onChange,
  onSend,
  disabled,
  attachments,
  onRemoveAttachment,
  onAttach,
  voice,
}: {
  value: string;
  onChange: (v: string) => void;
  onSend: () => void;
  disabled: boolean;
  attachments: Attachment[];
  onRemoveAttachment: (id: string) => void;
  onAttach: (file: File) => Promise<void>;
  voice: { enabled: boolean; supported: boolean; listening: boolean; onToggle: () => void };
}) {
  const fileRef = useRef<HTMLInputElement>(null);
  const [uploading, setUploading] = useState(false);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!disabled && (value.trim() || attachments.length)) onSend();
  };

  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      submit(e as unknown as FormEvent);
    }
  };

  const handleFile = async (file: File | undefined) => {
    if (!file) return;
    setUploading(true);
    try {
      await onAttach(file);
    } finally {
      setUploading(false);
      if (fileRef.current) fileRef.current.value = "";
    }
  };

  return (
    <form onSubmit={submit} className="glass rounded-3xl p-2 shadow-2xl shadow-black/50">
      {attachments.length > 0 && (
        <div className="mb-2 flex flex-wrap gap-1.5 px-1">
          {attachments.map((a) => (
            <span key={a.id} className="inline-flex items-center gap-1 rounded-full bg-gold/10 py-0.5 pl-2.5 pr-1 text-xs text-gold-soft ring-1 ring-gold/25">
              📎 {a.name}
              <button type="button" onClick={() => onRemoveAttachment(a.id)} className="grid h-4 w-4 place-items-center rounded-full hover:bg-white/10" aria-label={`Remove ${a.name}`}>
                ×
              </button>
            </span>
          ))}
        </div>
      )}
      <div className="flex items-end gap-1.5">
        <button
          type="button"
          onClick={() => fileRef.current?.click()}
          disabled={uploading}
          className="grid h-11 w-11 shrink-0 place-items-center rounded-2xl text-mist/70 transition hover:bg-white/5 hover:text-gold-soft disabled:opacity-40"
          aria-label="Attach a text file"
          title="Attach a text file (.txt, .md, .csv, .json, code)"
        >
          {uploading ? <span className="h-3 w-3 animate-ping rounded-full bg-gold" /> : <PaperclipIcon />}
        </button>
        <input
          ref={fileRef}
          type="file"
          className="hidden"
          accept=".txt,.md,.csv,.json,.js,.ts,.tsx,.jsx,.py,.html,.css,.xml,.log,.yaml,.yml"
          onChange={(e) => void handleFile(e.target.files?.[0])}
        />

        <textarea
          value={value}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={onKey}
          rows={1}
          placeholder={voice.listening ? "Listening… / අහගෙන ඉන්නවා…" : "Make a wish… / ආශාවක් කියන්න…"}
          className="no-scrollbar max-h-36 min-h-11 flex-1 resize-none bg-transparent px-2 py-2.5 text-[15px] leading-relaxed text-mist placeholder:text-mist/40 focus:outline-none"
          enterKeyHint="send"
          autoCapitalize="sentences"
          lang="si"
          aria-label="Message to Aladdin AI"
        />

        {voice.enabled && voice.supported && (
          <button
            type="button"
            onClick={voice.onToggle}
            className={`grid h-11 w-11 shrink-0 place-items-center rounded-2xl transition ${
              voice.listening ? "pulse-ring bg-gold text-night" : "text-mist/70 hover:bg-white/5 hover:text-gold-soft"
            }`}
            aria-label={voice.listening ? "Stop listening" : "Speak your wish"}
            aria-pressed={voice.listening}
          >
            <MicIcon />
          </button>
        )}

        <button
          type="submit"
          disabled={disabled || (!value.trim() && attachments.length === 0)}
          className="gold-button grid h-11 w-11 shrink-0 place-items-center rounded-2xl transition active:scale-95 disabled:cursor-not-allowed"
          aria-label="Send wish"
        >
          <SendIcon />
        </button>
      </div>
    </form>
  );
}

function PaperclipIcon() {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <path d="M21.4 11.1 12.2 20.3a6 6 0 0 1-8.5-8.5l9.2-9.2a4 4 0 0 1 5.7 5.7l-9.2 9.2a2 2 0 0 1-2.8-2.8l8.5-8.5" />
    </svg>
  );
}
function MicIcon() {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden>
      <rect x="9" y="3" width="6" height="12" rx="3" />
      <path d="M5 11a7 7 0 0 0 14 0M12 18v3" />
    </svg>
  );
}
function SendIcon() {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <path d="M12 19V5M5 12l7-7 7 7" />
    </svg>
  );
}
