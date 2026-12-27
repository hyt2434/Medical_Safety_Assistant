import type { Browser, Page } from "@playwright/test";
import { test, expect, call, confirmedMedicines, DOMESIM, HATACIL, patient } from "./helpers";

const PANADOL = { name: "Panadol Viên Sủi", strength: "500mg" };
const button = (page: Page, name: string) => page.getByRole("button", { name, exact: true });
const idle = (page: Page) => expect(page.locator(".intake-workspace")).toHaveAttribute("aria-busy", "false");

async function openIntake(browser: Browser, mode = "manual") {
  const { page } = await patient(browser);
  await page.goto(`/intake?mode=${mode}`);
  await idle(page);
  return page;
}
/** Pick the product in the catalog and save it to the draft. */
async function add(page: Page, { name, strength }: typeof HATACIL) {
  await page.getByRole("textbox", { name: "Tìm thuốc trong danh mục", exact: true }).fill(name);
  await page.getByRole("button", { name: new RegExp(`^Chọn ${name} — `) }).first().click();
  await page.getByLabel("Hàm lượng theo nhãn", { exact: true }).fill(strength);
  await page.getByLabel("Liều mỗi lần", { exact: true }).fill("1 viên");
  await page.getByLabel("Thời điểm dùng", { exact: true }).fill("08:00");
  await button(page, "Lưu thuốc vào bản nháp").click();
  await expect(button(page, "Lưu thuốc vào bản nháp")).toHaveCount(0);
  await idle(page);
}
async function confirm(page: Page) {
  await page.getByRole("button", { name: "Tiếp tục xác nhận" }).click();
  await page.getByRole("region", { name: "Bản nháp đã lưu trên máy chủ" }).getByRole("checkbox").check();
  await button(page, "Xác nhận danh sách").click();
  await expect(page).toHaveURL(/\/results/);
}
async function check(browser: Browser, medicines: (typeof HATACIL)[]) {
  const page = await openIntake(browser);
  for (const medicine of medicines) await add(page, medicine);
  await confirm(page);
  await button(page, "Nhận diện và đánh giá tương tác").click();
  await idle(page);
  await expect(results(page)).toBeVisible();
  return page;
}
const results = (page: Page) => page.getByRole("region", { name: "Kết quả tương tác thực tế" });

// UC-02 Enter and Confirm Medication Information
test("medicines chosen in the catalog are confirmed", { tag: ["@UC-02", "@F-02.0", "@real-api"] }, async ({ browser }) => {
  const page = await openIntake(browser);
  await add(page, HATACIL);
  await add(page, DOMESIM);
  await confirm(page);
  const entries = await call(page, "GET", "/api/v1/reminders/entries");
  expect(entries.map((row: { name: string }) => row.name).sort()).toEqual([DOMESIM.name, HATACIL.name]);
});

test("the draft survives a reload before it is confirmed", { tag: ["@UC-02", "@F-02.0", "@real-api"] }, async ({ browser }) => {
  const page = await openIntake(browser);
  await add(page, HATACIL);
  await page.reload();
  await idle(page);
  await expect(page.getByRole("main")).toContainText("Hatacil 500");
  await confirm(page);
});

test("a name that is not in the catalog cannot be saved as a product", { tag: ["@UC-02", "@F-02.1", "@real-api"] }, async ({ browser }) => {
  const page = await openIntake(browser);
  await page.getByRole("textbox", { name: "Tìm thuốc trong danh mục", exact: true }).fill("zzzz không tồn tại");
  await expect(page.getByRole("button", { name: /^Chọn / })).toHaveCount(0);
  await expect(button(page, "Lưu thuốc vào bản nháp")).toHaveCount(0);
});

test("a file that is not an image is refused and typing still works", { tag: ["@UC-02", "@F-02.2", "@real-api"] }, async ({ browser }) => {
  const page = await openIntake(browser, "image");
  const workflow = await call(page, "POST", "/api/v1/intake/workflows", {});
  const response = await page.request.post(`/api/v1/intake/workflows/${workflow.workflow_id}/ocr`, {
    multipart: { revision: String(workflow.revision), file: { name: "toa.txt", mimeType: "text/plain", buffer: Buffer.from("Hatacil 500") } } });
  expect(response.status()).toBe(415);
  await page.getByRole("button", { name: "Nhập bằng tay" }).click();
  await add(page, HATACIL);
  await expect(page.getByRole("main")).toContainText("Hatacil 500");
});

test("a list the patient does not confirm is never used", { tag: ["@UC-02", "@F-02.3", "@real-api"] }, async ({ browser }) => {
  const page = await openIntake(browser);
  await add(page, HATACIL);
  await page.getByRole("button", { name: "Tiếp tục xác nhận" }).click();
  await expect(button(page, "Xác nhận danh sách")).toBeDisabled();
  await page.goto("/reminders/new");
  await expect(page.getByText("Chưa có thuốc đã xác nhận")).toBeVisible();
  expect(await call(page, "GET", "/api/v1/reminders/entries")).toEqual([]);
});

// UC-03 Check Medication Safety
test("a severe interaction is shown first, with both medicines", { tag: ["@UC-03", "@F-03.0", "@real-api"] }, async ({ browser }) => {
  const page = await check(browser, [HATACIL, DOMESIM]);
  const alert = results(page).getByRole("article").first();
  await expect(alert).toContainText("Hatacil 500");
  await expect(alert).toContainText("DOMESIM 20 mg");
  await expect(alert).toContainText("Nghiêm trọng");
});

test("a pair outside the interaction data is not called safe", { tag: ["@UC-03", "@F-03.1", "@real-api"] }, async ({ browser }) => {
  const page = await check(browser, [HATACIL, PANADOL]);
  await expect(results(page).getByRole("article")).toHaveCount(0);
  await expect(page.getByRole("region", { name: "Phần chưa kiểm tra được" })).toBeVisible();
});

test("unanswered health information is named next to the result", { tag: ["@UC-03", "@F-03.2", "@real-api"] }, async ({ browser }) => {
  const page = await check(browser, [HATACIL, DOMESIM]);
  await expect(page.getByRole("region", { name: "Thông tin chưa được xét" })).toContainText("dị ứng");
});

test("one medicine has nothing to be compared with", { tag: ["@UC-03", "@F-03.0", "@real-api"] }, async ({ browser }) => {
  const page = await openIntake(browser);
  await add(page, HATACIL);
  await confirm(page);
  await button(page, "Nhận diện và đánh giá tương tác").click();
  await expect(page.getByRole("main")).toContainText("Cần ít nhất 2 thuốc");
  await expect(page.getByRole("main")).toContainText("Chưa kiểm tra không có nghĩa là an toàn");
});

test("a check that fails keeps the list and can be repeated", { tag: ["@UC-03", "@F-03.4", "@real-api"] }, async ({ browser }) => {
  const page = await openIntake(browser);
  await add(page, HATACIL);
  await add(page, DOMESIM);
  await confirm(page);
  await expect(button(page, "Nhận diện và đánh giá tương tác")).toBeEnabled();
  await page.context().setOffline(true);
  await button(page, "Nhận diện và đánh giá tương tác").click();
  await expect(page.getByRole("alert")).toBeVisible();
  await expect(results(page)).toHaveCount(0);
  await expect(page.getByRole("main")).toContainText("Hatacil 500");
  await page.context().setOffline(false);
  await button(page, "Nhận diện và đánh giá tương tác").click();
  await expect(results(page).getByRole("article").first()).toContainText("Nghiêm trọng");
});

test("a prescription that cannot be loaded is not shown as missing", { tag: ["@UC-03", "@F-03.4", "@real-api"] }, async ({ browser }) => {
  const page = await openIntake(browser);
  await add(page, HATACIL);
  await confirm(page);
  await idle(page);
  await page.getByRole("link", { name: "Xác nhận thông tin" }).first().click();
  await idle(page);
  await page.context().setOffline(true);
  await page.getByRole("link", { name: "Xem kết quả" }).first().click();
  await expect(page.getByRole("alert")).toHaveText("Không kết nối được máy chủ. Kiểm tra mạng rồi thử lại.");
  await expect(page.getByRole("main")).not.toContainText("Chưa có toa để xem");
  await page.context().setOffline(false);
  // The page may already have loaded the list again by itself.
  await button(page, "Tải lại bản đã lưu").click({ timeout: 3_000 }).catch(() => undefined);
  await expect(page.getByRole("main")).toContainText("Hatacil 500");
});

// UC-11 Ask a Medication Question. No language model runs here: these answers come from rules and the catalog.
async function ask(page: Page, question: string) {
  await page.getByLabel("Tin nhắn", { exact: true }).fill(question);
  await button(page, "Gửi tin nhắn").click();
  await idle(page);
}
async function openChat(browser: Browser) {
  const { page } = await patient(browser);
  await page.goto("/chat");
  await idle(page);
  return page;
}
test("a question about a medicine is answered from the catalog with its source", { tag: ["@UC-11", "@F-11.0", "@F-11.2", "@real-api"] }, async ({ browser }) => {
  const page = await openChat(browser);
  await ask(page, "Hatacil 500 chứa hoạt chất gì?");
  await expect(page.getByRole("main")).toContainText(/clarithromycin/i);
  await expect(page.getByRole("main")).toContainText(/Nguồn/);
});

test("the conversation is still there after reloading", { tag: ["@UC-11", "@F-11.0", "@real-api"] }, async ({ browser }) => {
  const page = await openChat(browser);
  await ask(page, "Hatacil 500 chứa hoạt chất gì?");
  await expect(page.getByRole("main")).toContainText(/clarithromycin/i);
  await page.reload();
  await idle(page);
  await expect(page.getByRole("main")).toContainText("Hatacil 500 chứa hoạt chất gì?");
  await expect(page.getByRole("main")).toContainText(/clarithromycin/i);
});

test("an unclear question is answered with a question", { tag: ["@UC-11", "@F-11.1", "@real-api"] }, async ({ browser }) => {
  const page = await openChat(browser);
  await ask(page, "thuốc này là thuốc gì?");
  await expect(page.getByRole("main")).toContainText(/tên thuốc|thuốc nào/i);
});

test("emergency signs are answered with the emergency number", { tag: ["@UC-11", "@F-11.4", "@real-api"] }, async ({ browser }) => {
  const page = await openChat(browser);
  await ask(page, "Tôi khó thở và sưng mặt sau khi uống thuốc");
  await expect(page.getByRole("main")).toContainText("115");
});

test("a medicine that is not in the catalog is reported, not guessed", { tag: ["@UC-11", "@F-11.3", "@real-api"] }, async ({ browser }) => {
  const page = await openChat(browser);
  await ask(page, "Zyxoprant 999 chứa hoạt chất gì?");
  await expect(page.getByRole("main")).toContainText(/chưa tìm thấy|không tìm thấy|chưa có/i);
});

test("a safety check is offered as its own step", { tag: ["@UC-11", "@F-11.4", "@real-api"] }, async ({ browser }) => {
  const page = await openChat(browser);
  await confirmedMedicines(page, [HATACIL, DOMESIM]);
  await ask(page, "Tôi có nên ngừng Hatacil 500 không?");
  await expect(page.getByRole("main")).toContainText(/bác sĩ|dược sĩ/);
});
