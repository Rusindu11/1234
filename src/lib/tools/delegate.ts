/** Lets the Genie hand a focused job to a specialist agent (SERVER ONLY). */
import { isSpecialist } from "../agents/definitions";
import { obj, str, type ToolDef } from "./types";

export const delegateTools: ToolDef[] = [
  {
    name: "delegate_to_agent",
    description:
      "Hand a focused job to a specialist: research (web facts), coding (code/calculations), creative (images, stories, posts), or task (calendar, notes). Give a complete, self-contained brief.",
    parameters: obj(
      {
        agent: str("Which specialist to use.", { enum: ["research", "coding", "creative", "task"] }),
        task: str("A complete brief for the specialist, including all needed details."),
      },
      ["agent", "task"],
    ),
    run: async (args, ctx) => {
      const agent = String(args.agent);
      if (!isSpecialist(agent)) throw new Error(`unknown agent "${agent}"`);
      if (!ctx.delegate) throw new Error("delegation is not available here");
      const text = await ctx.delegate(agent, String(args.task));
      return { text };
    },
  },
];
