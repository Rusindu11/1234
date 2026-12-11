import { promises as fs } from "node:fs";
import os from "node:os";
import path from "node:path";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { EMPTY_DB, createFileBackend, createSupabaseBackend, selectBackend } from "@/lib/store/backend";
import { codeExecutionEnabled } from "@/lib/tools/code";

type Call = { url: string; init: RequestInit };

/** A tiny in-memory stand-in for PostgREST: enough for the calls the backend makes. */
function fakeSupabase() {
  const calls: Call[] = [];
  const rows = new Map<string, unknown>();
  const fetchImpl = async (url: string, init: RequestInit = {}) => {
    calls.push({ url, init });
    const u = new URL(url);
    const table = u.pathname.split("/").pop()!;
    if (init.method === "POST") {
      const body = JSON.parse(String(init.body)) as Array<Record<string, unknown>>;
      const key = table === "aladdin_state" ? String(body[0].id) : String(body[0].key);
      rows.set(`${table}:${key}`, body[0]);
      return new Response(null, { status: 201 });
    }
    if (table === "aladdin_state") {
      const row = rows.get(`aladdin_state:${u.searchParams.get("id")?.replace("eq.", "")}`) as { data: unknown } | undefined;
      return Response.json(row ? [{ data: row.data }] : []);
    }
    const key = decodeURIComponent(u.searchParams.get("key")?.replace("eq.", "") ?? "");
    const row = rows.get(`aladdin_blobs:${key}`) as { content_type: string; data_base64: string } | undefined;
    return Response.json(row ? [{ content_type: row.content_type, data_base64: row.data_base64 }] : []);
  };
  return { calls, fetchImpl: fetchImpl as unknown as typeof fetch };
}

describe("Supabase backend", () => {
  it("returns an empty DB before anything is saved", async () => {
    const { fetchImpl } = fakeSupabase();
    const b = createSupabaseBackend("https://proj.supabase.co/", "service-key", fetchImpl);
    expect(b.cacheable).toBe(false);
    expect(await b.loadDb()).toEqual(EMPTY_DB);
  });

  it("round-trips the DB and upserts on the primary key", async () => {
    const { fetchImpl, calls } = fakeSupabase();
    const b = createSupabaseBackend("https://proj.supabase.co", "service-key", fetchImpl);
    const db = { ...EMPTY_DB, notes: [{ id: "note_1", title: "Hi", body: "x", createdAt: "2026-01-01T00:00:00.000Z" }] };
    await b.saveDb(db);
    expect(calls[0].url).toBe("https://proj.supabase.co/rest/v1/aladdin_state?on_conflict=id");
    expect(calls[0].init.method).toBe("POST");
    expect((calls[0].init.headers as Record<string, string>).Prefer).toContain("merge-duplicates");
    expect(await b.loadDb()).toEqual(db);
  });

  it("sends the service key only as auth headers, never in the URL", async () => {
    const { fetchImpl, calls } = fakeSupabase();
    const b = createSupabaseBackend("https://proj.supabase.co", "service-key-xyz", fetchImpl);
    await b.loadDb();
    expect(calls[0].url).not.toContain("service-key-xyz");
    const h = calls[0].init.headers as Record<string, string>;
    expect(h.apikey).toBe("service-key-xyz");
    expect(h.Authorization).toBe("Bearer service-key-xyz");
  });

  it("stores blobs base64 and returns the bytes with their content type", async () => {
    const { fetchImpl } = fakeSupabase();
    const b = createSupabaseBackend("https://proj.supabase.co", "k", fetchImpl);
    const bytes = Buffer.from([0x89, 0x50, 0x4e, 0x47, 1, 2, 3]);
    await b.putBlob("images/img_abc123.png", bytes, "image/png");
    const got = await b.getBlob("images/img_abc123.png");
    expect(got?.contentType).toBe("image/png");
    expect(got?.bytes.equals(bytes)).toBe(true);
    expect(await b.getBlob("images/img_missing.png")).toBeNull();
  });

  it("rejects unsafe blob keys before any request", async () => {
    const { fetchImpl, calls } = fakeSupabase();
    const b = createSupabaseBackend("https://proj.supabase.co", "k", fetchImpl);
    await expect(b.getBlob("images/../../etc/passwd")).rejects.toThrow(/invalid blob key/);
    await expect(b.putBlob("secrets/x", Buffer.from("x"), "text/plain")).rejects.toThrow(/invalid blob key/);
    expect(calls).toHaveLength(0);
  });

  it("reports only the status code on failure, never the response body", async () => {
    const failing = (async () => new Response("echo of service-key-xyz", { status: 401 })) as unknown as typeof fetch;
    const b = createSupabaseBackend("https://proj.supabase.co", "service-key-xyz", failing);
    const err = await b.loadDb().catch((e: Error) => e);
    expect((err as Error).message).toBe("storage request failed (401)");
    expect((err as Error).message).not.toContain("service-key-xyz");
  });
});

describe("backend selection", () => {
  it("uses Supabase when both variables are set", () => {
    const b = selectBackend({ SUPABASE_URL: "https://p.supabase.co", SUPABASE_SERVICE_ROLE_KEY: "k" });
    expect(b.name).toBe("supabase");
  });

  it("refuses to fall back to the ephemeral disk on Vercel", () => {
    expect(() => selectBackend({ VERCEL: "1" })).toThrow(/Persistent storage is not configured/);
  });

  it("uses the file backend locally", () => {
    expect(selectBackend({}, "/tmp/aladdin-x").name).toBe("file");
  });
});

describe("file backend", () => {
  let dir: string;
  beforeAll(async () => {
    dir = await fs.mkdtemp(path.join(os.tmpdir(), "aladdin-backend-"));
  });
  afterAll(async () => {
    await fs.rm(dir, { recursive: true, force: true });
  });

  it("round-trips the DB and blobs in a folder", async () => {
    const b = createFileBackend(dir);
    expect(await b.loadDb()).toEqual(EMPTY_DB);
    await b.saveDb({ ...EMPTY_DB, memories: [] });
    await b.putBlob("files/file_0a1b.txt", Buffer.from("hello"), "text/plain; charset=utf-8");
    const got = await b.getBlob("files/file_0a1b.txt");
    expect(got?.bytes.toString("utf8")).toBe("hello");
    expect(got?.contentType).toContain("text/plain");
  });
});

describe("code execution default", () => {
  it("is on locally, off on Vercel, and an explicit flag always wins", () => {
    expect(codeExecutionEnabled({})).toBe(true);
    expect(codeExecutionEnabled({ VERCEL: "1" })).toBe(false);
    expect(codeExecutionEnabled({ VERCEL: "1", GENIE_ENABLE_CODE_EXEC: "true" })).toBe(true);
    expect(codeExecutionEnabled({ GENIE_ENABLE_CODE_EXEC: "false" })).toBe(false);
  });
});

