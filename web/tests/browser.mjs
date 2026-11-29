/** Run only against a disposable deployment. No payment or privileged actions. */
import assert from "node:assert/strict";
import { randomBytes } from "node:crypto";
import { mkdir } from "node:fs/promises";
import { chromium } from "playwright-core";
let stage = "browser launch";
process.once("uncaughtException", (e) => {
  if (process.env.GITHUB_ACTIONS)
    console.error(
      `::error title=Browser test (${stage})::${String(e.message).slice(0, 700).replaceAll("\n", "%0A")}`,
    );
  console.error(e);
  process.exit(1);
});
const origin = process.env.TEST_ORIGIN;
if (!origin) throw new Error("Set TEST_ORIGIN to the test deployment.");
const browser = await chromium.launch({
  headless: true,
  executablePath: process.env.CHROME_BIN || undefined,
  args: [
    "--no-sandbox",
    "--disable-dev-shm-usage",
    "--disable-gpu",
    ...(process.env.RS_SINGLE_PROCESS
      ? ["--no-zygote", "--single-process"]
      : []),
  ],
});
const page = await browser.newPage({ viewport: { width: 1368, height: 900 } }),
  errors = [];
page.on("pageerror", (e) => errors.push(e.message));
page.setDefaultTimeout(15000);
const email = `qa-${randomBytes(7).toString("hex")}@example.test`,
  pw = randomBytes(20).toString("base64url");
const out = process.env.TEST_OUTPUT || "test-results";
await mkdir(out, { recursive: true });
try {
  stage = "workspace navigation";
  await page.goto(origin);
  await page.getByRole("button", { name: "Gateway online" }).waitFor();
  await page.screenshot({ path: out + "/overview.png" });
  stage = "tool search";
  await page.getByRole("button", { name: "View all tools" }).click();
  await page.getByRole("button", { name: "Research", exact: true }).click();
  assert.equal(await page.locator(".directory>button").count(), 4);
  await page.keyboard.press("Control+k");
  await page.getByPlaceholder("Find a tool or conversation…").fill("translat");
  await page
    .getByRole("dialog")
    .getByRole("button", { name: /Translator/ })
    .click();
  await page
    .getByRole("heading", { name: "Translator", exact: true })
    .waitFor();
  stage = "identity";
  await page.getByRole("button", { name: "Claim your free credits" }).click();
  await page.getByLabel("Display name", { exact: true }).fill("QA Creator");
  await page.getByLabel("Email address").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(pw);
  await page
    .getByRole("button", { name: "Create account", exact: true })
    .click();
  await page.getByText("Welcome to your workspace", { exact: true }).waitFor();
  stage = "generation and shared balance";
  await page.getByRole("button", { name: "New chat", exact: true }).click();
  await page
    .getByRole("textbox", { name: "Your prompt" })
    .fill("Give one short sentence welcoming a creator to the studio.");
  await page.getByRole("button", { name: "Send prompt" }).click();
  await page.waitForSelector(".message.assistant .message-text", {
    timeout: 120000,
  });
  assert(
    (await page.locator(".message.assistant .message-text").innerText()).trim()
      .length > 0,
  );
  // Android API contract, independent bearer session, same history and financial state.
  const login = await fetch(origin + "/api/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-RS-Client": "android" },
    body: JSON.stringify({ email, password: pw }),
  });
  assert.equal(login.status, 200);
  const { token } = await login.json();
  const headers = {
    Authorization: "Bearer " + token,
    "X-RS-Client": "android",
  };
  const [me, threads] = await Promise.all(
    ["/me", "/threads"].map(async (path) =>
      (await fetch(origin + "/api" + path, { headers })).json(),
    ),
  );
  assert.equal(me.balance, 99);
  assert.equal(threads.length, 1);
  stage = "library and preferences";
  await page.getByRole("button", { name: "History", exact: true }).click();
  await page
    .getByRole("button", { name: "Save conversation", exact: true })
    .click();
  await page.getByRole("button", { name: "Unsave conversation" }).waitFor();
  await page.getByRole("button", { name: "Saved items", exact: true }).click();
  assert.equal(await page.locator(".activity-row").count(), 1);
  await page.getByRole("button", { name: "Settings", exact: true }).click();
  await page.getByRole("button", { name: "Dark · Switch" }).click();
  await page.waitForFunction(
    () => document.documentElement.dataset.theme === "light",
  );
  await page.getByRole("button", { name: "Light · Switch" }).click();
  await page
    .getByRole("button", { name: "Credits & plans", exact: true })
    .click();
  await page.getByRole("button", { name: "Yearly", exact: true }).click();
  assert.equal(await page.locator(".plan").count(), 4);
  assert.equal(await page.locator(".plan .btn:disabled").count(), 4);
  stage = "permissions";
  await page.goto(origin + "/admin");
  await page.getByRole("button", { name: "Administrator sign-in" }).waitFor();
  assert.equal(
    (await fetch(origin + "/api/admin/finance", { headers })).status,
    403,
  );
  stage = "mobile layout";
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(origin);
  await page.getByRole("button", { name: "Gateway online" }).waitFor();
  assert(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  );
  await page.screenshot({ path: out + "/mobile.png" });
  await page.getByRole("button", { name: "Open navigation" }).click();
  await page.getByRole("button", { name: "History", exact: true }).click();
  await page.getByRole("heading", { name: "History", exact: true }).waitFor();
  stage = "account deletion";
  const erased = await fetch(origin + "/api/me/delete", {
    method: "POST",
    headers: { ...headers, "Content-Type": "application/json" },
    body: JSON.stringify({ confirmation: "DELETE MY WORKSPACE", password: pw }),
  });
  assert.equal(erased.status, 200);
  assert.deepEqual(errors, []);
  console.log(
    "PASS: desktop, mobile, auth, generation, sync, bookmark, theme, packages, RBAC, privacy.",
  );
} finally {
  await browser.close();
}
