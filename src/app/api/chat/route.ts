import { z } from "zod";
import { runGenieTurn } from "@/lib/agents/orchestrator";
import { fileRepo } from "@/lib/store/store";
import { ndjsonResponse } from "@/lib/stream";
import type { Attachment } from "@/lib/types";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const Body = z.object({
  message: z.string().trim().min(1).max(8000),
  history: z
    .array(z.object({ role: z.enum(["user", "assistant", "system"]), content: z.string().max(12000) }))
    .max(40)
    .default([]),
  attachmentIds: z.array(z.string().regex(/^file_[a-f0-9]+$/)).max(5).optional(),
});

/** POST /api/chat — streams NDJSON events for one Genie turn. */
export async function POST(req: Request): Promise<Response> {
  let body: z.infer<typeof Body>;
  try {
    body = Body.parse(await req.json());
  } catch {
    return Response.json({ error: "Invalid request" }, { status: 400 });
  }

  const files = await fileRepo.list();
  const attachments: Attachment[] = (body.attachmentIds ?? [])
    .map((id) => files.find((f) => f.id === id))
    .filter((f): f is NonNullable<typeof f> => Boolean(f))
    .map((f) => ({ id: f.id, name: f.name }));

  return ndjsonResponse(async (emit) => {
    const result = await runGenieTurn(
      { message: body.message, history: body.history, attachments },
      emit,
    );
    emit({ type: "done", provider: result.provider, lang: result.lang });
  });
}
