/**
 * Creative tools (SERVER ONLY). generate_image calls an OpenAI-compatible
 * images endpoint when GENIE_IMAGE_API_KEY (or OPENAI_API_KEY) is set, saves
 * the picture under the data directory, and returns a /api/media link.
 */
import { promises as fs } from "node:fs";
import { dataPath } from "../store/store";
import { newId } from "../util/ids";
import { obj, str, type ToolDef } from "./types";

export const creativeTools: ToolDef[] = [
  {
    name: "generate_image",
    description: "Generate an image from a detailed visual prompt. Returns a link to the picture.",
    parameters: obj(
      {
        prompt: str("Rich visual description: subject, style, lighting, colours, mood."),
        size: str("Image size.", { enum: ["1024x1024", "1536x1024", "1024x1536"] }),
      },
      ["prompt"],
    ),
    run: async (args) => {
      const prompt = String(args.prompt).slice(0, 4000);
      const apiKey = process.env.GENIE_IMAGE_API_KEY?.trim() || process.env.OPENAI_API_KEY?.trim();
      if (!apiKey) {
        return {
          text: `Image generation is not configured (set GENIE_IMAGE_API_KEY). Here is a ready prompt you can use elsewhere:\n${prompt}`,
        };
      }
      const base = (process.env.GENIE_IMAGE_BASE_URL?.trim() || "https://api.openai.com/v1").replace(/\/$/, "");
      const res = await fetch(`${base}/images/generations`, {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${apiKey}` },
        body: JSON.stringify({
          model: process.env.GENIE_IMAGE_MODEL?.trim() || "gpt-image-1",
          prompt,
          n: 1,
          size: args.size ?? "1024x1024",
        }),
        signal: AbortSignal.timeout(120_000),
      });
      if (!res.ok) throw new Error(`image provider returned ${res.status}`);
      const json = (await res.json()) as { data?: Array<{ b64_json?: string; url?: string }> };
      const item = json.data?.[0];
      let bytes: Buffer | null = null;
      if (item?.b64_json) bytes = Buffer.from(item.b64_json, "base64");
      else if (item?.url) bytes = Buffer.from(await (await fetch(item.url)).arrayBuffer());
      if (!bytes) throw new Error("the image provider returned no image");

      const name = `${newId("img")}.png`;
      await fs.mkdir(dataPath("images"), { recursive: true });
      await fs.writeFile(dataPath("images", name), bytes);
      return { text: `Created an image for: "${prompt.slice(0, 120)}".`, artifactUrl: `/api/media?name=${name}` };
    },
  },
];
