import { expect, test, type APIRequestContext } from "@playwright/test";

// Files uploaded to a section's Files drawer are only stored; "Import" next to a CSV or
// statement hands it to that section's importer. Also covers the bank formats that used to
// fail: Wells Fargo (no header row) and credit cards that show purchases as positive.

const api = (process.env.E2E_API_BASE_URL ?? "http://127.0.0.1:8001").replace(/\/$/, "");
const tag = Date.now().toString(36);
const email = `files-${tag}@example.com`;
const password = `Files-${tag}-pass!`;

async function store(request: APIRequestContext, token: string, section: string, name: string, body: string): Promise<string> {
  const response = await request.post(`${api}/api/v1/files`, {
    headers: { Authorization: `Bearer ${token}` },
    multipart: { section, file: { name, mimeType: "text/csv", buffer: Buffer.from(body) } },
  });
  expect(response.ok(), await response.text()).toBeTruthy();
  return ((await response.json()) as { id: string }).id;
}

test.describe.serial("Import from the Files drawer", () => {
  test("set up a workspace with files waiting in Banking, Shipping and Inventory", async ({ request }) => {
    const signup = await request.post(`${api}/api/v1/auth/signup`, { data: { organization: `Files Co ${tag}`, name: "Frankie Files", email, password } });
    expect(signup.status()).toBe(201);
    const token = (await signup.json()).access_token as string;
    await store(request, token, "banking", "Checking1.csv", '"11/07/2026","-45.20","*","","AMAZON MKTPLACE"\n"11/08/2026","2500.00","*","1043","PAYROLL ACME"\n');
    await store(request, token, "shipping", "tracking.csv", "Tracking number,Reference\n1Z999AA10123456784,PO-77\n");
    await store(request, token, "inventory", "count.csv", "sku,quantity,warehouse\nSKU-Z,5,MAIN\n");
    await store(request, token, "inventory", "warehouses.csv", "Code,Name,Notes\nNORTH,North warehouse,Main dock\nSOUTH,South warehouse,\n");
  });

  test("Banking: import a Wells Fargo file from Files, then a credit card statement", async ({ page }) => {
    await page.goto("/login");
    await page.locator("#email").fill(email);
    await page.locator("#password").fill(password);
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
    await expect(page).toHaveURL(/\/modules\/dashboard/);

    await page.goto("/modules/banking");
    await page.getByTestId("section-files-button").click();
    await page.getByTestId("files-drawer").getByRole("button", { name: "Import Checking1.csv" }).click();
    await expect(page.getByTestId("files-drawer")).toHaveCount(0);
    await expect(page.getByTestId("statement-preset")).toContainText("Checking1.csv");
    await page.getByTestId("statement-account-name").fill("Wells checking");
    await page.getByTestId("statement-import").click();
    await expect(page.locator(".rwNotice.ok")).toContainText("Imported 2 transactions");
    const txns = page.getByTestId("bank-transactions");
    await expect(txns.getByRole("row").filter({ hasText: "AMAZON MKTPLACE" })).toContainText("45.20");
    await expect(txns.getByRole("row").filter({ hasText: "PAYROLL ACME" })).toContainText("2,500.00");
    // The statement is not stored a second time: the drawer still lists one file.
    await page.getByTestId("section-files-button").click();
    await expect(page.getByTestId("files-drawer").getByTestId("file-table").getByRole("row")).toHaveCount(2);
    await page.getByRole("button", { name: "Close files" }).click();

    await page.getByTestId("import-statement").click();
    await page.getByTestId("statement-file").setInputFiles({
      name: "amex.csv",
      mimeType: "text/csv",
      buffer: Buffer.from("Date,Description,Amount\n11/09/2026,AIRLINE TICKET,612.40\n11/10/2026,PAYMENT - THANK YOU,-300.00\n"),
    });
    await page.getByTestId("statement-account").selectOption("new");
    await page.getByTestId("statement-account-name").fill("Amex card");
    await page.getByTestId("statement-card").check();
    await page.getByTestId("statement-import").click();
    await expect(page.locator(".rwNotice.ok")).toContainText("Imported 2 transactions");
    const ticket = txns.getByRole("row").filter({ hasText: "AIRLINE TICKET" });
    // Money in is the 4th column, money out the 5th: the purchase is money out.
    await expect(ticket.getByRole("cell").nth(4)).toContainText("612.40");
    await expect(ticket.getByRole("cell").nth(3)).toHaveText("");
  });

  test("Shipping imports tracking numbers from Files; the Files page sends a count sheet to Inventory", async ({ page }) => {
    await page.goto("/login");
    await page.locator("#email").fill(email);
    await page.locator("#password").fill(password);
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
    await expect(page).toHaveURL(/\/modules\/dashboard/);

    await page.goto("/modules/shipping");
    await page.getByTestId("section-files-button").click();
    await page.getByTestId("files-drawer").getByRole("button", { name: "Import tracking.csv" }).click();
    await expect(page.locator(".rwNotice.ok")).toContainText("added 1 shipment");
    await expect(page.getByTestId("shipments")).toContainText("1Z999AA10123456784");

    // From the all-files page, Import goes to the Inventory importer with the file loaded.
    await page.goto("/modules/documents");
    await page.getByRole("button", { name: "Import count.csv" }).click();
    await expect(page).toHaveURL(/\/modules\/inventory$/);
    await expect(page.getByTestId("stock-import-preview")).toContainText("SKU-Z");
  });

  test("any section: a spreadsheet's rows become records", async ({ page }) => {
    await page.goto("/login");
    await page.locator("#email").fill(email);
    await page.locator("#password").fill(password);
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
    await expect(page).toHaveURL(/\/modules\/dashboard/);

    await page.goto("/modules/inventory");
    await page.getByTestId("section-files-button").click();
    const drawer = page.getByTestId("files-drawer");
    await drawer.getByRole("button", { name: "Import records from warehouses.csv" }).click();
    const importer = drawer.getByTestId("record-import");
    await expect(importer).toContainText("2 rows found");
    // Choose what each row creates: a warehouse.
    const kind = importer.getByTestId("import-kind");
    const labels = await kind.locator("option").allTextContents();
    const warehouse = labels.find((l) => /warehouse/i.test(l) && !/location|transfer|stock/i.test(l));
    expect(warehouse, labels.join(" | ")).toBeTruthy();
    await kind.selectOption({ label: warehouse! });
    // Code and Name are matched to their columns; Notes is simply not used.
    await expect(importer.getByTestId("import-mapping")).toContainText("Code");
    await importer.getByTestId("import-run").click();
    await expect(importer.getByTestId("import-result")).toContainText("Imported 2 of 2");
    await drawer.getByRole("button", { name: "Close files" }).click();
    await page.getByRole("tab", { name: "Warehouses & locations" }).click();
    await expect(page.getByTestId("warehouses-table")).toContainText("North warehouse");
  });
});
