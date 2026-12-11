import { imageStore } from "@/lib/store/store";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

/** GET /api/media?name=img_xxx.png — serves generated images from the store. */
export async function GET(req: Request): Promise<Response> {
  const name = new URL(req.url).searchParams.get("name") ?? "";
  if (!/^img_[a-f0-9]+\.png$/.test(name)) return new Response("Not found", { status: 404 });
  try {
    const blob = await imageStore.get(name);
    if (!blob) return new Response("Not found", { status: 404 });
    return new Response(new Uint8Array(blob.bytes), {
      headers: { "Content-Type": blob.contentType, "Cache-Control": "private, max-age=86400" },
    });
  } catch {
    return new Response("Not found", { status: 404 });
  }
}
