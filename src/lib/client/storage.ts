import type { ChatMessage } from "../types";

/** Browser persistence (localStorage). Only non-secret UI state lives here. */
export interface Settings {
  voiceOutput: boolean;
  voiceInput: boolean;
  autoSend: boolean;
  /** BCP-47 tag for speech recognition. */
  voiceLang: "si-LK" | "en-LK" | "en-US";
  /** Speech rate for output, 0.7–1.3. */
  speechRate: number;
}

export const DEFAULT_SETTINGS: Settings = {
  voiceOutput: false,
  voiceInput: true,
  autoSend: true,
  voiceLang: "si-LK",
  speechRate: 1,
};

const KEYS = {
  messages: "aladdin.messages.v1",
  settings: "aladdin.settings.v1",
} as const;

const MAX_STORED = 200;

export function loadMessages(): ChatMessage[] {
  try {
    const raw = localStorage.getItem(KEYS.messages);
    if (!raw) return [];
    const parsed = JSON.parse(raw) as ChatMessage[];
    // Anything still "pending" from a previous session is no longer streaming.
    return parsed.map((m) => ({ ...m, pending: false })).slice(-MAX_STORED);
  } catch {
    return [];
  }
}

export function saveMessages(messages: ChatMessage[]): void {
  try {
    localStorage.setItem(KEYS.messages, JSON.stringify(messages.slice(-MAX_STORED)));
  } catch {
    /* storage full or disabled: keep working in memory */
  }
}

export function clearMessages(): void {
  localStorage.removeItem(KEYS.messages);
}

export function loadSettings(): Settings {
  try {
    const raw = localStorage.getItem(KEYS.settings);
    return raw ? { ...DEFAULT_SETTINGS, ...(JSON.parse(raw) as Partial<Settings>) } : DEFAULT_SETTINGS;
  } catch {
    return DEFAULT_SETTINGS;
  }
}

export function saveSettings(settings: Settings): void {
  try {
    localStorage.setItem(KEYS.settings, JSON.stringify(settings));
  } catch {
    /* ignore */
  }
}
