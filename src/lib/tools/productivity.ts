/** Notes and calendar tools (SERVER ONLY), backed by the personal store. */
import { eventRepo, noteRepo } from "../store/store";
import { obj, str, type ToolDef } from "./types";

const COLOMBO_TZ = "Asia/Colombo";
const fmt = (iso: string) =>
  new Date(iso).toLocaleString("en-GB", {
    timeZone: COLOMBO_TZ,
    weekday: "short",
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });

export const noteTools: ToolDef[] = [
  {
    name: "note_create",
    description: "Save a note (ideas, drafts, stories, checklists). Returns the note title.",
    parameters: obj(
      {
        title: str("Short title for the note."),
        body: str("Full note text. Markdown is fine."),
      },
      ["title", "body"],
    ),
    run: async (args) => {
      const note = await noteRepo.add({ title: String(args.title), body: String(args.body) });
      return { text: `Saved the note "${note.title}".` };
    },
  },
  {
    name: "note_search",
    description: "Search saved notes by keyword. Returns matching titles and snippets.",
    parameters: obj({ query: str("Keywords to look for.") }, ["query"]),
    run: async (args) => {
      const hits = await noteRepo.search(String(args.query));
      if (!hits.length) return { text: `No notes match "${args.query}".` };
      return {
        text: hits
          .map((n) => `- ${n.title}: ${n.body.replace(/\s+/g, " ").slice(0, 160)}`)
          .join("\n"),
      };
    },
  },
];

export const calendarTools: ToolDef[] = [
  {
    name: "calendar_add",
    description:
      "Add an event to the user's calendar. starts_at must be an ISO 8601 timestamp with offset, e.g. 2026-12-24T10:00:00+05:30.",
    parameters: obj(
      {
        title: str("Event title."),
        starts_at: str("Start time, ISO 8601 with offset (Asia/Colombo is +05:30)."),
        ends_at: str("Optional end time, ISO 8601 with offset."),
        notes: str("Optional details."),
      },
      ["title", "starts_at"],
    ),
    run: async (args) => {
      const start = Date.parse(String(args.starts_at));
      if (Number.isNaN(start)) throw new Error("starts_at is not a valid ISO 8601 date-time");
      const startsAt = new Date(start).toISOString();
      const endsAt = args.ends_at ? new Date(Date.parse(String(args.ends_at))).toISOString() : undefined;
      const event = await eventRepo.add({
        title: String(args.title).slice(0, 200),
        startsAt,
        endsAt,
        notes: args.notes ? String(args.notes).slice(0, 2000) : undefined,
      });
      return { text: `Added to your calendar: ${event.title} — ${fmt(event.startsAt)} (Colombo time).` };
    },
  },
  {
    name: "calendar_list",
    description: "List calendar events between two dates (defaults: now to 7 days ahead).",
    parameters: obj(
      {
        from: str("Start, ISO 8601. Optional."),
        to: str("End, ISO 8601. Optional."),
      },
      [],
    ),
    run: async (args, ctx) => {
      const from = args.from ? String(args.from) : ctx.now.toISOString();
      const to = args.to ? String(args.to) : new Date(ctx.now.getTime() + 7 * 86_400_000).toISOString();
      const events = await eventRepo.list({ from, to });
      if (!events.length) return { text: "No calendar events in that range." };
      return { text: events.map((e) => `- ${fmt(e.startsAt)}: ${e.title}`).join("\n") };
    },
  },
];
