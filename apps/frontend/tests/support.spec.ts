import { test, expect } from "./coverage";
import type { Page } from "@playwright/test";
import type { SupportTicket, SupportTicketDetail, TicketStatus } from "../src/api";

const accounts = { mai: "Mai-patient-2026", an: "An-hcp-2026", khoa: "Khoa-support-2026", ha: "Ha-admin-2026" };
const staff = [{ id: "s1", full_name: "Phạm Khoa" }, { id: "s2", full_name: "Đỗ Linh" }];
const ticket = (n: number, status: TicketStatus = "OPEN", assignee: (typeof staff)[number] | null = null, subject = `Sự cố số ${n}`): SupportTicket => ({
  id: `0000000${n}-0000-4000-8000-000000000000`, code: `SUP-0000000${n}`, subject, status, requester: "Trần Thị Mai",
  created_at: "2026-12-26T03:00:00Z", updated_at: "2026-12-27T03:00:00Z", assignee_id: assignee?.id ?? null, assignee: assignee?.full_name ?? null });
const failure = { status: 503, json: { error: { code: "UNAVAILABLE", message: "Core database is unavailable" } } };

/** In-memory ticket API for one signed-in account. */
async function open(page: Page, name: keyof typeof accounts, path: string, tickets: SupportTicket[] = []) {
  const role = name === "khoa" ? "STAFF" : "REQUESTER";
  const server = { tickets, staff, failing: false, sent: [] as Record<string, unknown>[],
    messages: [{ id: "m1", author: "Trần Thị Mai", mine: role === "REQUESTER", content: "Trang lịch trắng\nsau khi chọn ngày", created_at: "2026-12-26T03:00:00Z" }] };
  await page.route("**/api/v1/support/**", (route) => {
    const request = route.request(), [, , , , area, id, action] = new URL(request.url()).pathname.split("/");
    if (server.failing) return route.fulfill(failure);
    if (area === "assignments") return route.fulfill({ json: { tickets: server.tickets, staff: server.staff } });
    if (request.method() === "GET" && !id) return route.fulfill({ json: server.tickets });
    const body = request.postDataJSON();
    if (body) server.sent.push(body);
    if (!id) {
      server.tickets = [ticket(9, "OPEN", null, body.subject), ...server.tickets];
      server.messages[0].content = body.description;
      return route.fulfill({ status: 201, json: server.tickets[0] });
    }
    const change = (patch: Partial<SupportTicket>) => { server.tickets = server.tickets.map((row) => (row.id === id ? { ...row, ...patch } : row)); };
    if (action === "assignee") change({ assignee_id: body.staff_id, assignee: staff.find((row) => row.id === body.staff_id)!.full_name });
    if (action === "close") change({ status: "CLOSED" });
    if (action === "messages") {
      change({ status: body.status ?? "IN_PROGRESS" });
      server.messages = [...server.messages, { id: `m${server.messages.length + 1}`, author: "x", mine: true, content: body.text, created_at: "2026-12-27T04:00:00Z" }];
    }
    const found = server.tickets.find((row) => row.id === id);
    if (!found) return route.fulfill({ status: 403, json: { error: { code: "FORBIDDEN", message: "Ticket access denied" } } });
    const detail: SupportTicketDetail = { ...found, role, messages: server.messages };
    return route.fulfill({ json: action === "assignee" ? found : detail });
  });
  await page.addLocatorHandler(page.getByRole("button", { name: "Nhắc lại sau 7 ngày", exact: true }), (button) => button.click());
  expect((await page.request.post("/api/auth/login", { data: { email: `${name}.demo@example.com`, password: accounts[name] } })).status()).toBe(200);
  await page.goto(path);
  return server;
}

test("patient reports an issue after reviewing what is sent", { tag: ["@UC-16", "@F-16.0"] }, async ({ page }) => {
  const server = await open(page, "mai", "/dashboard");
  await page.getByRole("link", { name: "Hỗ trợ kỹ thuật" }).click();
  await page.getByRole("link", { name: "Báo sự cố" }).click();
  await page.getByLabel("Vấn đề").fill("Không mở được lịch");
  await page.getByLabel("Bạn đã làm gì và thấy gì?").fill("Chọn ngày thì trang trắng");
  await page.getByRole("button", { name: "Xem lại" }).click();
  await expect(page.getByRole("main")).toContainText("Trang: /dashboard");
  await page.getByRole("button", { name: "Sửa lại" }).click();
  await expect(page.getByLabel("Vấn đề")).toHaveValue("Không mở được lịch");
  await page.getByLabel("Gửi kèm thông tin trình duyệt").uncheck();
  await page.getByRole("button", { name: "Xem lại" }).click();
  await expect(page.getByRole("main")).not.toContainText("Trình duyệt:");
  expect(server.sent).toEqual([]);
  await page.getByRole("button", { name: "Gửi yêu cầu" }).click();
  await expect(page.getByRole("status")).toContainText("Đã gửi yêu cầu SUP-00000009");
  await expect(page.getByRole("main")).toContainText("Chưa phân công");
  expect(server.sent).toEqual([{ subject: "Không mở được lịch", description: "Chọn ngày thì trang trắng" }]);
});

test("a failed report keeps the text and record ids stay private", { tag: ["@UC-16", "@F-16.1", "@F-16.2", "@F-16.3"] }, async ({ page }) => {
  const server = await open(page, "an", "/hcp/patients/0a1b2c3d-1111-4222-8333-444455556666/summary");
  await page.getByRole("link", { name: "Hỗ trợ kỹ thuật" }).click();
  await page.getByRole("link", { name: "Báo sự cố" }).click();
  await page.getByLabel("Vấn đề").fill("Lỗi hồ sơ");
  await page.getByLabel("Bạn đã làm gì và thấy gì?").fill("   ");
  await page.getByRole("button", { name: "Xem lại" }).click();
  await expect(page.getByRole("button", { name: "Gửi yêu cầu" })).toHaveCount(0);
  await page.getByLabel("Bạn đã làm gì và thấy gì?").fill("Không tải được");
  await page.getByRole("button", { name: "Xem lại" }).click();
  await expect(page.getByRole("main")).toContainText("Trang: /hcp/patients/…/summary");
  await expect(page.getByRole("main")).not.toContainText("0a1b2c3d");
  server.failing = true;
  await page.getByRole("button", { name: "Gửi yêu cầu" }).click();
  await expect(page.getByRole("alert")).toBeVisible();
  server.failing = false;
  await page.getByRole("button", { name: "Gửi yêu cầu" }).click();
  await expect(page).toHaveURL(/\/support\/00000009/);
});

test("requester answers in the same ticket and closes it", { tag: ["@UC-17", "@F-17.1"] }, async ({ page }) => {
  const server = await open(page, "mai", "/support", [ticket(1, "AWAITING_USER", staff[0])]);
  await expect(page.getByRole("link", { name: /Sự cố số 1/ })).toContainText("Chờ bạn trả lời");
  await page.getByRole("link", { name: /Sự cố số 1/ }).click();
  await expect(page.getByLabel("Trạng thái sau khi trả lời")).toHaveCount(0);
  await page.getByLabel("Trả lời").fill("Tôi dùng Chrome");
  await page.getByRole("button", { name: "Gửi trả lời" }).click();
  await expect(page.getByRole("list", { name: "Trao đổi" })).toContainText("Tôi dùng Chrome");
  await expect(page.getByRole("main")).toContainText("Đang xử lý");
  expect(server.sent).toEqual([{ text: "Tôi dùng Chrome" }]);
  await page.getByRole("button", { name: "Đóng yêu cầu" }).click();
  await expect(page.getByRole("main")).toContainText("Yêu cầu đã đóng.");
  await expect(page.getByLabel("Trả lời")).toHaveCount(0);
});

test("support filters the queue, asks for details and sets the status", { tag: ["@UC-17", "@F-17.0", "@F-17.1"] }, async ({ page }) => {
  const server = await open(page, "khoa", "/staff", [ticket(1, "OPEN", staff[0]), ticket(2, "IN_PROGRESS", staff[0], "Lỗi đăng nhập"), ticket(3, "RESOLVED", staff[0])]);
  await expect(page.getByRole("link", { name: /Sự cố số 3/ })).toHaveCount(0);
  await page.getByRole("link", { name: "Xem yêu cầu được giao" }).click();
  await page.getByLabel("Trạng thái").selectOption("RESOLVED");
  await expect(page.getByRole("link", { name: /Sự cố số 3/ })).toBeVisible();
  await page.getByLabel("Trạng thái").selectOption("ALL");
  await page.getByLabel("Tìm yêu cầu").fill("sup-00000001");
  await expect(page.getByRole("link", { name: /Lỗi đăng nhập/ })).toHaveCount(0);
  await page.getByRole("link", { name: /Sự cố số 1/ }).click();
  await expect(page.getByRole("main")).toContainText("Trần Thị Mai");
  await expect(page.getByRole("button", { name: "Đóng yêu cầu" })).toHaveCount(0);
  await page.getByLabel(/^Trả lời/).fill("Bạn dùng trình duyệt nào?");
  await page.getByLabel("Trạng thái sau khi trả lời").selectOption("AWAITING_USER");
  await page.getByRole("button", { name: "Gửi trả lời" }).click();
  await expect(page.getByRole("main")).toContainText("Chờ người gửi trả lời");
  expect(server.sent).toEqual([{ text: "Bạn dùng trình duyệt nào?", status: "AWAITING_USER" }]);
});

test("admin assigns a ticket without opening the conversation", { tag: ["@UC-17"] }, async ({ page }) => {
  const server = await open(page, "ha", "/admin", [ticket(1), ticket(2, "IN_PROGRESS", staff[1])]);
  await page.getByRole("link", { name: /Yêu cầu hỗ trợ/ }).click();
  await expect(page.getByText("Sự cố số 2")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Giao SUP-00000001" })).toBeDisabled();
  await page.getByLabel("Hiển thị").selectOption("ACTIVE");
  await page.getByLabel("Người xử lý SUP-00000001").selectOption("s1");
  await page.getByRole("button", { name: "Giao SUP-00000001" }).click();
  await expect(page.getByRole("status")).toHaveText(/^Đã giao \S+ cho Phạm Khoa\.$/);
  expect(server.sent).toEqual([{ staff_id: "s1" }]);
  await expect(page.getByRole("main")).not.toContainText("Trang lịch trắng");
});

test("a server error can be retried and a foreign ticket stays closed", { tag: ["@UC-17", "@F-17.4"] }, async ({ page }) => {
  const server = await open(page, "mai", "/support");
  await expect(page.getByRole("heading", { name: "Bạn chưa gửi yêu cầu nào" })).toBeVisible();
  server.failing = true;
  await page.reload();
  await expect(page.getByRole("button", { name: "Thử lại" })).toBeVisible();
  server.failing = false;
  await page.getByRole("button", { name: "Thử lại" }).click();
  await expect(page.getByRole("heading", { name: "Bạn chưa gửi yêu cầu nào" })).toBeVisible();
  await page.goto(`/support/${ticket(5).id}`);
  await expect(page.getByRole("button", { name: "Thử lại" })).toBeVisible();
  await expect(page.getByLabel("Trả lời")).toHaveCount(0);
});

for (const width of [375, 1440])
  test(`support pages fit a ${width}px screen`, { tag: ["@UC-16", "@UC-17"] }, async ({ browser }) => {
    test.setTimeout(120_000); // Seven pages, each with its own session.
    const long = "Không mở được trang lịch nhắc thuốc sau khi chọn ngày trong tháng";
    const rows = [ticket(1, "OPEN", null, long), ticket(2, "AWAITING_USER", staff[0]), ticket(3, "CLOSED", staff[1])];
    const pages: [keyof typeof accounts, string, string][] = [["mai", "/support", "list"], ["mai", "/support/new", "report"],
      ["mai", `/support/${rows[1].id}`, "detail"], ["khoa", "/staff", "staff"], ["khoa", "/staff/tickets", "queue"],
      ["khoa", `/staff/tickets/${rows[1].id}`, "staff-detail"], ["ha", "/admin/tickets", "assign"]];
    for (const [name, path, shot] of pages) {
      const context = await browser.newContext({ viewport: { width, height: 900 } });
      const page = await context.newPage();
      await open(page, name, path, rows);
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      if (shot === "assign") await page.getByLabel("Hiển thị").selectOption("ALL");
      await page.waitForLoadState("networkidle");
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), path).toBe(true);
      if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/support-${shot}-${width}.png`, fullPage: true });
      await context.close();
    }
  });
