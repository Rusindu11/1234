/**
 * Code tools (SERVER ONLY).
 *
 * run_code executes JavaScript in a Node `vm` context with a timeout, no
 * require/process/fs, and code generation from strings disabled. `vm` is NOT a
 * hardened security boundary: for multi-user or untrusted deployments run the
 * snippet in an isolated container / microVM instead. See README → Security.
 */
import vm from "node:vm";
import { evaluateExpression } from "./calc";
import { truncate } from "../util/text";
import { obj, str, type ToolDef } from "./types";

const MAX_OUTPUT = 4000;

export function runJavaScript(code: string, timeoutMs = 1500): { output: string; value: string } {
  // console is implemented inside the sandbox so no host functions are exposed.
  const preamble = `
    var __logs = [];
    var console = {
      log: function () {
        __logs.push(Array.prototype.map.call(arguments, function (a) {
          return typeof a === "string" ? a : JSON.stringify(a);
        }).join(" "));
      }
    };
    console.error = console.log; console.warn = console.log; console.info = console.log;
  `;
  const context = vm.createContext(Object.create(null), {
    name: "aladdin-sandbox",
    codeGeneration: { strings: false, wasm: false },
  });
  const script = new vm.Script(`"use strict";\n${preamble}\n${code}\n;`, { filename: "snippet.js" });
  const value = script.runInContext(context, { timeout: timeoutMs });
  const logs = (context.__logs as string[] | undefined) ?? [];
  const output = logs.join("\n");
  const shown = value === undefined ? "" : typeof value === "string" ? value : safeJson(value);
  return { output: truncate(output, MAX_OUTPUT), value: truncate(shown, 1000) };
}

function safeJson(v: unknown): string {
  try {
    return JSON.stringify(v) ?? String(v);
  } catch {
    return String(v);
  }
}

/**
 * GENIE_ENABLE_CODE_EXEC=true|false wins. When unset, code runs only on a
 * local machine: hosted deployments (Vercel sets VERCEL=1) default to off.
 */
export function codeExecutionEnabled(env: Record<string, string | undefined> = process.env): boolean {
  const flag = env.GENIE_ENABLE_CODE_EXEC?.trim().toLowerCase();
  if (flag === "true") return true;
  if (flag === "false") return false;
  return !env.VERCEL;
}

export const codeTools: ToolDef[] = [
  {
    name: "run_code",
    description: "Run a short JavaScript snippet (1.5 s limit, no network or file access) and return console output and the final value.",
    parameters: obj({ code: str("JavaScript source. Use console.log to print results.") }, ["code"]),
    run: async (args) => {
      if (!codeExecutionEnabled()) {
        return { text: "Code execution is disabled on this server (GENIE_ENABLE_CODE_EXEC=false)." };
      }
      const { output, value } = runJavaScript(String(args.code).slice(0, 8000));
      const parts = [output && `stdout:\n${output}`, value && `result: ${value}`].filter(Boolean);
      return { text: parts.join("\n") || "Code ran successfully with no output." };
    },
  },
  {
    name: "calculate",
    description: "Evaluate an arithmetic expression exactly (supports + - * / % ^, parentheses, sqrt, abs, round, min, max).",
    parameters: obj({ expression: str("Expression such as 12*(3+4) or sqrt(81).") }, ["expression"]),
    run: async (args) => {
      const value = evaluateExpression(String(args.expression));
      return { text: `${String(args.expression)} = ${Number(value.toPrecision(12))}` };
    },
  },
];
