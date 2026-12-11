/**
 * Access gate for the whole app (SERVER ONLY, used by src/proxy.ts).
 *
 * Single-user app with no accounts, so access is one shared password sent as
 * HTTP Basic auth (the browser asks once and then sends it with every request,
 * including the API calls and the installed PWA).
 *
 *   GENIE_ACCESS_PASSWORD set              → password required.
 *   not set, NODE_ENV=production           → locked (503). Fails closed.
 *   not set, dev server / local run        → open.
 *   GENIE_ALLOW_OPEN_ACCESS=true           → open even in production, but
 *                                            ignored on Vercel (VERCEL=1).
 */
import { createHash, timingSafeEqual } from "node:crypto";

type Env = Record<string, string | undefined>;
export type AccessMode = "password" | "open" | "locked";

export function accessMode(env: Env = process.env): AccessMode {
  if (env.GENIE_ACCESS_PASSWORD?.trim()) return "password";
  const openFlag = env.GENIE_ALLOW_OPEN_ACCESS?.trim() === "true" && !env.VERCEL;
  if (openFlag || env.NODE_ENV !== "production") return "open";
  return "locked";
}

export type AccessDecision = { ok: true } | { ok: false; status: 401 | 503; message: string };

const digest = (s: string) => createHash("sha256").update(s, "utf8").digest();

/** Checks an `Authorization` header against GENIE_ACCESS_PASSWORD. The username is ignored. */
export function checkAccess(authorization: string | null, env: Env = process.env): AccessDecision {
  const mode = accessMode(env);
  if (mode === "open") return { ok: true };
  if (mode === "locked") {
    return { ok: false, status: 503, message: "Locked: set GENIE_ACCESS_PASSWORD on the server." };
  }

  const expected = env.GENIE_ACCESS_PASSWORD!.trim();
  const unauthorized = { ok: false as const, status: 401 as const, message: "Authentication required" };
  if (!authorization?.startsWith("Basic ")) return unauthorized;

  let supplied: string;
  try {
    const decoded = Buffer.from(authorization.slice(6).trim(), "base64").toString("utf8");
    const sep = decoded.indexOf(":");
    if (sep < 0) return unauthorized;
    supplied = decoded.slice(sep + 1);
  } catch {
    return unauthorized;
  }

  // Compare digests so the length of the password does not leak through timing.
  return timingSafeEqual(digest(supplied), digest(expected)) ? { ok: true } : unauthorized;
}

export function unauthorizedHeaders(): Record<string, string> {
  return { "WWW-Authenticate": 'Basic realm="Aladdin AI", charset="UTF-8"' };
}
