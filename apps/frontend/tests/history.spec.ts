import { test, expect } from "./coverage";
import type { Page } from "@playwright/test";
import type { HistoryItem } from "../src/api";
import { login } from "./intake-fixture";
import { profileFixture } from "./profile-fixture";

const base = { status: "CONFIRMED", outdated: false, finding_count: null, severity: null, notes: null, case_type: null,
  assessment_id: null, coverage: null, profile_changed: false };
const medication: HistoryItem = { ...base, kind: "MEDICATION", id: "m1", at: "2026-12-18T03:00:00Z", names: ["Clopidogrel"] };
const assessment: HistoryItem = { ...base, kind: "ASSESSMENT", id: "a1", at: "2026-12-19T03:00:00Z", names: ["Clopidogrel", "Omeprazole"],
  status: "COMPLETED", outdated: true, finding_count: 1, severity: "MAJOR", assessment_id: "a1", coverage: "ASSESSED", profile_changed: true };
const review: HistoryItem = { ...base, kind: "REVIEW", id: "r1", at: "2026-12-20T03:00:00Z", names: ["Clopidogrel", "Omeprazole"],
  status: "CHANGES_REQUESTED", notes: "Hỏi lại bác sĩ kê toa.", case_type: "SAFETY", assessment_id: "a1" };
const detail = { id: "a1", at: assessment.at, status: "COMPLETED", names: assessment.names, outdated: true, profile_changed: true,
  checks: { ddi: { execution: "COMPLETED", coverage: "PARTIAL", limitations: ["Reference data is incomplete"] },
    duplicate_ingredient: { execution: "COMPLETED", coverage: "ASSESSED", limitations: [] } },
  findings: [{ id: "f1", finding_type: "DDI", severity: "MAJOR", source_severity: "Major", explanation: "Source text", names: assessment.names }],
  reviews: [{ id: "c1", case_type: "SAFETY", status: "OPEN", created_at: review.at, decision: "CHANGES_REQUESTED", notes: review.notes, reviewed_at: review.at }] };

/** History API backed by a list; filters like the server so the page can be used normally. */
async function open(page: Page, items: HistoryItem[]) {
  const queries: string[] = [];
  const server = { failing: false, queries };
  await profileFixture(page);
  await page.route(/\/api\/v1\/history(\/|\?|$)/, (route) => {
    const url = new URL(route.request().url());
    const [, , , , part, id] = url.pathname.split("/");
    if (server.failing) return route.fulfill({ status: 503, json: { error: { code: "UNAVAILABLE", message: "Core database is unavailable" } } });
    if (part === "assessments") return id === "a1" ? route.fulfill({ json: detail })
      : route.fulfill({ status: 403, json: { error: { code: "FORBIDDEN", message: "Resource access denied" } } });
    if (part === "medications") return route.fulfill({ json: { versions: [
      { id: "m2", confirmed_at: "2026-12-20T03:00:00Z", outdated: false, name: "Clopidogrel", strength: "75 mg", dose: "1 viên", instructions: "Uống sau ăn" },
      { id: "m1", confirmed_at: medication.at, outdated: true, name: "Clopidogrel", strength: null, dose: null, instructions: null }] } });
    queries.push(url.search);
    const q = url.searchParams, size = 20, at = Number(q.get("page")) || 1;
    const found = items.filter((item) => (!q.get("kind") || item.kind === q.get("kind")) &&
      (!q.get("q") || item.names.some((name) => name.toLowerCase().includes(q.get("q")!.toLowerCase()))));
    return route.fulfill({ json: { items: found.slice((at - 1) * size, at * size), total: found.length, page: at, page_size: size } });
  });
  await login(page);
  await page.goto("/medication-history");
  return server;
}
const rows = (page: Page) => page.locator(".history-list li");

test("history shows medicines, results and reviews with plain labels", { tag: ["@UC-10", "@F-10.0"] }, async ({ page }) => {
  await open(page, [review, assessment, medication,
    { ...assessment, id: "a2", outdated: false, profile_changed: false, finding_count: 0, severity: null, coverage: "PARTIAL" },
    { ...assessment, id: "a3", outdated: false, finding_count: 0, severity: null },
    { ...assessment, id: "a4", finding_count: 14 }]);
  await expect(rows(page)).toHaveCount(6);
  await expect(rows(page).nth(5)).toContainText("14 cảnh báo, cao nhất: nghiêm trọng");
  await expect(rows(page).nth(0)).toContainText("Cần chỉnh sửa");
  await expect(rows(page).nth(1)).toContainText("1 cảnh báo, nghiêm trọng");
  await expect(rows(page).nth(1)).toContainText("Không còn khớp danh sách thuốc hiện tại");
  await expect(rows(page).nth(1)).toContainText("Hồ sơ sức khỏe đã thay đổi");
  await expect(rows(page).nth(3)).not.toContainText("Hồ sơ sức khỏe");
  await expect(rows(page).nth(3)).toContainText("Chưa kiểm tra đủ");
  await expect(rows(page).nth(4)).toContainText("Chưa thấy cảnh báo");
  await expect(page.locator("main")).not.toContainText(/[A-Z]{4,}_[A-Z]+|COMPLETED|MAJOR/);
});

test("result detail shows findings, limits, review and that it is outdated", { tag: ["@UC-10", "@F-10.0"] }, async ({ page }) => {
  await open(page, [assessment]);
  await page.getByRole("button", { name: /^Xem kiểm tra an toàn/ }).click();
  const dialog = page.getByRole("dialog", { name: "Kết quả kiểm tra" });
  await expect(dialog).toContainText("không còn khớp với danh sách thuốc hiện tại");
  await expect(dialog).toContainText("Hồ sơ sức khỏe đã thay đổi sau lần kiểm tra này");
  await expect(dialog).toContainText("Nghiêm trọng");
  await expect(dialog).toContainText("Mới kiểm tra được một phần");
  await expect(dialog).toContainText("Hỏi lại bác sĩ kê toa.");
  await expect(dialog.getByText("Reference data is incomplete")).toBeHidden();
  await dialog.getByText("Ghi chú gốc từ nguồn dữ liệu").click();
  await expect(dialog.getByText("Reference data is incomplete")).toBeVisible();
});

test("medicine detail separates the current version from older ones", { tag: ["@UC-10", "@F-10.0"] }, async ({ page }) => {
  await open(page, [{ ...medication, outdated: true }]);
  await page.getByRole("button", { name: /^Xem xác nhận thuốc/ }).click();
  const versions = page.getByRole("dialog").getByRole("listitem");
  await expect(versions.nth(0)).toContainText("Clopidogrel 75 mg");
  await expect(versions.nth(0)).toContainText("Bản hiện tại");
  await expect(versions.nth(1)).toContainText("Bản cũ");
});

test("filters narrow the list and an empty result can be cleared", { tag: ["@UC-10", "@F-10.0"] }, async ({ page }) => {
  const { queries } = await open(page, [review, assessment, medication]);
  await page.getByRole("button", { name: "Kết quả kiểm tra", exact: true }).click();
  await expect(rows(page)).toHaveCount(1);
  await page.getByLabel("Tên thuốc").fill("không có");
  await page.getByLabel("Từ ngày").fill("2026-12-01");
  await page.getByLabel("Đến ngày").fill("2026-12-20");
  await page.getByRole("button", { name: "Lọc", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Không có mục phù hợp" })).toBeVisible();
  expect(Object.fromEntries(new URLSearchParams(queries.at(-1)))).toEqual(
    { kind: "ASSESSMENT", q: "không có", start: "2026-12-01", end: "2026-12-20", page: "1" });
  await page.getByRole("button", { name: "Bỏ lọc" }).click();
  await expect(rows(page)).toHaveCount(3);
});

test("long history is split into pages", { tag: ["@UC-10", "@F-10.0"] }, async ({ page }) => {
  await open(page, Array.from({ length: 21 }, (_, i) => ({ ...medication, id: `m${i}`, names: [`Thuốc ${i + 1}`] })));
  await expect(rows(page)).toHaveCount(20);
  await expect(page.getByRole("button", { name: "Trang trước" })).toBeDisabled();
  await page.getByRole("button", { name: "Trang sau" }).click();
  await expect(rows(page)).toHaveCount(1);
  await expect(page.getByText("Trang 2/2")).toBeVisible();
  await expect(page.getByRole("button", { name: "Trang sau" })).toBeDisabled();
});

test("empty history, failed load and an unavailable record are explained", { tag: ["@UC-10", "@F-10.1", "@F-10.2"] }, async ({ page }) => {
  const items: HistoryItem[] = [];
  const server = await open(page, items);
  await expect(page.getByRole("heading", { name: "Chưa có lịch sử" })).toBeVisible();
  server.failing = true;
  await page.reload();
  await expect(page.locator(".notice--warning")).toContainText("Core database is unavailable");
  server.failing = false;
  items.push({ ...assessment, id: "gone", assessment_id: "gone" });
  await page.getByRole("button", { name: "Thử lại" }).click();
  await page.getByRole("button", { name: /^Xem kiểm tra an toàn/ }).click();
  await expect(page.getByRole("alert")).toContainText("Không mở được mục này");
});

for (const width of [375, 1440])
  test(`history and result detail fit a ${width}px screen`, { tag: ["@UC-10"] }, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await open(page, [review, assessment, { ...medication, names: ["Thuốctênrấtdài".repeat(8)] }]);
    await expect(rows(page)).toHaveCount(3);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/history-${width}.png`, fullPage: true });
    await page.getByRole("button", { name: /^Xem kiểm tra an toàn/ }).click();
    const dialog = page.getByRole("dialog");
    await expect(dialog).toContainText("Phạm vi kiểm tra");
    expect(await dialog.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(true);
    if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/history-detail-${width}.png` });
  });
