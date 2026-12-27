import type { Browser, Page } from "@playwright/test";
import { test, expect, call, confirmedMedicines, DOMESIM, HATACIL, patient, providerId, staff } from "./helpers";

const open = async (browser: Browser, path: string) => {
  const result = await patient(browser);
  await result.page.goto(path);
  return result;
};

// UC-18 Manage Patient Health Profile
const section = (page: Page, name: string) => page.getByRole("region", { name, exact: true });
const edit = (page: Page, name: string) => page.getByRole("button", { name: new RegExp(`^(Khai báo|Sửa) ${name}$`) }).click();
const save = (page: Page) => page.getByRole("button", { name: "Xác nhận và lưu" }).click();
const answer = (page: Page) => page.getByRole("combobox", { name: "Tình trạng", exact: true });
/** Answer one category of the health profile through the API. */
async function declare(page: Page, category: string, text: string) {
  const current = (await call(page, "GET", "/api/v1/profile"))[category];
  await call(page, "PUT", `/api/v1/profile/${category}`, { state: "KNOWN", items: [{ text, source: "SELF", uncertain: false }], version: current.version, confirm: true });
}

test("an allergy with its source and uncertainty is kept", { tag: ["@UC-18", "@F-18.0", "@F-18.1", "@F-18.3", "@real-api"] }, async ({ browser }) => {
  const { page } = await open(browser, "/profile");
  await edit(page, "Dị ứng");
  await page.getByLabel("Nội dung").fill("Penicillin");
  await page.getByLabel("Nguồn").selectOption("CLINICIAN");
  await page.getByLabel("Tôi chưa chắc chắn").check();
  await save(page);
  await expect(page.getByRole("status").filter({ hasText: "Đã lưu dị ứng." })).toBeVisible();
  await page.reload();
  await expect(section(page, "Dị ứng")).toContainText("Penicillin");
  await expect(section(page, "Dị ứng")).toContainText(/chưa chắc/i);
});

test("none and unknown stay different answers", { tag: ["@UC-18", "@F-18.0", "@real-api"] }, async ({ browser }) => {
  const { page } = await open(browser, "/profile");
  const seen: string[] = [];
  for (const state of ["NONE_REPORTED", "UNKNOWN"]) {
    await edit(page, "Bệnh nền");
    await answer(page).selectOption(state);
    await save(page);
    await expect(page.getByRole("dialog")).toHaveCount(0);
    await page.reload();
    await expect(section(page, "Bệnh nền")).not.toContainText("Chưa khai báo");
    seen.push(await section(page, "Bệnh nền").innerText());
  }
  expect(seen[0]).not.toBe(seen[1]);
});

test("dates in the wrong order are refused", { tag: ["@UC-18", "@F-18.2", "@real-api"] }, async ({ browser }) => {
  const { page } = await open(browser, "/profile");
  await edit(page, "Thuốc đã và đang dùng");
  await page.getByLabel("Nội dung").fill("Aspirin 81 mg");
  await page.getByLabel("Tình trạng dùng").selectOption("DISCONTINUED");
  await page.getByLabel("Bắt đầu").fill("2026-05-02");
  await page.getByLabel("Ngừng", { exact: true }).fill("2026-05-01");
  await save(page);
  await expect(page.getByRole("alert")).toContainText("Ngày ngừng phải sau ngày bắt đầu");
  await page.getByLabel("Ngừng", { exact: true }).fill("2026-06-01");
  await save(page);
  await expect(section(page, "Thuốc đã và đang dùng")).toContainText("Aspirin 81 mg");
});

test("cancelling an edit saves nothing", { tag: ["@UC-18", "@F-18.4", "@real-api"] }, async ({ browser }) => {
  const { page } = await open(browser, "/profile");
  await edit(page, "Bệnh nền");
  await answer(page).selectOption("NONE_REPORTED");
  await page.getByRole("button", { name: "Hủy", exact: true }).click();
  await page.reload();
  await expect(section(page, "Bệnh nền")).toContainText("Chưa khai báo");
});

test("a change made in another tab is not overwritten", { tag: ["@UC-18", "@F-18.5", "@real-api"] }, async ({ browser }) => {
  const { page } = await open(browser, "/profile");
  const other = await page.context().newPage();
  await other.goto("/profile");
  for (const [tab, text] of [[page, "Hen suyễn"], [other, "Đái tháo đường"]] as const) {
    await edit(tab, "Bệnh nền");
    await answer(tab).selectOption("KNOWN");
    await tab.getByLabel("Nội dung").fill(text);
  }
  await save(other);
  await expect(other.getByRole("dialog")).toHaveCount(0);
  await save(page);
  await expect(page.getByRole("alert")).toContainText("vừa được sửa ở nơi khác");
  await page.reload();
  await expect(section(page, "Bệnh nền")).toContainText("Đái tháo đường");
});

// UC-19 Manage Personal Medication Cabinet
async function store(page: Page, name: string, expiry = "") {
  await page.getByRole("button", { name: "Thêm thuốc" }).click();
  await page.getByLabel("Tên thuốc").fill(name);
  if (expiry) await page.getByLabel("Hạn dùng", { exact: true }).fill(expiry);
  await page.getByRole("button", { name: "Lưu", exact: true }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
}
const medicine = (page: Page, name: string) => page.locator(".cabinet-list li").filter({ hasText: name });

test("a medicine is added with its expiry date", { tag: ["@UC-19", "@F-19.0", "@real-api"] }, async ({ browser }) => {
  const { page } = await open(browser, "/cabinet");
  await expect(page.getByRole("heading", { name: "Tủ thuốc đang trống" })).toBeVisible();
  await store(page, "Paracetamol 500 mg", "2030-06-30");
  await page.reload();
  await expect(medicine(page, "Paracetamol")).toContainText("Còn hạn");
  await expect(medicine(page, "Paracetamol")).toContainText("30/06/2030");
});

test("the usage status and expiry date are changed", { tag: ["@UC-19", "@F-19.0", "@real-api"] }, async ({ browser }) => {
  const { page } = await open(browser, "/cabinet");
  await store(page, "Paracetamol 500 mg", "2030-06-30");
  await page.getByRole("button", { name: "Sửa Paracetamol 500 mg" }).click();
  await page.getByLabel("Hạn dùng", { exact: true }).fill("");
  await page.getByLabel("Tình trạng dùng").selectOption("DISCONTINUED");
  await page.getByRole("button", { name: "Lưu", exact: true }).click();
  await expect(medicine(page, "Paracetamol")).toContainText("Không dùng nữa");
  await expect(medicine(page, "Paracetamol")).toContainText("Chưa có hạn dùng");
});

test("expired medicines are listed on their own", { tag: ["@UC-19", "@F-19.0", "@real-api"] }, async ({ browser }) => {
  const { page } = await open(browser, "/cabinet");
  await store(page, "Amoxicillin 500 mg", "2026-01-31");
  await store(page, "Paracetamol 500 mg", "2030-06-30");
  await page.getByRole("button", { name: "Hết hạn hoặc sắp hết hạn (1)" }).click();
  await expect(page.locator(".cabinet-list li")).toHaveCount(1);
  await expect(medicine(page, "Amoxicillin")).toBeVisible();
});

test("a medicine is removed only after confirming", { tag: ["@UC-19", "@F-19.0", "@real-api"] }, async ({ browser }) => {
  const { page } = await open(browser, "/cabinet");
  await store(page, "Vitamin C");
  await page.getByRole("button", { name: "Gỡ Vitamin C" }).click();
  await page.getByRole("button", { name: "Giữ lại" }).click();
  await expect(medicine(page, "Vitamin C")).toBeVisible();
  await page.getByRole("button", { name: "Gỡ Vitamin C" }).click();
  await page.getByRole("button", { name: "Gỡ thuốc" }).click();
  await page.reload();
  await expect(page.getByRole("heading", { name: "Tủ thuốc đang trống" })).toBeVisible();
});

test("a medicine without a name is not saved", { tag: ["@UC-19", "@F-19.1", "@real-api"] }, async ({ browser }) => {
  const { page } = await open(browser, "/cabinet");
  await page.getByRole("button", { name: "Thêm thuốc" }).click();
  await page.getByLabel("Hạn dùng", { exact: true }).fill("2030-06-30");
  await page.getByRole("button", { name: "Lưu", exact: true }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  expect((await page.request.post("/api/v1/cabinet", { data: { name: "  ", expires_on: null, use_status: "CURRENT", product_id: null } })).status()).toBe(422);
  expect((await call(page, "GET", "/api/v1/cabinet")).items).toEqual([]);
});

// UC-10 View Medication and Safety History
const rows = (page: Page) => page.locator(".history-list li");

test("confirmed medicines and their check appear in the history", { tag: ["@UC-10", "@F-10.0", "@real-api"] }, async ({ browser }) => {
  const { page } = await patient(browser);
  await confirmedMedicines(page, [HATACIL, DOMESIM]);
  await page.goto("/medication-history");
  await expect(rows(page)).toHaveCount(3);
  await expect(rows(page).filter({ hasText: "1 cảnh báo, nghiêm trọng" })).toHaveCount(1);
});

test("a saved result shows its finding and its limits", { tag: ["@UC-10", "@F-10.0", "@real-api"] }, async ({ browser }) => {
  const { page } = await patient(browser);
  await confirmedMedicines(page, [HATACIL, DOMESIM]);
  await page.goto("/medication-history");
  await page.getByRole("button", { name: /^Xem kiểm tra an toàn/ }).click();
  const dialog = page.getByRole("dialog", { name: "Kết quả kiểm tra" });
  await expect(dialog).toContainText("Nghiêm trọng");
  await expect(dialog).toContainText("Mới kiểm tra được một phần");
});

test("a new allergy marks the earlier check in the history", { tag: ["@UC-18", "@F-18.0", "@UC-10", "@F-10.0", "@real-api"] }, async ({ browser }) => {
  const { page } = await patient(browser);
  await confirmedMedicines(page, [HATACIL, DOMESIM]);
  await page.goto("/medication-history");
  await expect(rows(page)).toHaveCount(3);
  await expect(page.locator("main")).not.toContainText("Hồ sơ sức khỏe đã thay đổi");
  await call(page, "PUT", "/api/v1/profile/allergies", { state: "KNOWN", items: [{ text: "Penicillin", source: "SELF", uncertain: false }], version: null, confirm: true });
  await page.reload();
  await expect(rows(page).filter({ hasText: "Hồ sơ sức khỏe đã thay đổi sau lần kiểm tra này" })).toHaveCount(1);
  await page.getByRole("button", { name: /^Xem kiểm tra an toàn/ }).click();
  await expect(page.getByRole("dialog", { name: "Kết quả kiểm tra" })).toContainText("Kiểm tra tự động chưa xét hồ sơ này");
});

test("the history is narrowed by kind and name", { tag: ["@UC-10", "@F-10.0", "@real-api"] }, async ({ browser }) => {
  const { page } = await patient(browser);
  await confirmedMedicines(page, [HATACIL, DOMESIM]);
  await page.goto("/medication-history");
  await page.getByRole("button", { name: "Kết quả kiểm tra", exact: true }).click();
  await expect(rows(page)).toHaveCount(1);
  await page.getByLabel("Tên thuốc").fill("không có");
  await page.getByRole("button", { name: "Lọc", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Không có mục phù hợp" })).toBeVisible();
  await page.getByRole("button", { name: "Bỏ lọc" }).click();
  await expect(rows(page)).toHaveCount(3);
});

test("a new patient has no history", { tag: ["@UC-10", "@F-10.1", "@real-api"] }, async ({ browser }) => {
  const { page } = await open(browser, "/medication-history");
  await expect(page.getByRole("heading", { name: "Chưa có lịch sử" })).toBeVisible();
});

test("the result of another patient stays closed", { tag: ["@UC-10", "@F-10.2", "@real-api"] }, async ({ browser }) => {
  const [owner, other] = [await patient(browser), await patient(browser)];
  await confirmedMedicines(owner.page, [HATACIL, DOMESIM]);
  const { items } = await call(owner.page, "GET", "/api/v1/history?kind=ASSESSMENT");
  await call(owner.page, "GET", `/api/v1/history/assessments/${items[0].id}`);
  expect([403, 404]).toContain((await other.page.request.get(`/api/v1/history/assessments/${items[0].id}`)).status());
});

// UC-12 Generate Patient Health Summary
const draft = (page: Page) => page.getByRole("button", { name: "Tạo bản tóm tắt" }).click();
async function summarised(browser: Browser) {
  const result = await patient(browser);
  await declare(result.page, "allergies", "Penicillin");
  await confirmedMedicines(result.page, [HATACIL]);
  await result.page.goto("/health-summary");
  await draft(result.page);
  await expect(result.page.getByRole("heading", { name: "Kiểm tra bản nháp" })).toBeVisible();
  return result;
}
async function confirmSummary(page: Page) {
  await page.getByRole("button", { name: "Xác nhận và lưu" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Đã lưu bản tóm tắt." })).toBeVisible();
}

test("a summary is built from the saved records and confirmed", { tag: ["@UC-12", "@F-12.0", "@real-api"] }, async ({ browser }) => {
  const { page } = await summarised(browser);
  await expect(page.getByRole("main")).toContainText("Penicillin");
  await expect(page.getByRole("main")).toContainText("Hatacil 500");
  await confirmSummary(page);
  await page.reload();
  await expect(page.getByRole("region", { name: "Thông tin sức khỏe" })).toContainText("Penicillin");
});

test("a patient without records is sent to the profile", { tag: ["@UC-12", "@F-12.1", "@real-api"] }, async ({ browser }) => {
  const { page } = await open(browser, "/health-summary");
  await draft(page);
  await expect(page.getByRole("heading", { name: "Chưa có dữ liệu để tóm tắt" })).toBeVisible();
  await page.getByRole("link", { name: "Mở hồ sơ" }).click();
  await expect(page).toHaveURL("/profile");
});

test("missing answers are named in the draft", { tag: ["@UC-12", "@F-12.1", "@real-api"] }, async ({ browser }) => {
  const { page } = await summarised(browser);
  await expect(page.locator(".notice--warning")).toContainText("Bệnh nền: chưa khai báo");
});

test("records changed after the draft need a new draft", { tag: ["@UC-12", "@F-12.2", "@real-api"] }, async ({ browser }) => {
  const { page } = await summarised(browser);
  await declare(page, "conditions", "Hen suyễn");
  await page.getByRole("button", { name: "Xác nhận và lưu" }).click();
  await expect(page.getByRole("alert")).toContainText("Hãy tạo lại bản nháp");
  await page.getByRole("button", { name: "Tạo lại bản nháp" }).click();
  await expect(page.getByRole("main")).toContainText("Hen suyễn");
  await confirmSummary(page);
});

test("a cancelled draft is not saved", { tag: ["@UC-12", "@F-12.3", "@real-api"] }, async ({ browser }) => {
  const { page } = await summarised(browser);
  await page.getByRole("button", { name: "Hủy", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Chưa có bản tóm tắt" })).toBeVisible();
  expect((await call(page, "GET", "/api/v1/summaries")).latest).toBeNull();
});

// UC-13 Share Patient Health Summary with HCP
async function shareable(browser: Browser) {
  const result = await summarised(browser);
  await confirmSummary(result.page);
  await result.page.goto("/share-summary");
  await result.page.getByLabel("Người nhận").selectOption({ label: "Lê Minh An" });
  await result.page.getByLabel("Thuốc đã xác nhận").check();
  await result.page.getByRole("button", { name: "Xem lại và chia sẻ" }).click();
  await expect(result.page.getByRole("dialog")).toContainText("Lê Minh An");
  return result;
}
async function agree(page: Page) {
  await page.getByRole("button", { name: "Đồng ý chia sẻ" }).click();
  await expect(page.getByRole("status")).toContainText("Đã chia sẻ");
}

test("the clinician reads only the shared sections", { tag: ["@UC-13", "@F-13.0", "@real-api"] }, async ({ browser }) => {
  const { account, page } = await shareable(browser);
  await agree(page);
  const clinician = await staff(browser, "hcp");
  await clinician.goto("/hcp/patients");
  await clinician.getByLabel("Tìm bệnh nhân").fill(account.name);
  await clinician.getByRole("link", { name: new RegExp(account.name) }).click();
  const record = clinician.getByRole("region", { name: "Chi tiết hồ sơ" });
  await expect(record).toContainText("Hatacil 500");
  await expect(record).not.toContainText("Penicillin");
});

test("revoking closes the summary for the clinician", { tag: ["@UC-13", "@F-13.0", "@real-api"] }, async ({ browser }) => {
  const { account, page } = await shareable(browser);
  await agree(page);
  const clinician = await staff(browser, "hcp");
  await call(clinician, "GET", `/api/v1/hcp/patients/${account.id}/summary`);
  await page.getByRole("button", { name: "Thu hồi quyền xem của Lê Minh An" }).click();
  await expect(page.getByText("Không có ai đang xem được")).toBeVisible();
  await clinician.goto(`/hcp/patients/${account.id}/summary`);
  await expect(clinician.getByRole("heading", { name: "Không xem được hồ sơ này" })).toBeVisible();
});

test("declining the consent shares nothing", { tag: ["@UC-13", "@F-13.1", "@real-api"] }, async ({ browser }) => {
  const { page } = await shareable(browser);
  await page.getByRole("dialog").getByRole("button", { name: "Hủy", exact: true }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  expect(await call(page, "GET", "/api/v1/summary-shares")).toEqual([]);
});

test("only the chosen clinician has access, and only clinicians can be chosen", { tag: ["@UC-13", "@F-13.2", "@real-api"] }, async ({ browser }) => {
  const { account, page } = await shareable(browser);
  await agree(page);
  const other = await staff(browser, "multi");
  await call(other, "POST", "/api/auth/switch-context", { context: "hcp" });
  expect([403, 404]).toContain((await other.request.get(`/api/v1/hcp/patients/${account.id}/summary`)).status());
  const [{ summary_id }] = await call(page, "GET", "/api/v1/summary-shares");
  const refused = await page.request.post("/api/v1/summary-shares", { data: { summary_id, hcp_id: account.id, sections: ["medications"], expires_in_days: 30, consent: true } });
  expect([403, 404, 409, 422]).toContain(refused.status());
  expect(await call(page, "GET", "/api/v1/summary-shares")).toHaveLength(1);
});

test("without a confirmed summary there is nothing to share", { tag: ["@UC-13", "@F-13.3", "@real-api"] }, async ({ browser }) => {
  const { page } = await open(browser, "/share-summary");
  await page.getByRole("link", { name: "Mở tóm tắt sức khỏe" }).click();
  await expect(page).toHaveURL("/health-summary");
  const body = { summary_id: crypto.randomUUID(), hcp_id: await providerId(page), sections: ["medications"], expires_in_days: 30, consent: true };
  expect((await page.request.post("/api/v1/summary-shares", { data: body })).ok()).toBe(false);
});
