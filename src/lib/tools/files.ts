/** File tools (SERVER ONLY). Reads text files the user attached in chat. */
import { fileRepo } from "../store/store";
import { truncate } from "../util/text";
import { obj, str, type ToolDef } from "./types";

export const fileTools: ToolDef[] = [
  {
    name: "read_file",
    description: "Read the text of a file the user attached. Use the file id shown in the context.",
    parameters: obj({ file_id: str("The file id, e.g. file_ab12…") }, ["file_id"]),
    run: async (args) => {
      const hit = await fileRepo.read(String(args.file_id));
      if (!hit) throw new Error("file not found");
      return { text: `File: ${hit.meta.name}\n\n${truncate(hit.content, 8000)}` };
    },
  },
];
