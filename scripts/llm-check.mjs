#!/usr/bin/env node
/**
 * Smoke-tests your language model configuration BEFORE you rely on it.
 *
 *   GENIE_LLM_PROVIDER=openrouter GENIE_LLM_API_KEY=... npm run llm:check
 *
 * It checks, in order:
 *   1. the endpoint answers a streamed chat request,
 *   2. the model can call a tool (the Genie depends on this),
 *   3. the model answers in Sinhala / Singlish when asked.
 * Your key is never printed.
 */
const PRESETS = {
  openai: "https://api.openai.com/v1",
  openrouter: "https://openrouter.ai/api/v1",
  groq: "https://api.groq.com/openai/v1",
  ollama: "http://localhost:11434/v1",
  lmstudio: "http://localhost:1234/v1",
  custom: "https://api.openai.com/v1",
};

const provider = (process.env.GENIE_LLM_PROVIDER || (process.env.GENIE_LLM_API_KEY ? "custom" : "")).toLowerCase();
const key = process.env.GENIE_LLM_API_KEY || process.env.OPENAI_API_KEY || "";
const baseUrl = (process.env.GENIE_LLM_BASE_URL || PRESETS[provider] || "").replace(/\/$/, "");
const model = process.env.GENIE_LLM_MODEL || (provider === "openrouter" ? "openai/gpt-4o-mini" : provider === "groq" ? "llama-3.3-70b-versatile" : provider === "ollama" ? "qwen2.5:7b" : "gpt-4o-mini");

if (!provider || !(provider in PRESETS) || !baseUrl) {
  console.error("Set GENIE_LLM_PROVIDER to one of: " + Object.keys(PRESETS).join(", "));
  process.exit(1);
}
if (!key && !["ollama", "lmstudio"].includes(provider)) {
  console.error("GENIE_LLM_API_KEY is required for provider " + provider);
  process.exit(1);
}

const TOOLS = [
  {
    type: "function",
    function: {
      name: "calculate",
      description: "Evaluate an arithmetic expression exactly.",
      parameters: {
        type: "object",
        properties: { expression: { type: "string", description: "e.g. 12*(3+4)" } },
        required: ["expression"],
      },
    },
  },
];

async function call(messages, tools) {
  const started = Date.now();
  const res = await fetch(`${baseUrl}/chat/completions`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "text/event-stream", ...(key ? { Authorization: `Bearer ${key}` } : {}) },
    body: JSON.stringify({ model, messages, stream: true, ...(tools ? { tools, tool_choice: "auto" } : {}) }),
    signal: AbortSignal.timeout(90_000),
  });
  if (!res.ok) throw new Error(`HTTP ${res.status}: ${(await res.text()).slice(0, 200).replaceAll(key, "***")}`);

  let text = "";
  const calls = new Map();
  const decoder = new TextDecoder();
  let buffer = "";
  for await (const part of res.body) {
    buffer += decoder.decode(part, { stream: true });
    let nl;
    while ((nl = buffer.indexOf("\n")) >= 0) {
      const line = buffer.slice(0, nl).trim();
      buffer = buffer.slice(nl + 1);
      if (!line.startsWith("data:")) continue;
      const data = line.slice(5).trim();
      if (!data || data === "[DONE]") continue;
      const json = JSON.parse(data);
      if (json.error) throw new Error(`stream error: ${json.error.message ?? json.error}`);
      const d = json.choices?.[0]?.delta ?? {};
      if (d.content) text += d.content;
      for (const tc of d.tool_calls ?? []) {
        const k = tc.index ?? 0;
        const cur = calls.get(k) ?? { name: "", arguments: "" };
        if (tc.function?.name) cur.name += tc.function.name;
        if (tc.function?.arguments) cur.arguments += tc.function.arguments;
        calls.set(k, cur);
      }
    }
  }
  return { text, calls: [...calls.values()].filter((c) => c.name), ms: Date.now() - started };
}

const results = [];
const check = async (name, fn) => {
  try {
    const detail = await fn();
    results.push(true);
    console.log(`PASS  ${name}${detail ? `  — ${detail}` : ""}`);
  } catch (err) {
    results.push(false);
    console.log(`FAIL  ${name}  — ${err.message}`);
  }
};

console.log(`Provider: ${provider}  Model: ${model}  Endpoint: ${new URL(baseUrl).host}`);

await check("streamed chat", async () => {
  const r = await call([{ role: "user", content: "Reply with the single word: ready" }]);
  if (!r.text.trim()) throw new Error("empty reply");
  return `${r.ms} ms, reply "${r.text.trim().slice(0, 40)}"`;
});

await check("tool calling", async () => {
  const r = await call([{ role: "user", content: "Use the calculate tool to compute 12*(3+4)." }], TOOLS);
  const c = r.calls[0];
  if (!c || c.name !== "calculate") throw new Error("model did not call the calculate tool");
  JSON.parse(c.arguments || "{}");
  return `${r.ms} ms, args ${c.arguments}`;
});

await check("Sinhala / Singlish reply", async () => {
  const r = await call([
    { role: "system", content: "Reply in the same language mix as the user. Keep it under 20 words." },
    { role: "user", content: "ආයුබෝවන්! ඔයා කොහොමද? Oyata mokada karanna puluwan?" },
  ]);
  if (!r.text.trim()) throw new Error("empty reply");
  return `${r.ms} ms, reply "${r.text.trim().slice(0, 80)}"`;
});

const passed = results.filter(Boolean).length;
console.log(`\n${passed}/${results.length} checks passed.`);
process.exit(passed === results.length ? 0 : 1);
