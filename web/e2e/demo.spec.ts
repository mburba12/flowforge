import { expect, test } from "@playwright/test";

// "Try the demo" from the website: a visitor gets their own made-up company, signed in,
// with a banner saying so; things that reach real people or money are refused with a
// clear message. Skipped when the API under test has the demo turned off.

const api = (process.env.E2E_API_BASE_URL ?? "http://127.0.0.1:8001").replace(/\/$/, "");

test("a visitor starts the demo and lands in their own demo company", async ({ page, request }) => {
  const config = await request.get(`${api}/api/v1/demo/config`);
  test.skip(!config.ok() || !(await config.json()).enabled, "the demo is turned off on this API");

  await page.goto("/demo");
  await expect(page.getByRole("heading", { name: "Try Krov WorkAgent" })).toBeVisible();
  await page.getByTestId("demo-start-button").click();
  const outcome = await Promise.race([
    page.waitForURL(/\/modules\/dashboard/, { timeout: 30_000 }).then(() => "in"),
    page.locator(".loginError").waitFor({ timeout: 30_000 }).then(() => "refused"),
  ]);
  test.skip(outcome === "refused", "no demo company was ready (they are filled in the background)");

  await expect(page.getByTestId("demo-banner")).toContainText("Demo company");
  await expect(page.getByTestId("krov-ai-button")).toBeVisible();

  // A demo company cannot add people (they would get real sign-ins).
  const refused = await page.evaluate(async () => {
    const token = JSON.parse(sessionStorage.getItem("flowforge.session") ?? "{}").accessToken as string;
    const response = await fetch("/api/flowforge/api/v1/users", {
      method: "POST",
      headers: { authorization: `Bearer ${token}`, "content-type": "application/json" },
      body: JSON.stringify({ email: "someone@example.com", display_name: "Someone", password: "Someone-pass-123" }),
    });
    return { status: response.status, body: await response.json() };
  });
  expect(refused.status).toBe(403);
  expect(refused.body.detail.code).toBe("demo_limited");

  // Signed out (new tab, expired sign-in): /demo brings the same browser back in.
  await page.evaluate(() => {
    for (const key of Object.keys(sessionStorage)) sessionStorage.removeItem(key);
  });
  await page.goto("/demo");
  await page.waitForURL(/\/modules\/dashboard/);
  await expect(page.getByTestId("demo-banner")).toBeVisible();
});
