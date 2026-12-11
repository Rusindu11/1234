/**
 * End-to-end: the real orchestrator, real tools and the real store, using the
 * offline model and a temporary data directory. No network is needed.
 */
import { promises as fs } from "node:fs";
import os from "node:os";
import path from "node:path";
import { beforeAll, describe, expect, it } from "vitest";
import type { StreamEvent } from "../types";

let runGenieTurn: typeof import("../agents/orchestrator").runGenieTurn;
let memoryRepo: typeof import("../store/store").memoryRepo;
let noteRepo: typeof import("../store/store").noteRepo;
let fileRepo: typeof import("../store/store").fileRepo;
let runJavaScript: typeof import("../tools/code").runJavaScript;
let isPrivateHost: typeof import("../tools/web").isPrivateHost;
let executeTool: typeof import("../tools/registry").executeTool;

beforeAll(async () => {
  process.env.GENIE_LLM_PROVIDER = "offline";
  process.env.GENIE_DATA_DIR = await fs.mkdtemp(path.join(os.tmpdir(), "aladdin-test-"));
  ({ runGenieTurn } = await import("../agents/orchestrator"));
  ({ memoryRepo, noteRepo, fileRepo } = await import("../store/store"));
  ({ runJavaScript } = await import("../tools/code"));
  ({ isPrivateHost } = await import("../tools/web"));
  ({ executeTool } = await import("../tools/registry"));
});

async function turn(message: string, attachments: Array<{ id: string; name: string }> = []) {
  const events: StreamEvent[] = [];
  await runGenieTurn({ message, history: [], attachments }, (e) => events.push(e));
  return events;
}

const text = (events: StreamEvent[]) =>
  events.map((e) => (e.type === "token" ? e.text : "")).join("");

describe("Genie turn (offline model)", () => {
  it("greets in Sinhala when spoken to in Sinhala", async () => {
    const events = await turn("ආයුබෝවන්");
    expect(text(events)).toContain("ආයුබෝවන්");
  });

  it("auto-remembers a self-disclosed name and emits a memory event", async () => {
    const events = await turn("My name is Nimal");
    expect(events.some((e) => e.type === "memory")).toBe(true);
    const all = await memoryRepo.list();
    expect(all.some((m) => m.text.includes("Nimal"))).toBe(true);
  });

  it("saves a note through the Task agent when delegated", async () => {
    const events = await turn("make a note: buy rice and dhal on Saturday");
    const tools = events.filter((e) => e.type === "tool" && e.status === "end");
    expect(tools.length).toBeGreaterThan(0);
    const notes = await noteRepo.list();
    expect(notes.length).toBeGreaterThan(0);
  });

  it("schedules a calendar event from a natural time phrase", async () => {
    const events = await turn("remind me about the dentist tomorrow at 10am");
    const ended = events.find((e) => e.type === "tool" && e.tool === "calendar_add" && e.status === "end");
    expect(ended).toBeDefined();
  });

  it("does the calculator for plain arithmetic", async () => {
    const events = await turn("calculate 12*(3+4)");
    const summary = events.find((e) => e.type === "tool" && e.tool === "calculate");
    expect(summary).toBeDefined();
    expect(text(events)).toContain("= 84");
  });

  it("runs a wish: plans, executes each step, then summarises", async () => {
    const events = await turn("I wish you could write a short story about Ella and remind me on Friday at 6pm");
    const plans = events.filter((e): e is Extract<StreamEvent, { type: "wish" }> => e.type === "wish");
    expect(plans.length).toBeGreaterThanOrEqual(2);
    const final = plans[plans.length - 1].plan;
    expect(final.status).toBe("done");
    expect(final.steps.every((s) => s.status === "done")).toBe(true);
    expect(final.steps.map((s) => s.agent)).toEqual(expect.arrayContaining(["creative", "task"]));
    expect(events.at(-1)?.type).not.toBe("error");
  });

  it("reads an attached file via read_file", async () => {
    const meta = await fileRepo.add("notes.txt", "The bakery opens at 6am on weekdays.");
    const events = await turn("read the attached file and tell me the opening time", [
      { id: meta.id, name: meta.name },
    ]);
    const used = events.find((e) => e.type === "tool" && e.tool === "read_file" && e.status === "end");
    expect(used).toBeDefined();
  });
});

describe("tools", () => {
  it("runs JavaScript in the sandbox and captures console output", () => {
    const out = runJavaScript('console.log("hi", 1+1); [1,2,3].map(x => x*2)');
    expect(out.output).toBe('hi 2');
    expect(out.value).toBe("[2,4,6]");
  });

  it("stops infinite loops", () => {
    expect(() => runJavaScript("while (true) {}", 200)).toThrow();
  });

  it("cannot reach the host process", () => {
    expect(() => runJavaScript("this.constructor.constructor('return process')()")).toThrow();
  });

  it("blocks private network addresses for browse_url", async () => {
    expect(isPrivateHost("localhost")).toBe(true);
    expect(isPrivateHost("192.168.1.10")).toBe(true);
    expect(isPrivateHost("169.254.169.254")).toBe(true);
    expect(isPrivateHost("93.184.216.34")).toBe(false);
    const res = await executeTool("browse_url", JSON.stringify({ url: "http://127.0.0.1:3000/" }), {
      agent: "research",
      lang: "en",
      now: new Date(),
      attachments: [],
    });
    expect(res.ok).toBe(false);
    expect(res.output.text).toContain("blocked");
  });

  it("validates tool arguments before running", async () => {
    const res = await executeTool("calendar_add", JSON.stringify({ title: "x" }), {
      agent: "task",
      lang: "en",
      now: new Date(),
      attachments: [],
    });
    expect(res.ok).toBe(false);
    expect(res.output.text).toContain("starts_at");
  });

  it("refuses to remember secrets", async () => {
    const res = await executeTool("remember", JSON.stringify({ text: "my password is hunter2" }), {
      agent: "genie",
      lang: "en",
      now: new Date(),
      attachments: [],
    });
    expect(res.output.text).toContain("won't store");
  });
});

describe("wish step routing", () => {
  it("schedules a reminder even when the step brief mentions 'note'", async () => {
    const { chooseToolCall } = await import("../llm/offline");
    const brief =
      "Schedule, remind or note: write a short story and remind me on Friday at 6pm\n\nOverall wish from the user: write a short story and remind me on Friday at 6pm";
    const call = chooseToolCall("task", brief, new Set(["calendar_add", "note_create"]), "");
    expect(call?.name).toBe("calendar_add");
  });
});
