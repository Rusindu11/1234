/**
 * Storage backends for the personal data store (SERVER ONLY).
 *
 * Two implementations share one small contract:
 *   - file:     JSON file + blob folder under GENIE_DATA_DIR (local dev, LAN use).
 *   - supabase: one jsonb row + one blob table in Supabase Postgres, accessed
 *               through the PostgREST API with the SERVICE ROLE key. This is the
 *               backend for Vercel, where the filesystem is not persistent.
 *
 * The service role key bypasses row-level security, so the tables have RLS on
 * and no policies: nothing with the public anon key can read them.
 */
import { promises as fs } from "node:fs";
import path from "node:path";
import type { CalendarEvent, FileMeta, Memory, Note } from "../types";

export interface DBShape {
  version: 1;
  memories: Memory[];
  notes: Note[];
  events: CalendarEvent[];
  files: FileMeta[];
}

export const EMPTY_DB: DBShape = { version: 1, memories: [], notes: [], events: [], files: [] };

export interface Blob {
  bytes: Buffer;
  contentType: string;
}

export interface StoreBackend {
  /** Stable identity, used to decide whether the in-memory cache is still valid. */
  readonly id: string;
  readonly name: "file" | "supabase";
  /** Only a single long-lived process may cache the DB in memory. */
  readonly cacheable: boolean;
  loadDb(): Promise<DBShape>;
  saveDb(db: DBShape): Promise<void>;
  putBlob(key: string, bytes: Buffer, contentType: string): Promise<void>;
  getBlob(key: string): Promise<Blob | null>;
}

/** Blob keys look like `images/img_<hex>.png` or `files/file_<hex>.txt`. Nothing else is accepted. */
const BLOB_KEY = /^(images|files)\/[A-Za-z0-9_.-]{1,120}$/;

export function assertBlobKey(key: string): void {
  if (!BLOB_KEY.test(key) || key.includes("..")) throw new Error(`invalid blob key: ${key}`);
}

const CONTENT_TYPES: Record<string, string> = {
  ".png": "image/png",
  ".txt": "text/plain; charset=utf-8",
};

// ── File backend ──────────────────────────────────────────────

export function createFileBackend(dir: string): StoreBackend {
  const root = path.resolve(/*turbopackIgnore: true*/ dir);
  const at = (...parts: string[]) => path.join(/*turbopackIgnore: true*/ root, ...parts);

  return {
    id: `file:${root}`,
    name: "file",
    cacheable: true,

    async loadDb() {
      try {
        const raw = await fs.readFile(at("aladdin-store.json"), "utf8");
        return { ...EMPTY_DB, ...(JSON.parse(raw) as Partial<DBShape>), version: 1 };
      } catch (err: unknown) {
        if ((err as NodeJS.ErrnoException).code === "ENOENT") return structuredClone(EMPTY_DB);
        throw err;
      }
    },

    async saveDb(db) {
      await fs.mkdir(root, { recursive: true });
      const target = at("aladdin-store.json");
      const tmp = `${target}.${process.pid}.${Date.now()}.tmp`;
      await fs.writeFile(tmp, JSON.stringify(db, null, 2), "utf8");
      await fs.rename(tmp, target); // atomic on POSIX
    },

    async putBlob(key, bytes) {
      assertBlobKey(key);
      await fs.mkdir(path.dirname(at(key)), { recursive: true });
      await fs.writeFile(at(key), bytes);
    },

    async getBlob(key) {
      assertBlobKey(key);
      try {
        const bytes = await fs.readFile(at(key));
        return { bytes, contentType: CONTENT_TYPES[path.extname(key)] ?? "application/octet-stream" };
      } catch {
        return null;
      }
    },
  };
}

// ── Supabase backend ──────────────────────────────────────────

const STATE_TABLE = "aladdin_state";
const BLOB_TABLE = "aladdin_blobs";
const STATE_ID = "main";

type FetchLike = (input: string, init?: RequestInit) => Promise<Response>;

export function createSupabaseBackend(url: string, serviceKey: string, fetchImpl: FetchLike = fetch): StoreBackend {
  const base = url.replace(/\/+$/, "");
  const rest = `${base}/rest/v1`;
  const headers = {
    apikey: serviceKey,
    Authorization: `Bearer ${serviceKey}`,
    "Content-Type": "application/json",
  };

  async function call(pathAndQuery: string, init: RequestInit = {}): Promise<Response> {
    const res = await fetchImpl(`${rest}/${pathAndQuery}`, {
      ...init,
      headers: { ...headers, ...(init.headers as Record<string, string> | undefined) },
      signal: AbortSignal.timeout(15_000),
    });
    if (!res.ok) {
      // Never include the response body: it can echo request details.
      throw new Error(`storage request failed (${res.status})`);
    }
    return res;
  }

  return {
    id: `supabase:${base}`,
    name: "supabase",
    cacheable: false,

    async loadDb() {
      const res = await call(`${STATE_TABLE}?id=eq.${STATE_ID}&select=data`);
      const rows = (await res.json()) as Array<{ data: Partial<DBShape> }>;
      if (!rows[0]) return structuredClone(EMPTY_DB);
      return { ...EMPTY_DB, ...rows[0].data, version: 1 };
    },

    async saveDb(db) {
      await call(`${STATE_TABLE}?on_conflict=id`, {
        method: "POST",
        headers: { Prefer: "resolution=merge-duplicates,return=minimal" },
        body: JSON.stringify([{ id: STATE_ID, data: db, updated_at: new Date().toISOString() }]),
      });
    },

    async putBlob(key, bytes, contentType) {
      assertBlobKey(key);
      await call(`${BLOB_TABLE}?on_conflict=key`, {
        method: "POST",
        headers: { Prefer: "resolution=merge-duplicates,return=minimal" },
        body: JSON.stringify([{ key, content_type: contentType, data_base64: bytes.toString("base64") }]),
      });
    },

    async getBlob(key) {
      assertBlobKey(key);
      const res = await call(`${BLOB_TABLE}?key=eq.${encodeURIComponent(key)}&select=content_type,data_base64`);
      const rows = (await res.json()) as Array<{ content_type: string; data_base64: string }>;
      if (!rows[0]) return null;
      return { bytes: Buffer.from(rows[0].data_base64, "base64"), contentType: rows[0].content_type };
    },
  };
}

// ── Selection ─────────────────────────────────────────────────

/**
 * Supabase when SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY are set. On Vercel
 * without them, the store refuses to start instead of silently writing to an
 * ephemeral disk. Locally the file backend is used.
 */
export function selectBackend(env: Record<string, string | undefined> = process.env, dir?: string): StoreBackend {
  const url = env.SUPABASE_URL?.trim();
  const key = env.SUPABASE_SERVICE_ROLE_KEY?.trim();
  if (url && key) return createSupabaseBackend(url, key);
  if (env.VERCEL) {
    throw new Error("Persistent storage is not configured. Set SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY.");
  }
  const configured = env.GENIE_DATA_DIR?.trim();
  return createFileBackend(dir ?? (configured || path.join(/*turbopackIgnore: true*/ process.cwd(), "data")));
}
