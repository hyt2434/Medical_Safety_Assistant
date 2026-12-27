import { MAJOR, approvedSchedule, as, expect, idle, newPerson, openWorkflow, prescription, reads, shot, signIn, ok, test } from "./pa5.helpers";

// Reproduction of open defects. Every preparation step must work; only the last check, which states the correct
// behaviour, is expected to fail. The test turns red as soon as the defect is fixed. These are not counted as test cases.
async function stillOpen(id: string, correctBehaviour: () => Promise<void>) {
  let broken = false;
  try { await correctBehaviour(); } catch { broken = true; }
  expect(broken, `${id} no longer occurs: close it in the bug report`).toBe(true);
}
const TIMES = ["08:00", "20:00"], TIMING = "uống lúc 08:00 và 20:00";

test("B018 results page links to a request form that is not connected to the server", async ({ browser }) => {
  const p = await newPerson(browser); const wf = await prescription(p, MAJOR);
  await openWorkflow(p, wf, "/results"); await shot(p.page, "results-navigation", true);
  await p.page.getByRole("navigation", { name: "Các bước liên quan" }).getByRole("link", { name: "Yêu cầu chuyên gia" }).click();
  await expect(p.page.getByRole("link", { name: "Yêu cầu chuyên gia" }).first()).toBeVisible(); await p.page.waitForTimeout(1500); await shot(p.page, "request-form", true);
  await stillOpen("B018", () => expect(p.page.getByText("Chưa có kết quả để gửi review")).toHaveCount(0, { timeout: 3000 }));
});
test("B020 schedule page shows internal status codes", async ({ browser }) => {
  test.setTimeout(180000);
  const p = await newPerson(browser); await approvedSchedule(browser, p, MAJOR, TIMES, TIMING);
  await p.page.goto("/reminders"); await expect(p.page.getByRole("heading", { name: MAJOR[0] }).first()).toBeVisible(); await shot(p.page, "raw-status", true);
  const text = reads(await p.page.locator("main").textContent());
  await stillOpen("B020", async () => expect(text).not.toMatch(/HCP_VERIFIED|APPROVED/));
});
test("B021 a refused role switch gives no message", async ({ browser }) => {
  const p = await signIn(browser, "multi.demo@example.com", "Multi-role-2026"); await ok(p.api.post("/api/auth/switch-context", { data: { context: "hcp" } }));
  await p.page.route("**/api/auth/switch-context", (route) => route.fulfill({ status: 403, json: { detail: "Vai trò đã bị thu hồi" } }));
  await p.page.goto("/hcp"); await expect(p.page.getByLabel("Ngữ cảnh đang mở")).toBeVisible(); await shot(p.page, "before-switch"); const answer = p.page.waitForResponse("**/api/auth/switch-context");
  await p.page.getByLabel("Ngữ cảnh đang mở").selectOption("medical_reviewer"); expect((await answer).status()).toBe(403);
  await p.page.waitForTimeout(1500); await shot(p.page, "refused-switch");
  await stillOpen("B021", () => expect(p.page.locator("body")).toContainText(/thu hồi|không thể|không có quyền|từ chối/i, { timeout: 3000 }));
});
test("B016 dose history offers no medicine filter", async ({ browser }) => {
  test.setTimeout(180000);
  const p = await newPerson(browser); await approvedSchedule(browser, p, MAJOR, TIMES, TIMING);
  await p.page.goto("/dose-history"); await expect(p.page.getByRole("heading").first()).toBeVisible(); await p.page.waitForTimeout(1500); await shot(p.page, "dose-history", true);
  const main = p.page.locator("main");
  await stillOpen("B016", () => expect(main.getByRole("combobox").or(main.getByRole("searchbox"))).not.toHaveCount(0, { timeout: 3000 }));
});
test("B024 HCP overview does not match the assigned cases of the same account", async ({ browser }) => {
  const { page, api, name } = await as(browser, "hcp"); await page.goto("/hcp"); await expect(page.getByText("Dữ liệu mẫu").first()).toBeVisible(); await page.waitForTimeout(1000); await shot(page, "overview", true);
  const overview = reads(await page.locator("main").innerText()); const cases = await ok(api.get("/api/v1/hcp/cases")); await page.goto("/hcp/queue"); await page.waitForTimeout(1500); await shot(page, "queue-same-account");
  test.info().annotations.push({ type: "actual", description: `${name}: the server returns ${cases.length} cases; the overview lists ${(overview.match(/BN00\d{3}/g) ?? []).join(", ")}.` });
  await stillOpen("B024", async () => expect(overview).not.toMatch(/BN00\d{3}/));
});
test("B026 a question about an unknown name is answered with the previous medicine", async ({ browser }) => {
  test.setTimeout(180000);
  const { page } = await newPerson(browser); await page.goto("/chat"); await idle(page); const log = page.getByRole("log", { name: "Hội thoại đã lưu" });
  const ask = async (text: string) => {
    await page.getByLabel("Tin nhắn", { exact: true }).fill(text); const reply = page.waitForResponse((r) => r.url().includes("/api/v1/intake/messages"));
    await page.getByRole("button", { name: "Gửi tin nhắn", exact: true }).click(); expect((await reply).status()).toBe(200); await idle(page); await expect(log.getByText(text)).toBeVisible();
    return reads(await log.locator(":scope > *").last().innerText());
  };
  await ask("Vascam có hoạt chất gì?"); const answer = await ask("Zorbinex dùng để làm gì?"); await shot(page, "previous-medicine", true);
  test.info().annotations.push({ type: "actual", description: `Answer to the question about Zorbinex: "${answer}"` });
  await stillOpen("B026", async () => expect(answer).not.toMatch(/Vascam|amlodipin/i));
});
