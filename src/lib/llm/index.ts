/**
 * Chooses the language-model provider from environment variables (SERVER ONLY).
 *
 *  GENIE_LLM_PROVIDER=openai|offline  — force a provider (optional)
 *  GENIE_LLM_API_KEY / OPENAI_API_KEY  — enables the OpenAI-compatible provider
 *  GENIE_LLM_BASE_URL, GENIE_LLM_MODEL — endpoint and model (defaults: OpenAI, gpt-4o-mini)
 *
 * Without a key the app runs in offline demo mode.
 */
import { OfflineProvider } from "./offline";
import { OpenAICompatibleProvider } from "./openai";
import type { LLMProvider } from "./types";

let cached: LLMProvider | null = null;

export function getLLM(): LLMProvider {
  if (cached) return cached;
  const forced = process.env.GENIE_LLM_PROVIDER?.trim().toLowerCase();
  const apiKey = process.env.GENIE_LLM_API_KEY?.trim() || process.env.OPENAI_API_KEY?.trim() || "";

  if (forced === "offline" || (!forced && !apiKey)) {
    cached = new OfflineProvider();
  } else {
    cached = new OpenAICompatibleProvider({
      apiKey,
      baseUrl: process.env.GENIE_LLM_BASE_URL?.trim() || "https://api.openai.com/v1",
      model: process.env.GENIE_LLM_MODEL?.trim() || "gpt-4o-mini",
    });
  }
  return cached;
}

export type { LLMProvider, LLMMessage, LLMRequest, LLMResult, LLMToolCall, ToolSpec } from "./types";
