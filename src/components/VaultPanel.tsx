"use client";

import type { ReactNode } from "react";

import { useCallback, useEffect, useState } from "react";
import type { CalendarEvent, FileMeta, Memory, Note } from "@/lib/types";

interface VaultData {
  memories: Memory[];
  notes: Note[];
  events: CalendarEvent[];
  files: FileMeta[];
}

const EMPTY: VaultData = { memories: [], notes: [], events: [], files: [] };

/** The Genie's long-term memory, notes, calendar and files. Everything is editable. */
export function VaultPanel() {
  const [data, setData] = useState<VaultData>(EMPTY);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const reload = useCallback(async () => {
    try {
      const res = await fetch("/api/vault", { cache: "no-store" });
      if (!res.ok) throw new Error("vault unavailable");
      setData((await res.json()) as VaultData);
      setError(null);
    } catch {
      setError("Your vault is unavailable right now. Offline? It will load when you're back online.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void reload();
  }, [reload]);

  const remove = async (type: "memory" | "note" | "event", id: string) => {
    await fetch(`/api/vault?type=${type}&id=${encodeURIComponent(id)}`, { method: "DELETE" });
    await reload();
  };

  return (
    <div className="space-y-4 px-4 pb-4 pt-3">
      <div className="glass rounded-2xl p-4">
        <h2 className="gold-text font-display text-lg font-bold tracking-wide">The Vault</h2>
        <p className="mt-1 text-xs text-mist/65">
          What the Genie remembers about you, with your notes and calendar. Delete anything you like.
        </p>
      </div>

      {error && <p className="rounded-xl bg-rose-400/10 p-3 text-xs text-rose-200 ring-1 ring-rose-300/30">{error}</p>}
      {loading && <p className="text-center text-xs text-mist/50">Opening the vault…</p>}

      <Section title="Memory" count={data.memories.length}>
        <AddMemory onAdded={reload} />
        {data.memories.map((m) => (
          <Row key={m.id} onDelete={() => remove("memory", m.id)}>
            <span className="mr-1.5 rounded-full bg-violet-400/15 px-1.5 py-0.5 text-[10px] uppercase tracking-wide text-amethyst ring-1 ring-violet-300/25">{m.kind}</span>
            {m.text}
          </Row>
        ))}
      </Section>

      <Section title="Calendar" count={data.events.length}>
        <AddEvent onAdded={reload} />
        {data.events.map((e) => (
          <Row key={e.id} onDelete={() => remove("event", e.id)}>
            <span className="block text-[11px] text-gold/80">
              {new Date(e.startsAt).toLocaleString("en-GB", { timeZone: "Asia/Colombo", dateStyle: "medium", timeStyle: "short" })}
            </span>
            {e.title}
          </Row>
        ))}
      </Section>

      <Section title="Notes" count={data.notes.length}>
        <AddNote onAdded={reload} />
        {data.notes.map((n) => (
          <Row key={n.id} onDelete={() => remove("note", n.id)}>
            <span className="block font-medium text-mist">{n.title}</span>
            <span className="line-clamp-3 whitespace-pre-wrap text-xs text-mist/65">{n.body}</span>
          </Row>
        ))}
      </Section>

      <Section title="Files" count={data.files.length}>
        {data.files.map((f) => (
          <Row key={f.id}>
            <span className="font-medium">{f.name}</span>
            <span className="ml-2 text-[11px] text-mist/50">{(f.size / 1024).toFixed(1)} KB</span>
          </Row>
        ))}
        {!data.files.length && <p className="text-xs text-mist/50">Attach a text file in chat and the Genie can read it.</p>}
      </Section>
    </div>
  );
}

function Section({ title, count, children }: { title: string; count: number; children: ReactNode }) {
  return (
    <section className="glass rounded-2xl p-3.5">
      <h3 className="mb-2 flex items-center justify-between text-sm font-semibold text-gold-soft">
        {title}
        <span className="text-xs font-normal text-mist/50">{count}</span>
      </h3>
      <div className="space-y-2">{children}</div>
    </section>
  );
}

function Row({ children, onDelete }: { children: ReactNode; onDelete?: () => void }) {
  return (
    <div className="flex items-start gap-2 rounded-xl bg-black/25 p-2.5 text-sm text-mist/90">
      <div className="min-w-0 flex-1">{children}</div>
      {onDelete && (
        <button onClick={onDelete} className="shrink-0 rounded-lg px-2 py-1 text-xs text-rose-200/80 hover:bg-rose-400/10" aria-label="Delete">
          Delete
        </button>
      )}
    </div>
  );
}

const inputClass =
  "w-full rounded-xl border border-white/10 bg-black/30 px-3 py-2 text-sm text-mist placeholder:text-mist/35 focus:border-gold/50 focus:outline-none";

function AddMemory({ onAdded }: { onAdded: () => void }) {
  const [text, setText] = useState("");
  const [kind, setKind] = useState("preference");
  const save = async () => {
    if (text.trim().length < 2) return;
    const res = await fetch("/api/vault", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ type: "memory", text, kind }),
    });
    if (res.ok) {
      setText("");
      onAdded();
    }
  };
  return (
    <div className="flex gap-2">
      <input className={inputClass} value={text} onChange={(e) => setText(e.target.value)} placeholder="Teach the Genie something…" />
      <select className={`${inputClass} w-28`} value={kind} onChange={(e) => setKind(e.target.value)} aria-label="Memory kind">
        <option value="preference">Like</option>
        <option value="fact">Fact</option>
        <option value="goal">Goal</option>
        <option value="person">Person</option>
      </select>
      <button onClick={save} className="gold-button rounded-xl px-3 text-sm font-semibold">Add</button>
    </div>
  );
}

function AddNote({ onAdded }: { onAdded: () => void }) {
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const save = async () => {
    if (!title.trim()) return;
    const res = await fetch("/api/vault", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ type: "note", title, body }),
    });
    if (res.ok) {
      setTitle("");
      setBody("");
      onAdded();
    }
  };
  return (
    <div className="space-y-2">
      <input className={inputClass} value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Note title" />
      <textarea className={inputClass} rows={2} value={body} onChange={(e) => setBody(e.target.value)} placeholder="Write something…" />
      <button onClick={save} className="gold-button w-full rounded-xl py-2 text-sm font-semibold">Save note</button>
    </div>
  );
}

function AddEvent({ onAdded }: { onAdded: () => void }) {
  const [title, setTitle] = useState("");
  const [when, setWhen] = useState("");
  const save = async () => {
    if (!title.trim() || !when) return;
    const res = await fetch("/api/vault", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ type: "event", title, startsAt: new Date(when).toISOString() }),
    });
    if (res.ok) {
      setTitle("");
      setWhen("");
      onAdded();
    }
  };
  return (
    <div className="space-y-2">
      <input className={inputClass} value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Event" />
      <div className="flex gap-2">
        <input className={inputClass} type="datetime-local" value={when} onChange={(e) => setWhen(e.target.value)} aria-label="Start time" />
        <button onClick={save} className="gold-button rounded-xl px-3 text-sm font-semibold">Add</button>
      </div>
    </div>
  );
}
