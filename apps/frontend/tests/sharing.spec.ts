import { test, expect } from "./coverage";
import type { Page } from "@playwright/test";
import type { SharedPatient, Summary, SummaryShare } from "../src/api";
import { login } from "./intake-fixture";
import { profileFixture } from "./profile-fixture";

const sections = [
  { key: "profile", title: "Thông tin sức khỏe", lines: ["Dị ứng: Penicillin (tự khai)"] },
  { key: "medications", title: "Thuốc đã xác nhận", lines: ["Clopidogrel 75 mg, 1 viên (xác nhận 18/12/2026)"] },
  { key: "safety", title: "Kiểm tra an toàn thuốc", lines: ["Chưa kiểm tra an toàn thuốc"] },
  { key: "adherence", title: "Tuân thủ dùng thuốc", lines: ["30 ngày qua: đã uống 12/14 lần đến hạn"] }];
const summary = (version: number): Summary =>
  ({ id: `s${version}`, version, confirmed_at: `2026-12-${19 + version}T03:00:00Z`, as_of: "2026-12-20", gaps: [], sections });
const providers = [{ id: "h1", full_name: "BS. Nguyễn An" }, { id: "h2", full_name: "DS. Lê Bình" }];
const grant = (id: string, status: SummaryShare["status"], hcp = providers[0]): SummaryShare => ({ id, hcp_id: hcp.id, hcp_name: hcp.full_name,
  summary_id: "s1", version: 1, sections: ["Thuốc đã xác nhận"], granted_at: "2026-12-20T03:00:00Z", expires_at: "2026-12-25T03:00:00Z",
  revoked_at: status === "REVOKED" ? "2026-12-21T03:00:00Z" : null, status });

async function openPatient(page: Page, saved: Summary[] = [summary(1)], shares: SummaryShare[] = []) {
  const server = { shares, failShare: false, failing: false, sent: [] as Record<string, unknown>[] };
  await profileFixture(page);
  const fail = { status: 503, json: { error: { code: "UNAVAILABLE", message: "Core database is unavailable" } } };
  await page.route(/\/api\/v1\/summaries(\/.*)?$/, (route) => {
    const id = new URL(route.request().url()).pathname.split("/")[4];
    if (id) return route.fulfill({ json: saved.find((row) => row.id === id) });
    return route.fulfill({ json: { latest: saved[0] ?? null, outdated: false, versions: saved } });
  });
  await page.route("**/api/v1/hcp/providers", (route) => route.fulfill({ json: providers }));
  await page.route(/\/api\/v1\/summary-shares(\/.*)?$/, (route) => {
    const id = new URL(route.request().url()).pathname.split("/")[4];
    if (route.request().method() === "GET") return route.fulfill(server.failing ? fail : { json: server.shares });
    if (id) {
      server.shares = server.shares.map((row) => (row.id === id ? { ...row, status: "REVOKED", revoked_at: "2026-12-21T03:00:00Z" } : row));
      return route.fulfill({ json: { id } });
    }
    if (server.failShare) return route.fulfill(fail);
    const body = route.request().postDataJSON();
    server.sent.push(body);
    server.shares = [{ ...grant(`g${server.sent.length}`, "ACTIVE", providers.find((row) => row.id === body.hcp_id)),
      sections: sections.filter((s) => body.sections.includes(s.key)).map((s) => s.title) }, ...server.shares];
    return route.fulfill({ status: 201, json: { id: "g1" } });
  });
  await login(page);
  await page.goto("/share-summary");
  return server;
}
async function choose(page: Page) {
  await page.getByLabel("Người nhận").selectOption("h1");
  await page.getByLabel("Thuốc đã xác nhận").check();
  await page.getByRole("button", { name: "Xem lại và chia sẻ" }).click();
}

test("patient reviews the scope, shares and revokes", { tag: ["@UC-13", "@F-13.0"] }, async ({ page }) => {
  const server = await openPatient(page);
  await expect(page.getByRole("button", { name: "Xem lại và chia sẻ" })).toBeDisabled();
  await choose(page);
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText("BS. Nguyễn An");
  await expect(dialog).toContainText("Thuốc đã xác nhận");
  await expect(dialog).toContainText("30 ngày");
  await expect(dialog).not.toContainText("Tuân thủ");
  await dialog.getByRole("button", { name: "Đồng ý chia sẻ" }).click();
  await expect(page.getByRole("status")).toContainText("Đã chia sẻ");
  expect(server.sent).toEqual([{ summary_id: "s1", hcp_id: "h1", sections: ["medications"], expires_in_days: 30, consent: true }]);
  await page.getByRole("button", { name: "Thu hồi quyền xem của BS. Nguyễn An" }).click();
  await expect(page.getByText("Không có ai đang xem được")).toBeVisible();
  await page.getByText("Đã kết thúc (1)").click();
  await expect(page.locator(".share-row")).toContainText("Thu hồi");
});

test("declining or a failed request shares nothing", { tag: ["@UC-13", "@F-13.1", "@F-13.4"] }, async ({ page }) => {
  const server = await openPatient(page);
  server.failShare = true;
  await choose(page);
  await page.getByRole("button", { name: "Đồng ý chia sẻ" }).click();
  await expect(page.getByRole("alert")).toContainText("Core database is unavailable");
  await page.getByRole("dialog").getByRole("button", { name: "Hủy", exact: true }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.locator(".share-row")).toHaveCount(0);
  expect(server.sent).toHaveLength(0);
});

test("an older version without expiry replaces the current access", { tag: ["@UC-13", "@F-13.0"] }, async ({ page }) => {
  const server = await openPatient(page, [summary(2), summary(1)], [grant("g0", "ACTIVE")]);
  await page.getByLabel("Bản tóm tắt").selectOption("s1");
  await page.getByLabel("Thời hạn").selectOption({ label: "Đến khi tôi thu hồi" });
  await choose(page);
  await expect(page.getByRole("dialog")).toContainText("sẽ được thay bằng lựa chọn mới");
  await page.getByRole("button", { name: "Đồng ý chia sẻ" }).click();
  await expect(page.getByRole("status")).toContainText("Đã chia sẻ");
  expect(server.sent[0]).toMatchObject({ summary_id: "s1", expires_in_days: null });
});

test("no saved summary leads to the summary page", { tag: ["@UC-13", "@F-13.3"] }, async ({ page }) => {
  await openPatient(page, []);
  await page.getByRole("link", { name: "Mở tóm tắt sức khỏe" }).click();
  await expect(page).toHaveURL("/health-summary");
});

test("a failed load can be retried", { tag: ["@UC-13"] }, async ({ page }) => {
  const server = await openPatient(page);
  await expect(page.getByLabel("Người nhận")).toBeVisible();
  server.failing = true;
  await page.reload();
  await expect(page.locator(".notice--warning")).toContainText("Core database is unavailable");
  server.failing = false;
  await page.getByRole("button", { name: "Tải lại" }).click();
  await expect(page.getByLabel("Người nhận")).toBeVisible();
});

async function openClinician(page: Page, path: string, patients: SharedPatient[]) {
  const server = { patients };
  await page.route("**/api/v1/hcp/patients", (route) => route.fulfill({ json: server.patients }));
  await page.route("**/api/v1/hcp/patients/*/summary", (route) => route.fulfill({ json: { as_of: "2026-12-20", sections: sections.slice(0, 2) } }));
  expect((await page.request.post("/api/auth/login", { data: { email: "an.demo@example.com", password: "An-hcp-2026" } })).status()).toBe(200);
  await page.goto(path);
  return server;
}
const patients: SharedPatient[] = [
  { id: "p1", full_name: "Trần Thị Mai", granted_at: "2026-12-20T03:00:00Z", expires_at: "2027-01-20T03:00:00Z" },
  { id: "p2", full_name: "Lê Văn Hùng", granted_at: "2026-12-19T03:00:00Z", expires_at: null }];

test("clinician finds a patient and reads the shared summary only", { tag: ["@UC-13", "@F-13.0"] }, async ({ page }) => {
  const server = await openClinician(page, "/hcp/patients", patients);
  await page.getByLabel("Tìm bệnh nhân").fill("mai");
  await expect(page.getByRole("link", { name: /Lê Văn Hùng/ })).toHaveCount(0);
  await page.getByRole("link", { name: /Trần Thị Mai/ }).click();
  await expect(page).toHaveURL("/hcp/patients/p1/summary");
  const record = page.getByRole("region", { name: "Chi tiết hồ sơ" });
  await expect(record).toContainText("Dữ liệu đến ngày 20/12/2026");
  await expect(record).toContainText("Clopidogrel 75 mg");
  await expect(record.getByRole("button")).toHaveCount(0);
  server.patients = [];
  await page.reload();
  await expect(page.getByRole("heading", { name: "Không xem được hồ sơ này" })).toBeVisible();
  await expect(page.getByText("Clopidogrel 75 mg")).toHaveCount(0);
});

test("clinician without shared summaries sees an empty state", { tag: ["@UC-13"] }, async ({ page }) => {
  await openClinician(page, "/hcp/patients", []);
  await expect(page.getByRole("heading", { name: "Chưa có hồ sơ được chia sẻ" })).toBeVisible();
});

for (const width of [375, 1440]) {
  const fits = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth);
  const shot = async (page: Page, name: string) => {
    if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/${name}-${width}.png`, fullPage: true });
  };
  test(`sharing fits a ${width}px screen`, { tag: ["@UC-13"] }, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await openPatient(page, [summary(2), summary(1)], [grant("g1", "ACTIVE"), grant("g2", "EXPIRED", providers[1])]);
    await expect(page.locator(".share-row").first()).toBeVisible();
    expect(await fits(page)).toBe(true);
    await shot(page, "share");
    await choose(page);
    await expect(page.getByRole("dialog")).toBeVisible();
    expect(await fits(page)).toBe(true);
    if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/share-confirm-${width}.png` });
  });
  test(`shared summary fits a ${width}px screen`, { tag: ["@UC-13"] }, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await openClinician(page, "/hcp/patients/p1/summary", patients);
    await expect(page.getByText("Clopidogrel 75 mg")).toBeVisible();
    expect(await fits(page)).toBe(true);
    await shot(page, "shared");
  });
}
