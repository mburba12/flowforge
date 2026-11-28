import { expect, test, type APIRequestContext } from "@playwright/test";

// 21 CFR Part 11 mode, in a workspace of its own: switched on in Settings, an approval asks
// for an electronic signature, and the Audit trail shows the history, the signature and an
// intact integrity check.

const api = (process.env.E2E_API_BASE_URL ?? "http://127.0.0.1:8001").replace(/\/$/, "");
const tag = Date.now().toString(36);
const email = `part11-${tag}@example.com`;
const password = `Part11-${tag}-pass!`;

async function call(request: APIRequestContext, token: string, path: string, data?: unknown): Promise<Record<string, string>> {
  const response = await request.post(`${api}${path}`, { headers: { Authorization: `Bearer ${token}` }, data });
  expect(response.ok(), `${path}: ${await response.text()}`).toBeTruthy();
  return (await response.json()) as Record<string, string>;
}

test.describe.serial("21 CFR Part 11 mode in the browser", () => {
  let journalId = "";

  test("set up a workspace with a journal waiting for approval", async ({ request }) => {
    const signup = await request.post(`${api}/api/v1/auth/signup`, { data: { organization: `Part 11 Labs ${tag}`, name: "Quinn Quality", email, password } });
    expect(signup.status()).toBe(201);
    const token = (await signup.json()).access_token as string;
    await call(request, token, "/api/v2/currencies", { code: "USD", name: "US Dollar" }).catch(() => undefined);
    const calendar = await call(request, token, "/api/v2/fiscal-calendars", { name: "FY", start_month: 1 });
    const today = new Date();
    const start = new Date(Date.UTC(today.getUTCFullYear(), today.getUTCMonth(), 1)).toISOString().slice(0, 10);
    const end = new Date(Date.UTC(today.getUTCFullYear(), today.getUTCMonth() + 1, 0)).toISOString().slice(0, 10);
    const period = await call(request, token, "/api/v2/accounting-periods", { calendar_id: calendar.id, period_code: "P1", start_date: start, end_date: end });
    const ledger = await call(request, token, "/api/v2/ledgers", { code: "GL", name: "General Ledger", base_currency: "USD" });
    const cash = await call(request, token, "/api/v2/accounts", { ledger_id: ledger.id, account_code: "1000", name: "Cash", account_type: "asset", normal_balance: "debit", posting_allowed: true });
    const equity = await call(request, token, "/api/v2/accounts", { ledger_id: ledger.id, account_code: "3000", name: "Equity", account_type: "equity", normal_balance: "credit", posting_allowed: true });
    const journal = await call(request, token, "/api/v2/journals", {
      ledger_id: ledger.id,
      period_id: period.id,
      journal_date: start,
      description: "Batch release record",
      lines: [
        { account_id: cash.id, debit: "50.00", credit: "0", currency_code: "USD" },
        { account_id: equity.id, debit: "0", credit: "50.00", currency_code: "USD" },
      ],
    });
    journalId = journal.id;
  });

  test("an owner turns on Part 11 mode in Settings, then signs an approval", async ({ page }) => {
    await page.goto("/login");
    await page.locator("#email").fill(email);
    await page.locator("#password").fill(password);
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
    await expect(page).toHaveURL(/\/modules\/dashboard/);
    await page.goto("/modules/settings");
    const card = page.getByTestId("compliance-card");
    await expect(card).toContainText("off");
    await card.getByTestId("compliance-password").fill("wrong-password");
    await card.getByTestId("compliance-toggle").click();
    await expect(card.locator(".rwNotice.error")).toContainText("not right");
    await card.getByTestId("compliance-password").fill(password);
    await card.getByTestId("compliance-toggle").click();
    await expect(card.locator(".rwNotice.ok")).toContainText("is on");

    await page.goto("/modules/finance");
    await page.getByRole("tab", { name: "Journals" }).click();
    await page.getByTestId("journals-table").getByText("Batch release record").click();
    await page.getByTestId("journal-approve").click();
    const dialog = page.getByTestId("signature-dialog");
    await expect(dialog.getByTestId("signature-meaning")).toHaveText("Approved");
    await dialog.getByTestId("signature-password").fill("not-my-password");
    await dialog.getByTestId("signature-sign").click();
    await expect(dialog.locator(".rwNotice.error")).toContainText("not right");
    await dialog.getByTestId("signature-password").fill(password);
    await dialog.getByTestId("signature-reason").fill("Reviewed batch record");
    await dialog.getByTestId("signature-sign").click();
    await expect(dialog).toHaveCount(0);
    await expect(page.getByTestId("journals-table")).toContainText("approved");
  });

  test("the Audit trail shows the history, the signature and an intact check", async ({ page }) => {
    await page.goto("/login");
    await page.locator("#email").fill(email);
    await page.locator("#password").fill(password);
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
    await expect(page).toHaveURL(/\/modules\/dashboard/);
    await page.goto("/modules/audit");
    await page.getByTestId("history-record-filter").fill(journalId);
    await page.getByTestId("record-history").getByRole("button", { name: "Show" }).click();
    const history = page.getByTestId("history-table");
    await expect(history).toContainText("changed");
    await expect(history).toContainText("draft");
    await expect(history).toContainText("Electronic signature");
    await expect(page.getByTestId("signatures")).toContainText("Quinn Quality");
    await expect(page.getByTestId("signatures")).toContainText("Approved");
    await page.getByTestId("history-verify").click();
    await expect(page.getByTestId("history-integrity").locator(".rwNotice.ok")).toContainText("Intact");
    const [download] = await Promise.all([page.waitForEvent("download"), page.getByTestId("history-export").click()]);
    expect(download.suggestedFilename()).toMatch(/record-history/);
  });
});
