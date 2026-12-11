import { z } from "zod";
import { isSensitive } from "@/lib/memory/extract";
import { eventRepo, fileRepo, memoryRepo, noteRepo } from "@/lib/store/store";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

/** GET /api/vault — everything the Genie remembers and keeps for the user. */
export async function GET(): Promise<Response> {
  const [memories, notes, events, files] = await Promise.all([
    memoryRepo.list(),
    noteRepo.list(),
    eventRepo.list(),
    fileRepo.list(),
  ]);
  return Response.json({ memories, notes, events, files });
}

const CreateBody = z.discriminatedUnion("type", [
  z.object({
    type: z.literal("memory"),
    text: z.string().trim().min(2).max(1000),
    kind: z.enum(["preference", "fact", "goal", "person"]).default("fact"),
  }),
  z.object({
    type: z.literal("note"),
    title: z.string().trim().min(1).max(200),
    body: z.string().max(20000).default(""),
  }),
  z.object({
    type: z.literal("event"),
    title: z.string().trim().min(1).max(200),
    startsAt: z.string().datetime({ offset: true }),
  }),
]);

/** POST /api/vault — manual add from the UI. */
export async function POST(req: Request): Promise<Response> {
  const parsed = CreateBody.safeParse(await req.json().catch(() => null));
  if (!parsed.success) return Response.json({ error: "Invalid item" }, { status: 400 });
  const body = parsed.data;

  if (body.type === "memory") {
    if (isSensitive(body.text)) {
      return Response.json({ error: "Secrets such as passwords cannot be stored." }, { status: 400 });
    }
    const { memory } = await memoryRepo.add({ kind: body.kind, text: body.text });
    return Response.json({ memory });
  }
  if (body.type === "note") {
    return Response.json({ note: await noteRepo.add({ title: body.title, body: body.body }) });
  }
  return Response.json({ event: await eventRepo.add({ title: body.title, startsAt: new Date(body.startsAt).toISOString() }) });
}

/** DELETE /api/vault?type=memory|note|event&id=… */
export async function DELETE(req: Request): Promise<Response> {
  const url = new URL(req.url);
  const type = url.searchParams.get("type");
  const id = url.searchParams.get("id") ?? "";
  if (!id) return Response.json({ error: "Missing id" }, { status: 400 });

  const removed =
    type === "memory" ? await memoryRepo.remove(id)
    : type === "note" ? await noteRepo.remove(id)
    : type === "event" ? await eventRepo.remove(id)
    : null;
  if (removed === null) return Response.json({ error: "Unknown type" }, { status: 400 });
  return Response.json({ removed });
}
