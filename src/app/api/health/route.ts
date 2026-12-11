import { describeLLM } from "@/lib/llm";
import { codeExecutionEnabled } from "@/lib/tools/code";
import { storageName } from "@/lib/store/store";
import { accessMode } from "@/lib/security/access";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

/** GET /api/health — tells the UI which mode is active. Never returns secrets. */
export async function GET(): Promise<Response> {
  const llm = describeLLM();
  return Response.json({
    ok: true,
    provider: llm.provider,
    offline: llm.offline,
    reason: llm.reason,
    endpoint: llm.baseUrl,
    search: process.env.TAVILY_API_KEY ? "tavily" : "duckduckgo",
    imageGeneration: Boolean(process.env.GENIE_IMAGE_API_KEY || process.env.OPENAI_API_KEY),
    codeExecution: codeExecutionEnabled(),
    storage: storageName(),
    access: accessMode(process.env),
  });
}
