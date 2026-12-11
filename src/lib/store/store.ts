/**
 * Personal data store (SERVER ONLY).
 *
 * Repositories over a pluggable backend (see ./backend.ts): a JSON file folder
 * for local use, or Supabase Postgres for hosted deployments. Agents and tools
 * only see the repositories, so the backend can change without touching them.
 */
import { newId } from "../util/ids";
import { selectBackend, type Blob, type DBShape, type StoreBackend } from "./backend";
import type { CalendarEvent, FileMeta, Memory, MemoryKind, Note } from "../types";

export { selectBackend, type StoreBackend } from "./backend";

let cache: { id: string; db: DBShape } | null = null;
let chain: Promise<unknown> = Promise.resolve();

export function storageName(): "file" | "supabase" | "missing" {
  try {
    return selectBackend().name;
  } catch {
    return "missing";
  }
}

/** Runs `fn` against the current DB state, serialized, and persists on success. */
export function withDb<T>(fn: (db: DBShape) => T | Promise<T>, opts: { write?: boolean } = {}): Promise<T> {
  const run = async () => {
    const backend: StoreBackend = selectBackend();
    let db: DBShape;
    if (backend.cacheable) {
      if (!cache || cache.id !== backend.id) cache = { id: backend.id, db: await backend.loadDb() };
      db = cache.db;
    } else {
      db = await backend.loadDb();
    }
    const result = await fn(db);
    if (opts.write !== false) await backend.saveDb(db);
    return result;
  };
  const next = chain.then(run, run);
  chain = next.catch(() => undefined);
  return next;
}

const now = () => new Date().toISOString();
const norm = (s: string) => s.toLowerCase().replace(/\s+/g, " ").trim();

// ── Memory ────────────────────────────────────────────────────

export const memoryRepo = {
  list: () => withDb((db) => [...db.memories].sort((a, b) => b.updatedAt.localeCompare(a.updatedAt)), { write: false }),

  /** Adds a memory, or refreshes the timestamp when an identical one exists. */
  add: (input: { kind: MemoryKind; text: string; tags?: string[] }) =>
    withDb((db) => {
      const text = input.text.trim().slice(0, 1000);
      const existing = db.memories.find((m) => norm(m.text) === norm(text));
      if (existing) {
        existing.updatedAt = now();
        return { memory: existing, created: false };
      }
      const memory: Memory = {
        id: newId("mem"),
        kind: input.kind,
        text,
        tags: input.tags ?? [],
        createdAt: now(),
        updatedAt: now(),
      };
      db.memories.push(memory);
      return { memory, created: true };
    }),

  remove: (id: string) =>
    withDb((db) => {
      const before = db.memories.length;
      db.memories = db.memories.filter((m) => m.id !== id);
      return before !== db.memories.length;
    }),
};

// ── Notes ─────────────────────────────────────────────────────

export const noteRepo = {
  list: () => withDb((db) => [...db.notes].sort((a, b) => b.createdAt.localeCompare(a.createdAt)), { write: false }),

  add: (input: { title: string; body: string }) =>
    withDb((db) => {
      const note: Note = {
        id: newId("note"),
        title: input.title.trim().slice(0, 200) || "Untitled",
        body: input.body.slice(0, 20_000),
        createdAt: now(),
      };
      db.notes.push(note);
      return note;
    }),

  search: (query: string, limit = 10) =>
    withDb((db) => {
      const q = norm(query);
      return db.notes
        .filter((n) => !q || norm(`${n.title} ${n.body}`).includes(q))
        .slice(0, limit);
    }, { write: false }),

  remove: (id: string) =>
    withDb((db) => {
      const before = db.notes.length;
      db.notes = db.notes.filter((n) => n.id !== id);
      return before !== db.notes.length;
    }),
};

// ── Calendar ──────────────────────────────────────────────────

export const eventRepo = {
  list: (range?: { from?: string; to?: string }) =>
    withDb((db) => {
      const from = range?.from ? Date.parse(range.from) : -Infinity;
      const to = range?.to ? Date.parse(range.to) : Infinity;
      return db.events
        .filter((e) => {
          const t = Date.parse(e.startsAt);
          return t >= from && t <= to;
        })
        .sort((a, b) => a.startsAt.localeCompare(b.startsAt));
    }, { write: false }),

  add: (input: { title: string; startsAt: string; endsAt?: string; notes?: string }) =>
    withDb((db) => {
      const event: CalendarEvent = { id: newId("evt"), createdAt: now(), ...input };
      db.events.push(event);
      return event;
    }),

  remove: (id: string) =>
    withDb((db) => {
      const before = db.events.length;
      db.events = db.events.filter((e) => e.id !== id);
      return before !== db.events.length;
    }),
};

// ── Files (text only) ─────────────────────────────────────────

export const fileRepo = {
  list: () => withDb((db) => [...db.files].sort((a, b) => b.createdAt.localeCompare(a.createdAt)), { write: false }),

  add: async (name: string, content: string): Promise<FileMeta> => {
    const id = newId("file");
    const bytes = Buffer.from(content, "utf8");
    await blobs.put(`files/${id}.txt`, bytes, "text/plain; charset=utf-8");
    return withDb((db) => {
      const meta: FileMeta = {
        id,
        name: name.replace(/[^\p{L}\p{N} ._-]/gu, "_").slice(0, 120) || "file.txt",
        size: bytes.byteLength,
        createdAt: now(),
      };
      db.files.push(meta);
      return meta;
    });
  },

  /** Returns metadata + content, or null when the id is unknown. */
  read: async (id: string): Promise<{ meta: FileMeta; content: string } | null> => {
    if (!/^file_[a-f0-9]+$/.test(id)) return null;
    const meta = await withDb((db) => db.files.find((f) => f.id === id) ?? null, { write: false });
    if (!meta) return null;
    const blob = await blobs.get(`files/${id}.txt`);
    if (!blob) return null;
    return { meta, content: blob.bytes.toString("utf8") };
  },
};

// ── Blobs (generated images, text file bodies) ────────────────

export const blobs = {
  put: (key: string, bytes: Buffer, contentType: string) => selectBackend().putBlob(key, bytes, contentType),
  get: (key: string): Promise<Blob | null> => selectBackend().getBlob(key),
};

/** Generated pictures. The key is `images/<name>`; the API serves only validated names. */
export const imageStore = {
  put: (name: string, bytes: Buffer) => blobs.put(`images/${name}`, bytes, "image/png"),
  get: (name: string) => blobs.get(`images/${name}`),
};
