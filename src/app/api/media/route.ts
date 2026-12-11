import { promises as fs } from "node:fs";
import { dataPath } from "@/lib/store/store";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

/** GET /api/media?name=img_xxx.png — serves generated images from the data dir. */
export async function GET(req: Request): Promise<Response> {
  const name = new URL(req.url).searchParams.get("name") ?? "";
  if (!/^img_[a-f0-9]+\.png$/.test(name)) return new Response("Not found", { status: 404 });
  try {
    const bytes = await fs.readFile(dataPath("images", name));
    return new Response(new Uint8Array(bytes), {
      headers: { "Content-Type": "image/png", "Cache-Control": "private, max-age=86400" },
    });
  } catch {
    return new Response("Not found", { status: 404 });
  }
}
