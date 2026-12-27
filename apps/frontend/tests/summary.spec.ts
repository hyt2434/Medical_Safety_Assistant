import { test, expect } from "./coverage";
import type { Page } from "@playwright/test";
import type { Summary, SummaryContent } from "../src/api";
import { login } from "./intake-fixture";
import { profileFixture } from "./profile-fixture";

const content: SummaryContent = { as_of: "2026-12-20", gaps: ["Bệnh nền: chưa khai báo"], sections: [
  { key: "profile", title: "Thông tin sức khỏe", lines: ["Dị ứng: Penicillin (tự khai)", "Bệnh nền: Chưa khai báo"] },
  { key: "medications", title: "Thuốc đã xác nhận", lines: ["Clopidogrel 75 mg, 1 viên (xác nhận 18/12/2026)"] },
  { key: "safety", title: "Kiểm tra an toàn thuốc", lines: ["Kiểm tra ngày 19/12/2026", "Nghiêm trọng: tương tác thuốc (Clopidogrel, Omeprazole)"] },
  { key: "adherence", title: "Tuân thủ dùng thuốc", lines: ["30 ngày qua: đã uống 12/14 lần đến hạn"] }] };
const summary = (version: number, first = "Dị ứng: Penicillin (tự khai)"): Summary => ({ ...content, id: `s${version}`, version,
  confirmed_at: `2026-12-${19 + version}T03:00:00Z`,
  sections: [{ ...content.sections[0], lines: [first] }, ...content.sections.slice(1)] });

async function open(page: Page, saved: Summary[] = []) {
  const server = { saved, outdated: false, empty: false, failing: false, loseReply: false, drafts: 0, confirms: [] as Record<string, unknown>[] };
  await profileFixture(page);
  await page.route(/\/api\/v1\/summaries(\/.*)?$/, (route) => {
    const part = new URL(route.request().url()).pathname.split("/")[4];
    const fail = (status: number, code: string) => route.fulfill({ status, json: { error: { code, message: "Core database is unavailable" } } });
    if (server.failing) return fail(503, "UNAVAILABLE");
    if (part === "draft") {
      if (server.empty) return fail(409, "NO_SUMMARY_DATA");
      server.drafts += 1;
      return route.fulfill({ json: { ...content, workflow_id: "w1", draft_revision: server.drafts + 1, digest: "c".repeat(64), generated_at: "2026-12-20T03:00:00Z" } });
    }
    if (part === "confirm") {
      const body = route.request().postDataJSON();
      server.confirms.push(body);
      if (body.draft_revision !== server.drafts + 1) return fail(409, "CONFLICT");
      if (!server.confirms.slice(0, -1).some((other) => other.request_key === body.request_key)) server.saved.unshift(summary(server.saved.length + 1));
      if (server.loseReply) { server.loseReply = false; return fail(503, "UNAVAILABLE"); }
      return route.fulfill({ status: 201, json: server.saved[0] });
    }
    if (part) return route.fulfill({ json: server.saved.find((row) => row.id === part) });
    return route.fulfill({ json: { latest: server.saved[0] ?? null, outdated: server.outdated,
      versions: server.saved.map(({ id, version, confirmed_at }) => ({ id, version, confirmed_at })) } });
  });
  await login(page);
  await page.goto("/health-summary");
  return server;
}
const create = (page: Page) => page.getByRole("button", { name: "Tạo bản tóm tắt" }).click();

test("patient reviews a draft and confirms it", { tag: ["@UC-12", "@F-12.0"] }, async ({ page }) => {
  const server = await open(page);
  await expect(page.getByRole("heading", { name: "Chưa có bản tóm tắt" })).toBeVisible();
  await create(page);
  await expect(page.getByRole("heading", { name: "Kiểm tra bản nháp" })).toBeVisible();
  await expect(page.locator(".notice--warning")).toContainText("Bệnh nền: chưa khai báo");
  await expect(page.getByRole("region", { name: "Tuân thủ dùng thuốc" })).toContainText("đã uống 12/14 lần");
  await page.getByRole("button", { name: "Xác nhận và lưu" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Đã lưu bản tóm tắt." })).toBeVisible();
  await expect(page.getByRole("region", { name: "Kiểm tra an toàn thuốc" })).toContainText("Nghiêm trọng");
  expect(server.confirms).toEqual([{ workflow_id: "w1", draft_revision: 2, digest: "c".repeat(64), confirm: true, request_key: expect.any(String) }]);
});

test("cancelling a draft saves nothing", { tag: ["@UC-12", "@F-12.3"] }, async ({ page }) => {
  const server = await open(page);
  await create(page);
  await page.getByRole("button", { name: "Hủy", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Chưa có bản tóm tắt" })).toBeVisible();
  expect(server.confirms).toHaveLength(0);
});

test("a patient without data is sent to the profile", { tag: ["@UC-12", "@F-12.1"] }, async ({ page }) => {
  const server = await open(page);
  server.empty = true;
  await create(page);
  await expect(page.getByRole("heading", { name: "Chưa có dữ liệu để tóm tắt" })).toBeVisible();
  await page.getByRole("link", { name: "Mở hồ sơ" }).click();
  await expect(page).toHaveURL("/profile");
});

test("changed records need a new draft, and retrying a lost reply saves once", { tag: ["@UC-12", "@F-12.2", "@F-12.3"] }, async ({ page }) => {
  const server = await open(page);
  await create(page);
  server.drafts += 1;
  await page.getByRole("button", { name: "Xác nhận và lưu" }).click();
  await expect(page.getByRole("alert")).toContainText("Hãy tạo lại bản nháp");
  await page.getByRole("button", { name: "Tạo lại bản nháp" }).click();
  await expect(page.getByRole("alert")).toHaveCount(0);
  server.loseReply = true;
  await page.getByRole("button", { name: "Xác nhận và lưu" }).click();
  await expect(page.getByRole("alert")).toContainText("Core database is unavailable");
  await page.getByRole("button", { name: "Xác nhận và lưu" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Đã lưu" })).toBeVisible();
  expect(server.saved).toHaveLength(1);
});

test("older versions stay readable and newer records are announced", { tag: ["@UC-12", "@F-12.0"] }, async ({ page }) => {
  await open(page, [summary(2), summary(1, "Dị ứng: Chưa rõ")]);
  const profile = page.getByRole("region", { name: "Thông tin sức khỏe" });
  await expect(profile).toContainText("Penicillin");
  await expect(page.locator(".notice--warning")).toHaveCount(0);
  await page.getByLabel("Phiên bản").selectOption("s1");
  await expect(profile).toContainText("Dị ứng: Chưa rõ");
});

test("outdated summary and failed load are shown", { tag: ["@UC-12"] }, async ({ page }) => {
  const server = await open(page, [summary(1)]);
  server.outdated = true;
  await page.reload();
  await expect(page.locator(".notice--warning")).toContainText("đã thay đổi sau bản này");
  server.failing = true;
  await page.reload();
  await expect(page.locator(".notice--warning")).toContainText("Core database is unavailable");
  server.failing = false;
  await page.getByRole("button", { name: "Thử lại" }).click();
  await expect(page.getByRole("region", { name: "Thông tin sức khỏe" })).toBeVisible();
});

for (const width of [375, 1440])
  test(`summary and draft fit a ${width}px screen`, { tag: ["@UC-12"] }, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await open(page, [summary(2, "Dị ứng: " + "Penicillin".repeat(14)), summary(1)]);
    await expect(page.getByRole("region")).not.toHaveCount(0);
    const fits = () => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth);
    expect(await fits()).toBe(true);
    if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/summary-${width}.png`, fullPage: true });
    await create(page);
    await expect(page.getByRole("heading", { name: "Kiểm tra bản nháp" })).toBeVisible();
    expect(await fits()).toBe(true);
    if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/summary-draft-${width}.png`, fullPage: true });
  });
