import { z } from "zod";
import { fileRepo } from "@/lib/store/store";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const MAX_BYTES = 512 * 1024;
const Body = z.object({
  name: z.string().min(1).max(200),
  content: z.string().min(1),
});

/** POST /api/files — stores a text file the user attached (txt, md, csv, json, code). */
export async function POST(req: Request): Promise<Response> {
  const parsed = Body.safeParse(await req.json().catch(() => null));
  if (!parsed.success) return Response.json({ error: "Send { name, content }" }, { status: 400 });
  const { name, content } = parsed.data;

  if (Buffer.byteLength(content, "utf8") > MAX_BYTES) {
    return Response.json({ error: "File is larger than 512 KB" }, { status: 413 });
  }
  if (content.includes("\u0000")) {
    return Response.json({ error: "Only text files are supported" }, { status: 415 });
  }
  const meta = await fileRepo.add(name, content);
  return Response.json({ file: meta });
}
