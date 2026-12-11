/**
 * Picks the language-model provider from the environment (SERVER ONLY).
 * Selection rules live in `./config.ts`; this file only builds the provider.
 */
import { resolveLLMConfig, type LLMConfig } from "./config";
import { OfflineProvider } from "./offline";
import { OpenAICompatibleProvider } from "./openai";
import type { LLMProvider } from "./types";

let cached: { provider: LLMProvider; config: LLMConfig } | null = null;

function load() {
  if (!cached) {
    const config = resolveLLMConfig();
    const provider: LLMProvider =
      config.mode === "offline"
        ? new OfflineProvider()
        : new OpenAICompatibleProvider({
            apiKey: config.apiKey,
            baseUrl: config.baseUrl,
            model: config.model,
            temperature: config.temperature,
            maxTokens: config.maxTokens,
          });
    cached = { provider, config };
  }
  return cached;
}

export function getLLM(): LLMProvider {
  return load().provider;
}

/** Non-secret description of the active provider, for the health endpoint and UI. */
export function describeLLM(): { provider: string; offline: boolean; reason?: string; baseUrl?: string } {
  const { provider, config } = load();
  if (config.mode === "offline") return { provider: provider.name, offline: true, reason: config.reason };
  let host: string | undefined;
  try {
    host = new URL(config.baseUrl).host;
  } catch {
    host = "invalid GENIE_LLM_BASE_URL";
  }
  return { provider: `${config.label} · ${config.model}`, offline: false, baseUrl: host };
}

export type { LLMProvider, LLMMessage, LLMRequest, LLMResult, LLMToolCall, ToolSpec } from "./types";
