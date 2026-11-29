import { expect, test, type APIRequestContext } from "@playwright/test";

// Importing stock counts from CSV: one file already in Inventory → Files, one chosen from the
// computer. Unknown SKUs and warehouses are created, the value is posted to the ledger, and a
// second count sets on-hand to the counted number (not added on top).

const api = (process.env.E2E_API_BASE_URL ?? "http://127.0.0.1:8001").replace(/\/$/, "");
const tag = Date.now().toString(36);
const email = `stock-${tag}@example.com`;
const password = `Stock-${tag}-pass!`;

async function call(request: APIRequestContext, token: string, path: string, data?: unknown): Promise<Record<string, string>> {
  const response = await request.post(`${api}${path}`, { headers: { Authorization: `Bearer ${token}` }, data });
  expect(response.ok(), `${path}: ${await response.text()}`).toBeTruthy();
  return (await response.json()) as Record<string, string>;
}

test.describe.serial("Import stock counts from CSV", () => {
  test("set up a workspace with a ledger and a count sheet in Files", async ({ request }) => {
    const signup = await request.post(`${api}/api/v1/auth/signup`, { data: { organization: `Stock Co ${tag}`, name: "Casey Counter", email, password } });
    expect(signup.status()).toBe(201);
    const token = (await signup.json()).access_token as string;
    await call(request, token, "/api/v2/currencies", { code: "USD", name: "US Dollar" }).catch(() => undefined);
    const calendar = await call(request, token, "/api/v2/fiscal-calendars", { name: "FY", start_month: 1 });
    const today = new Date();
    const start = new Date(Date.UTC(today.getUTCFullYear(), today.getUTCMonth(), 1)).toISOString().slice(0, 10);
    const end = new Date(Date.UTC(today.getUTCFullYear(), today.getUTCMonth() + 1, 0)).toISOString().slice(0, 10);
    await call(request, token, "/api/v2/accounting-periods", { calendar_id: calendar.id, period_code: "P1", start_date: start, end_date: end });
    const ledger = await call(request, token, "/api/v2/ledgers", { code: "GL", name: "General Ledger", base_currency: "USD" });
    const account = (code: string, name: string, type: string, normal: string) =>
      call(request, token, "/api/v2/accounts", { ledger_id: ledger.id, account_code: code, name, account_type: type, normal_balance: normal, posting_allowed: true });
    await account("1300", "Inventory", "asset", "debit");
    await account("5000", "Cost of goods sold", "expense", "debit");
    await account("3000", "Opening balance equity", "equity", "credit");
    const upload = await request.post(`${api}/api/v1/files`, {
      headers: { Authorization: `Bearer ${token}` },
      multipart: {
        section: "inventory",
        file: { name: "count_a.csv", mimeType: "text/csv", buffer: Buffer.from("sku,quantity,warehouse,unit_cost\r\nSKU-A,10,MAIN,2.50\r\n") },
      },
    });
    expect(upload.ok(), await upload.text()).toBeTruthy();
  });

  test("import from Files and from the computer, then a recount sets the number", async ({ page }) => {
    await page.goto("/login");
    await page.locator("#email").fill(email);
    await page.locator("#password").fill(password);
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
    await expect(page).toHaveURL(/\/modules\/dashboard/);
    await page.goto("/modules/inventory");

    const context = page.getByRole("region", { name: "Posting context" });
    await context.getByLabel("Ledger").selectOption({ label: "GL — General Ledger" });
    await context.getByLabel("Period").selectOption({ index: 1 });
    await context.getByLabel("Adjustment offset account").selectOption({ label: "3000 Opening balance equity" });

    const card = page.getByTestId("stock-import");
    await card.getByTestId("stock-import-from-files").click();
    const preview = card.getByTestId("stock-import-preview");
    await expect(preview).toContainText("SKU-A");
    await card.getByTestId("stock-import-input").setInputFiles({
      name: "count_b.csv",
      mimeType: "text/csv",
      buffer: Buffer.from('"sku","qty","warehouse","name"\nSKU-B,4,MAIN,"Widget, blue"\n'),
    });
    // Choosing a file replaces the preview with that file's rows.
    await expect(preview).toContainText("SKU-B");
    await card.getByLabel("Inventory account for new products").selectOption({ label: "GL · 1300 Inventory" });
    await card.getByLabel("Cost-of-goods account for new products").selectOption({ label: "GL · 5000 Cost of goods sold" });
    await card.getByTestId("stock-import-apply").click();
    await expect(card.locator(".rwNotice.ok")).toContainText("1 stock line adjusted; created 1 product and 1 warehouse");

    await card.getByTestId("stock-import-from-files").click();
    await expect(preview).toContainText("SKU-A");
    await card.getByTestId("stock-import-apply").click();
    await expect(card.locator(".rwNotice.ok")).toContainText("1 stock line adjusted; created 1 product");

    const stock = page.getByTestId("stock-table");
    await expect(stock).toContainText("SKU-A");
    await expect(stock).toContainText("SKU-B Widget, blue");

    // Recount: SKU-A was 10, the count says 7 → on hand becomes 7.
    await card.getByTestId("stock-import-input").setInputFiles({ name: "recount.csv", mimeType: "text/csv", buffer: Buffer.from("sku,quantity,warehouse\nsku-a,7,main\n") });
    await expect(preview).toContainText("sku-a");
    await card.getByTestId("stock-import-apply").click();
    await expect(card.locator(".rwNotice.ok")).toContainText("1 stock line adjusted.");
    await expect(stock.getByRole("row").filter({ hasText: "SKU-A" })).toContainText("7");

    // A file without the needed columns is explained, not silently ignored.
    await card.getByTestId("stock-import-input").setInputFiles({ name: "notes.csv", mimeType: "text/csv", buffer: Buffer.from("hello,world\n1,2\n") });
    await expect(card.locator(".rwNotice.error")).toContainText("No sku or quantity column");
  });
});
