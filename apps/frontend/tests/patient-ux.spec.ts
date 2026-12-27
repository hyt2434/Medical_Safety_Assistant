import { test, expect } from "./coverage";
import type { Page } from "@playwright/test";
import type { DoseOccurrence, HistoryItem, MedicationFields, MedicationSchedule } from "../src/api";
import { fixture } from "./intake-fixture";
import { profileFixture } from "./profile-fixture";

// G9.2: the patient's own pages show the patient's own data, or say why they cannot. Nothing is ever filled in.
const SAMPLE = /Clopidogrel|Getzome|Omeprazole|Metformin|Amlodipine|minh họa|mẫu|mô phỏng|Prototype/i;
const INTERNAL = /bản mẫu|Tài khoản mẫu|bản demo|PENDING|ASSESS\b|workflow|undefined|null/;

type Entry = { id: string; item_id: string; name: string; medication_fields: MedicationFields };
type Data = { entries: Entry[]; today: DoseOccurrence[]; checks: HistoryItem[]; schedules?: MedicationSchedule[] };
const medicine = (id: string, name: string, more: Partial<MedicationFields> = {}): Entry =>
  ({ id, item_id: `item-${id}`, name, medication_fields: { name_raw: name, strength_raw: "500mg", dosage_form_raw: "viên nén", dose_raw: "1 viên",
    administrations: [{ timing_raw: "sau ăn sáng", dose_raw: null, timing_slots_raw: [] }], ...more } });
const dose = (name: string, time: string, status: DoseOccurrence["status"], due = false): DoseOccurrence =>
  ({ schedule_id: name, name, time, scheduled_for: `${status === "PENDING" ? 2099 : 2026}-12-27T${time}:00+07:00`, status, record_id: null, due, reminder_enabled: true });
const schedule = (item: string, name: string, times: string[]): MedicationSchedule =>
  ({ id: name, entry_version_id: item, item_id: `item-${item}`, name, timezone: "Asia/Ho_Chi_Minh", schedule_details: { times, dose_raw: "1 viên" },
    verification_status: "SELF_CONFIRMED", reminder_enabled: true });
const check = (more: Partial<HistoryItem> = {}): HistoryItem =>
  ({ kind: "ASSESSMENT", id: "check-1", assessment_id: "check-1", at: "2026-12-26T03:00:00Z", names: ["Klar 500", "Stavid"], status: "COMPLETED",
    outdated: false, profile_changed: false, finding_count: 1, severity: "MAJOR", notes: null, case_type: null, coverage: "ASSESSED", ...more });

async function records(page: Page, data: Data) {
  const state = { data, failing: false, calls: [] as string[] };
  await page.route(/\/api\/v1\/(reminders|history)(\/|\?)/, (route) => {
    const path = new URL(route.request().url()).pathname;
    state.calls.push(path);
    if (state.failing) return route.fulfill({ status: 503, json: { error: { code: "UNAVAILABLE", message: "Core database is unavailable" } } });
    if (path.endsWith("/reminders/entries")) return route.fulfill({ json: state.data.entries });
    if (path.endsWith("/reminders/today")) return route.fulfill({ json: state.data.today });
    if (path.endsWith("/reminders/schedules")) return route.fulfill({ json: state.data.schedules ?? [] });
    if (path.endsWith("/history")) return route.fulfill({ json: { items: state.data.checks, total: state.data.checks.length, page: 1, page_size: 1 } });
    if (path.includes("/history/assessments/")) return route.fulfill({ json: { id: "check-1", at: "2026-12-26T03:00:00Z", status: "COMPLETED",
      names: ["Klar 500", "Stavid"], outdated: false, profile_changed: false, checks: {}, findings: [], reviews: [] } });
    return route.fulfill({ status: 404, json: {} });
  });
  return state;
}
async function login(page: Page, email = "mai", password = "Mai-patient-2026") {
  const response = await page.request.post("/api/auth/login", { data: { email: `${email}.demo@example.com`, password } });
  expect(response.status()).toBe(200);
}
const main = (page: Page) => page.getByRole("main");
const fits = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth);
const own: Data = {
  entries: [medicine("3", "Klar 500"), medicine("2", "Stavid", { strength_raw: "20mg" }), medicine("1", "Panadol Extra"), medicine("0", "Loral", { negation_raw: "đã ngừng" })],
  today: [dose("Klar 500", "08:00", "TAKEN", true), dose("Stavid", "20:00", "PENDING")],
  checks: [check()],
};
const nothing: Data = { entries: [], today: [], checks: [] };

for (const [name, viewport] of [["phone", { width: 390, height: 844 }], ["desktop", { width: 1366, height: 900 }]] as const)
  test(`dashboard shows only this account's records (${name})`, { tag: ["@UC-07", "@UC-10"] }, async ({ page }) => {
    await page.setViewportSize(viewport);
    await profileFixture(page);
    await records(page, own);
    await login(page);
    await page.goto("/dashboard");
    const checks = page.getByRole("region", { name: "Lần kiểm tra gần nhất" });
    await expect(checks).toContainText("nghiêm trọng");
    await expect(checks).toContainText("Klar 500, Stavid");
    const doses = page.getByRole("region", { name: "Lịch uống hôm nay" });
    await expect(doses).toContainText("20:00");
    await expect(doses).toContainText("1/2");
    const medicines = page.getByRole("region", { name: "Thuốc đang dùng" });
    await expect(medicines).toContainText("Klar 500");
    await expect(medicines).toContainText("3 thuốc");
    await expect(medicines).not.toContainText("Loral");
    expect(await main(page).innerText()).not.toMatch(SAMPLE);
    expect(await page.locator("body").innerText()).not.toMatch(INTERNAL);
    expect(await fits(page)).toBe(true);
    if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/dashboard-${name}.png`, fullPage: true });
    await checks.getByRole("link", { name: "Xem kết quả" }).click();
    await expect(page.getByRole("dialog", { name: "Kết quả kiểm tra" })).toContainText("Klar 500, Stavid");
  });

test("a dose answered in the alert is updated on the dashboard", { tag: ["@UC-07"] }, async ({ page }) => {
  const now = new Date(), time = now.toTimeString().slice(0, 5);
  const due = { ...dose("Stavid", time, "PENDING", true), scheduled_for: now.toISOString() };
  const state = await records(page, { ...own, today: [due] });
  await page.route("**/api/v1/reminders/doses", (route) => {
    state.data = { ...own, today: [{ ...due, status: "TAKEN" }] };
    return route.fulfill({ json: state.data.today[0] });
  });
  await login(page);
  await page.goto("/dashboard");
  const doses = page.getByRole("region", { name: "Lịch uống hôm nay" });
  await expect(doses).toContainText("0/1");
  await page.getByRole("button", { name: /^Đã uống Stavid/ }).click();
  await expect(doses).toContainText("1/1");
});

test("a new account sees what to do first, not sample medicines", { tag: ["@UC-07", "@UC-10"] }, async ({ page }) => {
  await records(page, nothing);
  await login(page);
  await page.goto("/dashboard");
  await expect(main(page)).toContainText("Bạn chưa kiểm tra tương tác thuốc");
  await expect(main(page)).toContainText("Hôm nay chưa có lịch dùng thuốc");
  await expect(main(page)).toContainText("Chưa có thuốc nào được xác nhận");
  expect(await main(page).innerText()).not.toMatch(SAMPLE);
  await page.goto("/medications");
  await expect(page.getByRole("heading", { name: "Chưa có thuốc", exact: true })).toBeVisible();
  await expect(main(page).getByRole("link", { name: "Nhập toa thuốc" }).last()).toHaveAttribute("href", "/intake");
  expect(await main(page).innerText()).not.toMatch(SAMPLE);
});

test("a failed load is reported and retried, never replaced by sample data", { tag: ["@UC-07", "@UC-10"] }, async ({ page }) => {
  const state = await records(page, own);
  state.failing = true;
  await login(page);
  for (const path of ["/dashboard", "/medications"]) {
    state.failing = true;
    await page.goto(path);
    await expect(main(page).getByRole("alert").first()).toContainText("Chưa tải được");
    expect(await main(page).innerText()).not.toMatch(SAMPLE);
    // An error is not an empty list.
    await expect(main(page)).not.toContainText("Chưa có thuốc");
    state.failing = false;
    for (const again of (await main(page).getByRole("button", { name: "Thử lại" }).all()).reverse()) await again.click();
    await expect(main(page)).toContainText("Klar 500");
    await expect(main(page).getByRole("alert")).toHaveCount(0);
  }
});

test("a dashboard card that fails leaves the others usable", { tag: ["@UC-07"] }, async ({ page }) => {
  await records(page, own);
  await page.route("**/api/v1/reminders/today", (route) => route.abort());
  await login(page);
  await page.goto("/dashboard");
  await expect(page.getByRole("region", { name: "Lịch uống hôm nay" }).getByRole("alert")).toBeVisible();
  await expect(page.getByRole("region", { name: "Thuốc đang dùng" })).toContainText("Klar 500");
});

test("a check without warnings or out of date is not presented as safe", { tag: ["@UC-10"] }, async ({ page }) => {
  const state = await records(page, { ...own, checks: [check({ finding_count: 0, severity: null, outdated: true })] });
  await login(page);
  await page.goto("/dashboard");
  const checks = page.getByRole("region", { name: "Lần kiểm tra gần nhất" });
  await expect(checks).toContainText("Chưa thấy cảnh báo");
  await expect(checks).toContainText("không có nghĩa là an toàn");
  await expect(checks).toContainText("Danh sách thuốc đã thay đổi");
  await expect(checks).not.toContainText("Hồ sơ sức khỏe đã thay đổi");
  state.data = { ...own, checks: [check({ finding_count: 0, severity: null, coverage: "PARTIAL", profile_changed: true })] };
  await page.reload();
  await expect(checks).toContainText("Chưa kiểm tra đủ");
  await expect(checks).toContainText("Hồ sơ sức khỏe đã thay đổi sau lần kiểm tra này");
});

for (const [name, viewport] of [["phone", { width: 390, height: 844 }], ["desktop", { width: 1366, height: 900 }]] as const)
  test(`my medications lists current and stopped medicines (${name})`, { tag: ["@UC-10"] }, async ({ page }) => {
    await page.setViewportSize(viewport);
    // The same medicine confirmed twice is one medicine: the newest record counts.
    await records(page, { ...own, entries: [...own.entries, medicine("old", "klar 500", { dose_raw: "2 viên" })] });
    await login(page);
    await page.goto("/medications");
    const current = page.getByRole("region", { name: "Đang dùng" }), stopped = page.getByRole("region", { name: "Đã ngừng" });
    await expect(current.getByRole("listitem")).toHaveCount(3);
    await expect(current.getByRole("listitem").filter({ hasText: "Klar 500" })).toContainText("1 viên");
    await expect(current.getByRole("listitem").filter({ hasText: "Klar 500" })).toContainText("sau ăn sáng");
    await expect(stopped.getByRole("listitem")).toHaveCount(1);
    await expect(stopped).toContainText("Loral");
    expect(await main(page).innerText()).not.toMatch(SAMPLE);
    expect(await fits(page)).toBe(true);
    if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/medications-${name}.png`, fullPage: true });
    await page.getByLabel("Tìm thuốc").fill("stavid");
    await expect(current.getByRole("listitem")).toHaveCount(1);
    await page.getByLabel("Tìm thuốc").fill("zzz");
    await expect(page.getByRole("heading", { name: "Không tìm thấy thuốc" })).toBeVisible();
    await page.goto("/medications/s1"); // Old link to a sample medicine.
    await expect(page).toHaveURL("/medications");
  });

test("each medicine shows its own reminder times, and a missing schedule is only offered when that is known", { tag: ["@UC-10"] }, async ({ page }) => {
  // The reminder belongs to the older record of Klar 500; the medicine confirmed again must not look unscheduled.
  await records(page, { ...own, entries: [...own.entries, medicine("old", "klar 500")], schedules: [schedule("old", "Klar 500", ["08:00"])] });
  await login(page);
  await page.goto("/medications");
  const card = (name: string) => page.getByRole("listitem").filter({ has: page.getByRole("heading", { name: new RegExp(name) }) });
  await expect(card("Klar 500")).toContainText("Giờ dùng: 08:00");
  await expect(card("Klar 500")).toContainText("Đã uống");
  await expect(card("Klar 500")).not.toContainText("Tạo lịch nhắc");
  await expect(card("Stavid")).toContainText("Tạo lịch nhắc");
  await expect(card("Loral")).not.toContainText("Tạo lịch nhắc"); // Stopped.
  await page.route("**/api/v1/reminders/schedules", (route) => route.abort());
  await page.reload();
  await expect(page.getByRole("main").getByRole("alert")).toContainText("Chưa tải được");
  await expect(card("Stavid")).toBeVisible();
  await expect(page.getByRole("main")).not.toContainText("Tạo lịch nhắc");
});

test("another account in the same tab never sees the previous account's records", { tag: ["@UC-01", "@UC-10"] }, async ({ page }) => {
  const state = await records(page, own);
  await login(page);
  await page.goto("/medications");
  await expect(main(page)).toContainText("Klar 500");
  await page.getByRole("button", { name: "Đăng xuất", exact: true }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Đăng xuất", exact: true }).click();
  await expect(page).toHaveURL("/login");
  let release = () => {};
  const held = new Promise<void>((resolve) => { release = resolve; });
  state.data = { ...nothing, entries: [medicine("9", "Agigout 300")] };
  await page.route("**/api/v1/reminders/entries", async (route) => { await held; await route.fallback(); });
  await login(page);
  await page.goto("/medications");
  await expect(main(page).getByRole("status")).toBeVisible();
  await expect(main(page)).not.toContainText("Klar 500");
  release();
  await expect(main(page)).toContainText("Agigout 300");
  await expect(main(page)).not.toContainText("Klar 500");
  const stored = await page.evaluate(() => JSON.stringify([{ ...sessionStorage }, { ...localStorage }]));
  expect(stored).not.toContain("Agigout");
});

test("Enter sends once, Shift+Enter adds a line, and Vietnamese composition is not interrupted", { tag: ["@UC-11"] }, async ({ page }) => {
  const state = await fixture(page);
  const sent = () => state.calls.filter((call) => call.path.endsWith("/messages")).map((call) => call.body.text);
  await login(page);
  await page.goto("/chat");
  const box = page.getByLabel("Tin nhắn", { exact: true });
  await expect(box).toBeEnabled();
  await box.press("Enter"); // Nothing to send.
  await box.fill("Dòng một");
  await box.press("Shift+Enter");
  await box.pressSequentially("Dòng hai");
  await expect(box).toHaveValue("Dòng một\nDòng hai");
  // Enter that ends an IME composition (Telex, VNI) belongs to the keyboard: modern browsers set isComposing, older ones key code 229.
  for (const init of [{ isComposing: true }, { keyCode: 229 }])
    await box.evaluate((element, extra) => element.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true, ...extra })), init);
  expect(sent()).toEqual([]);
  // Holding or repeating Enter while the first request runs must not send again.
  await box.evaluate((element) => { for (const repeat of [false, true, true, false])
    element.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true, repeat })); });
  await expect(page.getByRole("log")).toContainText("Không đủ bằng chứng để trả lời");
  expect(sent()).toEqual(["Dòng một\nDòng hai"]);
  await expect(box).toHaveValue("");
  await expect(box).toBeFocused(); // Ready for the next question without a click.
});

test("the profile reminder stays on the dashboard, inline, and never enters the chat", { tag: ["@UC-18"] }, async ({ page }) => {
  await fixture(page);
  await profileFixture(page);
  await records(page, own);
  await login(page);
  await page.goto("/dashboard");
  const reminder = page.getByRole("region", { name: "Hoàn thiện hồ sơ" });
  await expect(reminder).toBeVisible();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  for (const path of ["/chat", "/intake", "/medications"]) {
    const profile = page.waitForResponse("**/api/v1/profile", { timeout: 1500 }).catch(() => null);
    await page.goto(path);
    await profile;
    await expect(page.getByRole("dialog")).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Nhắc lại sau 7 ngày" })).toHaveCount(0);
  }
  await page.goto("/dashboard");
  await reminder.getByRole("button", { name: "Nhắc lại sau 7 ngày" }).click();
  await expect(reminder).toHaveCount(0);
  await page.reload();
  await expect(page.getByRole("region", { name: "Thuốc đang dùng" })).toBeVisible();
  await expect(reminder).toHaveCount(0);
});

test("the caregiver page is hidden", { tag: ["@UI"] }, async ({ page }) => {
  await login(page);
  await page.goto("/profile");
  await expect(page.getByRole("link", { name: /Người thân/ })).toHaveCount(0);
  await page.goto("/caregivers");
  await expect(page).toHaveURL("/profile");
});

test("a long answer opens at its first line, and system actions read as words", { tag: ["@UC-11"] }, async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const state = await fixture(page);
  const answer = ["⚠️ Tương tác thuốc giữa Klar 500 và Stavid. Mức độ theo DDInter: nghiêm trọng.",
    ...Array.from({ length: 40 }, (_, n) => `Dòng giải thích ${n + 1}.`)].join("\n");
  const messages = [
    { id: "m1", role: "USER", text_content: "ASSESS", input_source: "TEXT" },
    { id: "m2", role: "ASSISTANT", text_content: "Kết quả cũ", input_source: "TEXT" }];
  await page.route("**/api/v1/intake/workflows/*/details*", (route) => route.fulfill({ json: { review: state.review,
    conversation_id: "conversation-fixture", messages, entry_sources: {}, assessment: null } }));
  await login(page);
  await page.goto("/chat");
  const box = page.getByLabel("Tin nhắn", { exact: true });
  await box.fill("kiểm tra tương tác");
  messages.push({ id: "m3", role: "USER", text_content: "kiểm tra tương tác", input_source: "TEXT" },
    { id: "m4", role: "ASSISTANT", text_content: answer, input_source: "TEXT" });
  await page.getByRole("button", { name: "Gửi tin nhắn", exact: true }).click();
  const log = page.getByRole("log"), first = page.locator("#chat-m4");
  await expect(first).toBeVisible();
  await expect.poll(async () => {
    const [view, item] = [await log.boundingBox(), await first.boundingBox()];
    return item!.y - view!.y;
  }).toBeGreaterThanOrEqual(0);
  const [view, item] = [await log.boundingBox(), await first.boundingBox()];
  expect(item!.y - view!.y).toBeLessThan(view!.height / 2);
  await expect(page.locator("body")).not.toContainText("ASSESS");
  await expect(page.locator("#chat-m1")).toContainText("Kiểm tra tương tác");
});
