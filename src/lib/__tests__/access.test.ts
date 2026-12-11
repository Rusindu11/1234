import { describe, expect, it } from "vitest";
import { accessMode, checkAccess } from "@/lib/security/access";

const basic = (user: string, pass: string) => `Basic ${Buffer.from(`${user}:${pass}`).toString("base64")}`;

describe("access gate", () => {
  it("locks production without a password (fail closed)", () => {
    const env = { NODE_ENV: "production" };
    expect(accessMode(env)).toBe("locked");
    const d = checkAccess(basic("x", "anything"), env);
    expect(d.ok).toBe(false);
    if (!d.ok) expect(d.status).toBe(503);
  });

  it("stays open in development without a password", () => {
    expect(accessMode({ NODE_ENV: "development" })).toBe("open");
    expect(checkAccess(null, { NODE_ENV: "development" }).ok).toBe(true);
  });

  it("requires the password when one is set, any username", () => {
    const env = { NODE_ENV: "production", GENIE_ACCESS_PASSWORD: "s3cret-phrase" };
    expect(accessMode(env)).toBe("password");
    expect(checkAccess(basic("genie", "s3cret-phrase"), env).ok).toBe(true);
    expect(checkAccess(basic("whoever", "s3cret-phrase"), env).ok).toBe(true);
    const wrong = checkAccess(basic("genie", "s3cret-phrase!"), env);
    expect(wrong.ok).toBe(false);
    if (!wrong.ok) expect(wrong.status).toBe(401);
  });

  it("rejects missing or malformed headers", () => {
    const env = { NODE_ENV: "production", GENIE_ACCESS_PASSWORD: "s3cret-phrase" };
    expect(checkAccess(null, env).ok).toBe(false);
    expect(checkAccess("Bearer s3cret-phrase", env).ok).toBe(false);
    expect(checkAccess("Basic !!!not-base64-without-colon", env).ok).toBe(false);
    expect(checkAccess(`Basic ${Buffer.from("nocolon").toString("base64")}`, env).ok).toBe(false);
  });

  it("allows an explicit open flag off Vercel only", () => {
    expect(accessMode({ NODE_ENV: "production", GENIE_ALLOW_OPEN_ACCESS: "true" })).toBe("open");
    expect(accessMode({ NODE_ENV: "production", GENIE_ALLOW_OPEN_ACCESS: "true", VERCEL: "1" })).toBe("locked");
  });

  it("a password always wins over the open flag", () => {
    const env = { NODE_ENV: "production", GENIE_ALLOW_OPEN_ACCESS: "true", GENIE_ACCESS_PASSWORD: "pw-pw-pw" };
    expect(accessMode(env)).toBe("password");
  });
});
