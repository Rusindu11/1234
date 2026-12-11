/**
 * Personal data store (SERVER ONLY).
 *
 * A dependency-free JSON file store with atomic writes and serialized access.
 * It is intentionally behind small repository objects so it can be replaced by
 * SQLite / Postgres / Supabase without touching agents or tools.
 */
import { promises as fs } from "node:fs";
import path from "node:path";
import { newId } from "../util/ids";
import type { CalendarEvent, FileMeta, Memory, MemoryKind, Note } from "../types";

interface DBShape {
  version: 1;
  memories: Memory[];
  notes: Note[];
  events: CalendarEvent[];
  files: FileMeta[];
}

const EMPTY: DBShape = { version: 1, memories: [], notes: [], events: [], files: [] };

/**
 * The data folder is configurable at runtime (GENIE_DATA_DIR), so the bundler
 * must not try to trace it. The turbopackIgnore hints say so explicitly.
 */
export function dataDir(): string {
  const configured = process.env.GENIE_DATA_DIR?.trim();
  return configured
    ? path.resolve(/*turbopackIgnore: true*/ configured)
    : path.join(/*turbopackIgnore: true*/ process.cwd(), "data");
}

export function dataPath(...parts: string[]): string {
  return path.join(/*turbopackIgnore: true*/ dataDir(), ...parts);
}

let cache: DBShape | null = null;
let chain: Promise<unknown> = Promise.resolve();

async function loadFromDisk(): Promise<DBShape> {
  try {
    const raw = await fs.readFile(dataPath("aladdin-store.json"), "utf8");
    const parsed = JSON.parse(raw) as Partial<DBShape>;
    return { ...EMPTY, ...parsed, version: 1 };
  } catch (err: unknown) {
    if ((err as NodeJS.ErrnoException).code === "ENOENT") return structuredClone(EMPTY);
    throw err;
  }
}

async function saveToDisk(db: DBShape): Promise<void> {
  await fs.mkdir(dataDir(), { recursive: true });
  const target = dataPath("aladdin-store.json");
  const tmp = `${target}.${process.pid}.${Date.now()}.tmp`;
  await fs.writeFile(tmp, JSON.stringify(db, null, 2), "utf8");
  await fs.rename(tmp, target); // atomic on POSIX
}

/** Runs `fn` against the current DB state, serialized, and persists on success. */
export function withDb<T>(fn: (db: DBShape) => T | Promise<T>, opts: { write?: boolean } = {}): Promise<T> {
  const run = async () => {
    cache ??= await loadFromDisk();
    const result = await fn(cache);
    if (opts.write !== false) await saveToDisk(cache);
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
    await fs.mkdir(dataPath("files"), { recursive: true });
    await fs.writeFile(dataPath("files", `${id}.txt`), content, "utf8");
    return withDb((db) => {
      const meta: FileMeta = {
        id,
        name: name.replace(/[^\p{L}\p{N} ._-]/gu, "_").slice(0, 120) || "file.txt",
        size: Buffer.byteLength(content, "utf8"),
        createdAt: now(),
      };
      db.files.push(meta);
      return meta;
    });
  },

  /** Returns metadata + content, or null when the id is unknown. */
  read: async (id: string): Promise<{ meta: FileMeta; content: string } | null> => {
    const meta = await withDb((db) => db.files.find((f) => f.id === id) ?? null, { write: false });
    if (!meta || !/^file_[a-f0-9]+$/.test(id)) return null;
    const content = await fs.readFile(dataPath("files", `${id}.txt`), "utf8");
    return { meta, content };
  },
};
