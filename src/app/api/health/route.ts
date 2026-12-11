import { getLLM } from "@/lib/llm";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

/** GET /api/health — tells the UI which mode is active. Never returns secrets. */
export async function GET(): Promise<Response> {
  const llm = getLLM();
  return Response.json({
    ok: true,
    provider: llm.name,
    offline: llm.name === "offline-demo",
    search: process.env.TAVILY_API_KEY ? "tavily" : "duckduckgo",
    imageGeneration: Boolean(process.env.GENIE_IMAGE_API_KEY || process.env.OPENAI_API_KEY),
    codeExecution: process.env.GENIE_ENABLE_CODE_EXEC !== "false",
  });
}
