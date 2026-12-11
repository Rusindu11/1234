/** Long-term memory tools (SERVER ONLY). */
import { isSensitive } from "../memory/extract";
import { retrieveMemories } from "../memory/retrieval";
import { memoryRepo } from "../store/store";
import { obj, str, type ToolDef } from "./types";

export const memoryTools: ToolDef[] = [
  {
    name: "remember",
    description:
      "Save a lasting fact, preference, goal or person the user wants you to remember. Never store passwords, OTPs or card numbers.",
    parameters: obj(
      {
        text: str("The fact to remember, written as a clear sentence about the user."),
        kind: str("Category.", { enum: ["preference", "fact", "goal", "person"] }),
      },
      ["text"],
    ),
    run: async (args) => {
      const text = String(args.text).trim();
      if (isSensitive(text)) {
        return { text: "I won't store secrets such as passwords, OTPs or card details." };
      }
      const kind = (args.kind as "preference" | "fact" | "goal" | "person" | undefined) ?? "fact";
      const { memory, created } = await memoryRepo.add({ kind, text });
      return {
        text: created ? `Remembered: ${memory.text}` : `Already remembered: ${memory.text}`,
        memory,
      };
    },
  },
  {
    name: "recall",
    description: "Search long-term memory for things the user told you before (preferences, goals, people, facts).",
    parameters: obj({ query: str("What to look for.") }, ["query"]),
    run: async (args) => {
      const all = await memoryRepo.list();
      const hits = retrieveMemories(String(args.query), all, 6);
      if (!hits.length) return { text: "Nothing relevant in memory yet." };
      return { text: hits.map((m) => `- [${m.kind}] ${m.text}`).join("\n") };
    },
  },
];
