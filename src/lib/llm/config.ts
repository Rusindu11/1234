/**
 * Resolves which language model to use from environment variables (pure, testable).
 *
 *  GENIE_LLM_PROVIDER   openai | openrouter | groq | ollama | lmstudio | custom | offline
 *  GENIE_LLM_API_KEY    key for the chosen provider (OPENAI_API_KEY is accepted as a fallback)
 *  GENIE_LLM_BASE_URL   overrides the preset endpoint
 *  GENIE_LLM_MODEL      overrides the preset model
 *  GENIE_LLM_TEMPERATURE / GENIE_LLM_MAX_TOKENS  optional generation settings
 *
 * With no provider and no key the app stays in offline demo mode.
 */

export interface ProviderPreset {
  label: string;
  baseUrl: string;
  model: string;
  keyRequired: boolean;
}

export const PRESETS: Record<string, ProviderPreset> = {
  openai: { label: "OpenAI", baseUrl: "https://api.openai.com/v1", model: "gpt-4o-mini", keyRequired: true },
  openrouter: { label: "OpenRouter", baseUrl: "https://openrouter.ai/api/v1", model: "openai/gpt-4o-mini", keyRequired: true },
  groq: { label: "Groq", baseUrl: "https://api.groq.com/openai/v1", model: "llama-3.3-70b-versatile", keyRequired: true },
  ollama: { label: "Ollama (local)", baseUrl: "http://localhost:11434/v1", model: "qwen2.5:7b", keyRequired: false },
  lmstudio: { label: "LM Studio (local)", baseUrl: "http://localhost:1234/v1", model: "local-model", keyRequired: false },
  custom: { label: "Custom endpoint", baseUrl: "https://api.openai.com/v1", model: "gpt-4o-mini", keyRequired: true },
};

export type LLMConfig =
  | { mode: "offline"; reason: string }
  | {
      mode: "openai";
      provider: string;
      label: string;
      apiKey: string;
      baseUrl: string;
      model: string;
      temperature?: number;
      maxTokens?: number;
    };

export function resolveLLMConfig(env: Record<string, string | undefined> = process.env): LLMConfig {
  const requested = env.GENIE_LLM_PROVIDER?.trim().toLowerCase() || "";
  const apiKey = env.GENIE_LLM_API_KEY?.trim() || env.OPENAI_API_KEY?.trim() || "";

  if (requested === "offline") return { mode: "offline", reason: "GENIE_LLM_PROVIDER=offline" };

  // Auto mode: a key alone means an OpenAI-compatible endpoint.
  const providerName = requested || (apiKey ? "custom" : "");
  if (!providerName) {
    return { mode: "offline", reason: "no GENIE_LLM_API_KEY set" };
  }

  const preset = PRESETS[providerName];
  if (!preset) {
    return { mode: "offline", reason: `unknown GENIE_LLM_PROVIDER "${providerName}"` };
  }
  if (preset.keyRequired && !apiKey) {
    return { mode: "offline", reason: `${preset.label} needs GENIE_LLM_API_KEY` };
  }

  const temperature = parseOptionalNumber(env.GENIE_LLM_TEMPERATURE, 0, 2);
  const maxTokens = parseOptionalNumber(env.GENIE_LLM_MAX_TOKENS, 1, 32_000);

  return {
    mode: "openai",
    provider: providerName,
    label: preset.label,
    apiKey: apiKey || "not-needed",
    baseUrl: env.GENIE_LLM_BASE_URL?.trim() || preset.baseUrl,
    model: env.GENIE_LLM_MODEL?.trim() || preset.model,
    temperature,
    maxTokens: maxTokens === undefined ? undefined : Math.round(maxTokens),
  };
}

function parseOptionalNumber(raw: string | undefined, min: number, max: number): number | undefined {
  if (raw === undefined || raw.trim() === "") return undefined;
  const n = Number(raw);
  return Number.isFinite(n) && n >= min && n <= max ? n : undefined;
}
