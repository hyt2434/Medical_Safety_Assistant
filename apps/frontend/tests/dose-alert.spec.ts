import { test, expect } from "./coverage";
import type { BrowserContext, Page } from "@playwright/test";
import type { DoseOccurrence } from "../src/api";
import { login } from "./intake-fixture";

const DUE = Date.parse("2026-12-27T01:00:00Z"); // 08:00 in Vietnam
const minutes = (n: number) => n * 60_000;
const row = (name: string, change: Partial<DoseOccurrence> = {}): DoseOccurrence => ({ schedule_id: `schedule-${name}`, name, time: "08:00", dose_raw: "1 viên",
  scheduled_for: new Date(DUE).toISOString(), status: "PENDING", record_id: null, due: false, reminder_enabled: true, ...change });

/** One reminder server for every tab of the context, a fixed page clock and a recorder for browser notifications. */
async function serve(context: BrowserContext, rows: DoseOccurrence[]) {
  const server = { rows, saved: [] as { schedule_id: string; status: string }[], failing: false, conflict: false };
  await context.route("**/api/v1/reminders/**", (route) => {
    const path = new URL(route.request().url()).pathname;
    if (server.failing) return route.fulfill({ status: 503, json: { error: { code: "UNAVAILABLE", message: "x" } } });
    if (path.endsWith("/doses")) {
      const body = route.request().postDataJSON();
      const status = server.conflict ? "SKIPPED" : body.status;
      server.saved.push(body);
      server.rows = server.rows.map((item) => (item.schedule_id === body.schedule_id ? { ...item, status, record_id: "r1" } : item));
      return server.conflict ? route.fulfill({ status: 409, json: { error: { code: "CONFLICT", message: "x" } } }) : route.fulfill({ status: 201, json: { id: "r1" } });
    }
    return route.fulfill({ json: path.endsWith("/today") ? server.rows : path.endsWith("/adherence") ? { days: 7, taken: 0, total_due: 0, rate: null } : [] });
  });
  await context.route("**/api/v1/hcp/**", (route) => route.fulfill({ json: [] }));
  return server;
}
async function open(page: Page, at: number, path = "/account", permission: NotificationPermission = "granted") {
  await page.addInitScript((value) => {
    const shown: { title: string; body?: string }[] = [];
    let permission = value;
    class Fake { onclick = null; close() {} constructor(title: string, options?: NotificationOptions) { shown.push({ title, body: options?.body }); }
      static get permission() { return permission; }
      static async requestPermission() { permission = "granted"; return permission; } }
    Object.assign(window, { Notification: Fake, shownNotifications: shown });
    Object.defineProperty(document, "hasFocus", { value: () => false });
  }, permission);
  // The clock and the session belong to the whole context, so a second tab shares them.
  if (!(await page.context().cookies()).length) {
    await page.clock.install({ time: DUE + at });
    await login(page);
  }
  await page.goto(path);
}
const shown = (page: Page) => page.evaluate(() => (window as unknown as { shownNotifications: { title: string; body?: string }[] }).shownNotifications);
const alert = (page: Page) => page.getByRole("region", { name: "Đến giờ dùng thuốc" });
const bell = (page: Page) => page.getByRole("button", { name: /^Nhắc dùng thuốc/ });

test("doses due together alert on any page at the exact time and are recorded", { tag: ["@UC-08", "@F-08.0"] }, async ({ page, context }) => {
  const server = await serve(context, [row("Thuốc A"), row("Thuốc B"), row("Thuốc C", { reminder_enabled: false }), row("Thuốc D", { status: "TAKEN" })]);
  await open(page, -minutes(1) / 2);
  await expect(bell(page)).toHaveAccessibleName("Nhắc dùng thuốc");
  await expect(alert(page)).toHaveCount(0);
  await page.clock.runFor(minutes(1) / 2 + 100);
  await expect(alert(page).getByRole("listitem")).toHaveCount(2);
  await expect(alert(page)).toContainText("Thuốc A");
  await expect(alert(page)).toContainText("1 viên, lúc 08:00");
  await expect(bell(page)).toHaveAccessibleName("Nhắc dùng thuốc, 2 liều chờ ghi nhận");
  await expect.poll(() => shown(page)).toEqual([{ title: "Đến giờ dùng thuốc", body: "Mở Tiểu Bạch để xem và ghi nhận." }]);
  await page.getByRole("button", { name: "Đã uống Thuốc A lúc 08:00" }).click();
  await expect(alert(page).getByRole("listitem")).toHaveCount(1);
  await page.getByRole("button", { name: "Bỏ qua liều Thuốc B lúc 08:00" }).click();
  await expect(alert(page)).toHaveCount(0);
  expect(server.saved.map((item) => [item.schedule_id, item.status])).toEqual([["schedule-Thuốc A", "TAKEN"], ["schedule-Thuốc B", "SKIPPED"]]);
  expect(await shown(page)).toHaveLength(1);
});

test("one answer covers every medicine of the same time", { tag: ["@UC-08", "@F-08.0"] }, async ({ page, context }) => {
  const server = await serve(context, [row("Thuốc A"), row("Thuốc B")]);
  await open(page, minutes(1));
  await page.getByRole("button", { name: "Đã uống cả 2 thuốc" }).click();
  await expect(alert(page)).toHaveCount(0);
  expect(server.saved.map((item) => item.status)).toEqual(["TAKEN", "TAKEN"]);
});

test("remind again waits ten minutes, survives a reload and works past the hour", { tag: ["@UC-08", "@F-08.0"] }, async ({ page, context }) => {
  await serve(context, [row("Thuốc A")]);
  await open(page, minutes(55));
  await page.getByRole("button", { name: "Nhắc lại sau 10 phút" }).click();
  await expect(alert(page)).toHaveCount(0);
  await expect(bell(page)).toHaveAccessibleName(/1 liều/);
  await page.reload();
  await expect(bell(page)).toHaveAccessibleName(/1 liều/);
  await expect(alert(page)).toHaveCount(0);
  await page.clock.runFor(minutes(9));
  await expect(alert(page)).toHaveCount(0);
  await page.clock.runFor(minutes(2));
  await expect(alert(page)).toContainText("Thuốc A");
  await expect.poll(async () => (await shown(page)).length).toBe(1);
});

test("an older dose stays in the bell without an alert", { tag: ["@UC-08", "@F-08.0"] }, async ({ page, context }) => {
  const server = await serve(context, [row("Thuốc A")]);
  await open(page, minutes(61));
  await expect(bell(page)).toHaveAccessibleName(/1 liều/);
  await expect(alert(page)).toHaveCount(0);
  await bell(page).click();
  await page.getByRole("dialog").getByRole("button", { name: /^Đã uống/ }).click();
  await expect(page.getByRole("dialog")).toContainText("Không có liều nào chờ ghi nhận.");
  expect(server.saved).toHaveLength(1);
});

test("two tabs notify once and share the answer", { tag: ["@UC-08"] }, async ({ page, context }) => {
  await serve(context, [row("Thuốc A")]);
  await open(page, -minutes(1) / 2);
  const second = await context.newPage();
  await open(second, -minutes(1) / 2);
  await page.clock.runFor(minutes(1));
  await expect(alert(page)).toBeVisible();
  await expect(alert(second)).toBeVisible();
  await expect.poll(async () => (await shown(page)).length + (await shown(second)).length).toBe(1);
  await page.getByRole("button", { name: /^Đã uống Thuốc A/ }).click();
  await expect(alert(second)).toHaveCount(0);
});

test("blocked notifications keep the alert in the app; permission is asked only on request", { tag: ["@UC-06", "@F-06.5"] }, async ({ page, context }) => {
  await serve(context, [row("Thuốc A")]);
  await open(page, minutes(1), "/account", "denied");
  await expect(alert(page)).toBeVisible();
  expect(await shown(page)).toEqual([]);
  await bell(page).click();
  await expect(page.getByRole("dialog")).toContainText("Trình duyệt đang chặn thông báo");
  await page.getByLabel("Phát âm báo").uncheck();
  await page.reload();
  await bell(page).click();
  await expect(page.getByLabel("Phát âm báo")).not.toBeChecked();
  const other = await context.newPage();
  await open(other, minutes(2), "/account", "default");
  await bell(other).click();
  await other.getByRole("button", { name: "Bật thông báo của trình duyệt" }).click();
  await expect(other.getByRole("button", { name: "Bật thông báo của trình duyệt" })).toHaveCount(0);
});

test("a failed save keeps the alert and an answer from elsewhere closes it", { tag: ["@UC-08", "@F-08.3"] }, async ({ page, context }) => {
  const server = await serve(context, [row("Thuốc A")]);
  await open(page, minutes(1));
  await expect(alert(page)).toBeVisible();
  server.failing = true;
  await page.getByRole("button", { name: /^Đã uống Thuốc A/ }).click();
  await expect(alert(page).getByText("Chưa ghi nhận được. Hãy thử lại.")).toBeVisible();
  Object.assign(server, { failing: false, conflict: true });
  await page.getByRole("button", { name: /^Đã uống Thuốc A/ }).click();
  await expect(alert(page)).toHaveCount(0);
});

test("only patients have the bell, and the alert fits small and large screens", { tag: ["@UC-08"] }, async ({ page, context }) => {
  test.setTimeout(60_000);
  await serve(context, [row("Thuốc A"), row("Essium 40 mg Powder For Solution For I.V. Injection/Infusion")]);
  await open(page, minutes(1), "/dashboard");
  for (const width of [375, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    await expect(alert(page)).toBeVisible();
    await expect(bell(page)).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/dose-alert-${width}.png` });
    await bell(page).click();
    if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/dose-bell-${width}.png` });
    await page.getByRole("button", { name: "Đóng", exact: true }).click();
  }
  await page.request.post("/api/auth/logout");
  await page.request.post("/api/auth/login", { data: { email: "an.demo@example.com", password: "An-hcp-2026" } });
  await page.goto("/hcp");
  await expect(page.getByRole("link", { name: "Hàng chờ", exact: true })).toBeVisible();
  await expect(bell(page)).toHaveCount(0);
  await expect(alert(page)).toHaveCount(0);
});
