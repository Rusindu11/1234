"use client";

import type { ReactNode } from "react";

import type { HealthInfo } from "./Header";
import type { Settings } from "@/lib/client/storage";

export function SettingsPanel({
  settings,
  onChange,
  health,
  speechInput,
  speechOutput,
  onClear,
}: {
  settings: Settings;
  onChange: (patch: Partial<Settings>) => void;
  health: HealthInfo | null;
  speechInput: boolean;
  speechOutput: boolean;
  onClear: () => void;
}) {
  return (
    <div className="space-y-3 px-4 pb-4 pt-3">
      <div className="glass rounded-2xl p-4">
        <h2 className="gold-text font-display text-lg font-bold tracking-wide">Settings</h2>
        <p className="mt-1 text-xs text-mist/65">Your genie's voice, language and house rules.</p>
      </div>

      <Card title="Voice">
        <Toggle
          label="Speak the Genie's replies"
          hint={speechOutput ? "Uses your device's voices" : "Not supported in this browser"}
          checked={settings.voiceOutput}
          disabled={!speechOutput}
          onChange={(v) => onChange({ voiceOutput: v })}
        />
        <Toggle
          label="Voice input (microphone)"
          hint={speechInput ? "Tap the mic in chat" : "Not supported in this browser"}
          checked={settings.voiceInput}
          disabled={!speechInput}
          onChange={(v) => onChange({ voiceInput: v })}
        />
        <Toggle label="Send automatically after you speak" checked={settings.autoSend} onChange={(v) => onChange({ autoSend: v })} />
        <label className="flex items-center justify-between gap-3 py-2 text-sm">
          <span>Listening language</span>
          <select
            className="rounded-lg border border-white/10 bg-black/30 px-2 py-1.5 text-sm"
            value={settings.voiceLang}
            onChange={(e) => onChange({ voiceLang: e.target.value as Settings["voiceLang"] })}
          >
            <option value="si-LK">සිංහල (si-LK)</option>
            <option value="en-LK">English · Sri Lanka</option>
            <option value="en-US">English · US</option>
          </select>
        </label>
        <label className="block py-2 text-sm">
          <span className="flex justify-between">
            <span>Speaking speed</span>
            <span className="text-mist/60">{settings.speechRate.toFixed(2)}×</span>
          </span>
          <input
            type="range"
            min={0.7}
            max={1.3}
            step={0.05}
            value={settings.speechRate}
            onChange={(e) => onChange({ speechRate: Number(e.target.value) })}
            className="mt-2 w-full accent-yellow-400"
          />
        </label>
      </Card>

      <Card title="Server">
        <Info label="Language model" value={health ? (health.offline ? "Offline demo (no API key)" : health.provider) : "checking…"} />
        <Info label="Web search" value={health?.search === "tavily" ? "Tavily" : "DuckDuckGo instant answers"} />
        <Info label="Image generation" value={health ? (health.imageGeneration ? "Enabled" : "Not configured") : "checking…"} />
        <Info label="Code execution" value={health ? (health.codeExecution ? "JavaScript sandbox" : "Disabled") : "checking…"} />
      </Card>

      <Card title="Privacy">
        <p className="text-xs leading-relaxed text-mist/70">
          Your API keys live only on the server and are never sent to this browser. Memories, notes and calendar events are
          stored on the server data folder you control. The Genie never saves passwords or OTPs. Chat history stays on this device.
        </p>
        <button
          onClick={() => {
            if (window.confirm("Clear this conversation from this device? Your vault is not affected.")) onClear();
          }}
          className="mt-3 w-full rounded-xl border border-rose-300/25 py-2 text-sm text-rose-200 hover:bg-rose-400/10"
        >
          Clear conversation
        </button>
      </Card>

      <p className="pb-2 text-center text-[11px] text-mist/40">Aladdin AI v0.1 · Make a wish, Colombo 🪔</p>
    </div>
  );
}

function Card({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="glass rounded-2xl p-4">
      <h3 className="mb-2 text-xs font-semibold uppercase tracking-[0.18em] text-gold/80">{title}</h3>
      <div className="divide-y divide-white/5">{children}</div>
    </section>
  );
}

function Toggle({
  label,
  hint,
  checked,
  disabled,
  onChange,
}: {
  label: string;
  hint?: string;
  checked: boolean;
  disabled?: boolean;
  onChange: (v: boolean) => void;
}) {
  return (
    <label className={`flex items-center justify-between gap-3 py-2.5 text-sm ${disabled ? "opacity-50" : ""}`}>
      <span>
        {label}
        {hint && <span className="block text-[11px] text-mist/50">{hint}</span>}
      </span>
      <input
        type="checkbox"
        className="peer sr-only"
        checked={checked}
        disabled={disabled}
        onChange={(e) => onChange(e.target.checked)}
      />
      <span className="relative h-6 w-11 shrink-0 rounded-full bg-white/10 ring-1 ring-white/10 transition peer-checked:bg-gold/80 peer-focus-visible:ring-2 peer-focus-visible:ring-gold">
        <span className={`absolute top-0.5 h-5 w-5 rounded-full bg-white shadow transition-all ${checked ? "left-[22px]" : "left-0.5"}`} />
      </span>
    </label>
  );
}

function Info({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex justify-between gap-3 py-2 text-sm">
      <span className="text-mist/70">{label}</span>
      <span className="text-right text-mist">{value}</span>
    </div>
  );
}
