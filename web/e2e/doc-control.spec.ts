import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

// Document control in a workspace of its own: an author drafts an SOP and sends it for
// approval; the approver signs electronically (the signature dialog), the SOP becomes
// effective with the signature shown, and its complete record can be exported.

const api = (process.env.E2E_API_BASE_URL ?? "http://127.0.0.1:8001").replace(/\/$/, "");
const tag = Date.now().toString(36);
const author = { email: `dc-author-${tag}@example.com`, password: `DocCtl-${tag}-pass!` };
const approver = { email: `dc-approver-${tag}@example.com`, password: `DocApp-${tag}-pass!`, name: "Avery Approver" };
const title = `Instrument cleaning ${tag}`;

async function signInAs(page: Page, who: { email: string; password: string }) {
  await page.goto("/login");
  await page.locator("#email").fill(who.email);
  await page.locator("#password").fill(who.password);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page).toHaveURL(/\/modules\/dashboard/);
}

async function setUp(request: APIRequestContext) {
  const signup = await request.post(`${api}/api/v1/auth/signup`, { data: { organization: `Ortho Instruments ${tag}`, name: "Dana Author", email: author.email, password: author.password } });
  expect(signup.status()).toBe(201);
  const token = (await signup.json()).access_token as string;
  const made = await request.post(`${api}/api/v1/users`, {
    headers: { Authorization: `Bearer ${token}` },
    data: { email: approver.email, display_name: approver.name, password: approver.password, roles: ["Approver"] },
  });
  expect(made.ok(), await made.text()).toBeTruthy();
}

test.describe.serial("Document control in the browser", () => {
  test("set up a workspace with an author and an approver", async ({ request }) => {
    await setUp(request);
  });

  test("the author drafts an SOP and sends it for approval", async ({ page }) => {
    await signInAs(page, author);
    await page.goto("/modules/doc-control");
    await expect(page.getByRole("heading", { name: "Document control" })).toBeVisible();
    await page.getByRole("tab", { name: "Documents" }).click();
    await page.getByTestId("dc-new-document").click();
    const form = page.getByTestId("dc-new-form");
    await form.getByTestId("dc-new-type").selectOption({ label: "Standard operating procedure (SOP-…)" });
    await form.getByTestId("dc-new-title").fill(title);
    await form.getByTestId("dc-new-content").fill("1. Rinse instruments.\n2. Inspect under magnification.");
    await form.getByTestId("dc-create").click();
    await expect(page.getByTestId("dc-document")).toContainText("SOP-0001");
    await page.getByTestId("dc-revisions").getByText("1.0").click();
    const route = page.getByTestId("dc-route");
    await route.getByTestId(`dc-approver-${approver.email}`).check();
    await route.getByTestId("dc-submit").click();
    await expect(page.locator(".rwNotice.ok")).toContainText("Sent for review");
    await expect(page.getByTestId("dc-revision")).toContainText("In review");
  });

  test("the approver signs, and the SOP becomes effective", async ({ page }) => {
    await signInAs(page, approver);
    await page.goto("/modules/doc-control");
    const tasks = page.getByTestId("dc-my-tasks");
    await expect(tasks).toContainText("SOP-0001");
    await tasks.getByRole("button", { name: "Open" }).click();
    await page.getByTestId("dc-approve").click();
    const dialog = page.getByTestId("signature-dialog");
    await expect(dialog.getByTestId("signature-meaning")).toHaveText("Approved");
    await dialog.getByTestId("signature-password").fill("not-my-password");
    await dialog.getByTestId("signature-sign").click();
    await expect(dialog.locator(".rwNotice.error")).toContainText("not right");
    await dialog.getByTestId("signature-password").fill(approver.password);
    await dialog.getByTestId("signature-sign").click();
    await expect(dialog).toHaveCount(0);
    await expect(page.getByTestId("dc-revision")).toContainText("Effective");
    await expect(page.getByTestId("dc-signatures")).toContainText(`${approver.name} · Approved`);
  });

  test("the author sees it effective, with its audit trail and export", async ({ page }) => {
    await signInAs(page, author);
    await page.goto("/modules/doc-control");
    await page.getByRole("tab", { name: "Documents" }).click();
    await page.getByLabel("Search documents").fill("cleaning");
    await page.getByTestId("dc-documents").getByText(title).click();
    await expect(page.getByTestId("dc-document")).toContainText("Effective");
    await expect(page.getByTestId("dc-activity")).toContainText("made effective");
    const download = page.waitForEvent("download");
    await page.getByTestId("dc-export").click();
    expect((await download).suggestedFilename()).toBe("SOP-0001-record.json");
  });
});
