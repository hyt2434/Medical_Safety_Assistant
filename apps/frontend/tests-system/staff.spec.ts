import type { Browser, Page } from "@playwright/test";
import { test, expect, call, patient, staff, unique } from "./helpers";

// UC-14 Review Medication Reference Data. The catalog has thousands of records; each scenario takes its own.
const PRODUCTS = ["Hatacil 500", "DOMESIM 20 mg", "Panadol Viên Sủi", "Alltrex", "Essium 40 mg"];
async function record(browser: Browser, product: number) {
  const page = await staff(browser, "reviewer");
  const { records } = await call(page, "GET", `/api/v1/reference-review/records?q=${encodeURIComponent(PRODUCTS[product])}&unmapped=false&page=1`);
  await page.goto(`/reviewer/records/${records[0].id}`);
  await expect(page.getByRole("heading", { level: 1 })).toContainText(records[0].brand_name);
  return { page, id: records[0].id as string, name: records[0].brand_name as string };
}
async function decide(page: Page, choice: string, reason: string) {
  await page.getByLabel(choice).check();
  await page.getByLabel("Lý do").fill(reason);
  await page.getByRole("button", { name: "Lưu quyết định" }).click();
}

test("a record is accepted and the decision is kept in the history", { tag: ["@UC-14", "@F-14.0", "@real-api"] }, async ({ browser }) => {
  const { page, name } = await record(browser, 0), reason = unique("Khớp số đăng ký");
  await decide(page, "Đúng nguồn", reason);
  await expect(page.getByRole("status")).toHaveText("Đã lưu quyết định.");
  await page.goto("/reviewer/history");
  await expect(page.getByRole("listitem").filter({ hasText: reason })).toContainText(name);
});

test("a component mapping is rejected on its own, with a reason", { tag: ["@UC-14", "@F-14.1", "@real-api"] }, async ({ browser }) => {
  const { page } = await record(browser, 1);
  await page.getByLabel("Phần được rà soát").selectOption({ index: 2 });
  await decide(page, "Không dùng", "   ");
  await expect(page.getByRole("status").filter({ hasText: "Đã lưu quyết định." })).toHaveCount(0);
  await decide(page, "Không dùng", unique("Chưa đủ bằng chứng"));
  await expect(page.getByRole("status")).toHaveText("Đã lưu quyết định.");
});

test("a decision made meanwhile must be read before deciding", { tag: ["@UC-14", "@F-14.2", "@real-api"] }, async ({ browser }) => {
  const { page, id } = await record(browser, 2);
  const other = await staff(browser, "multi");
  await call(other, "POST", "/api/auth/switch-context", { context: "medical_reviewer" });
  await other.goto(`/reviewer/records/${id}`);
  await decide(other, "Không dùng", unique("Sai dạng bào chế"));
  await expect(other.getByRole("status")).toHaveText("Đã lưu quyết định.");
  await decide(page, "Đúng nguồn", "Khớp nguồn");
  await expect(page.getByText("quyết định chưa được lưu")).toBeVisible();
  await page.getByRole("button", { name: "Tải bản mới" }).click();
  await expect(page.getByRole("heading", { level: 1 }).locator("xpath=../..")).toContainText("Không dùng");
  await expect(page.getByLabel("Lý do")).toHaveValue("Khớp nguồn");
  await page.getByRole("button", { name: "Lưu quyết định" }).click();
  await expect(page.getByRole("status")).toHaveText("Đã lưu quyết định.");
});

test("leaving a record without saving records no decision", { tag: ["@UC-14", "@F-14.3", "@real-api"] }, async ({ browser }) => {
  const { page } = await record(browser, 3), reason = unique("Chưa quyết định");
  await page.getByLabel("Đúng nguồn").check();
  await page.getByLabel("Lý do").fill(reason);
  await page.goto("/reviewer/queue");
  const { decisions } = await call(page, "GET", "/api/v1/reference-review/history?page=1");
  expect(JSON.stringify(decisions)).not.toContain(reason);
});

test("records are found by name and by missing mapping", { tag: ["@UC-14", "@F-14.0", "@real-api"] }, async ({ browser }) => {
  const page = await staff(browser, "reviewer");
  await page.goto("/reviewer/queue");
  await page.getByLabel("Tìm tên thuốc").fill("DOMESIM 20");
  await expect(page.getByRole("link", { name: /DOMESIM 20 mg/ })).toBeVisible();
  await page.getByLabel("Tìm tên thuốc").fill("");
  await page.getByLabel("Có hoạt chất thiếu mã DDInter").click();
  await expect(page.getByRole("link", { name: /Thiếu mã DDInter/ }).first()).toBeVisible();
});

test("other roles cannot open the review", { tag: ["@UC-14", "@F-14.3", "@real-api"] }, async ({ browser }) => {
  const page = await staff(browser, "hcp");
  await page.goto("/reviewer/queue");
  await expect(page).toHaveURL("/hcp");
  await call(page, "GET", "/api/v1/reference-review/summary", undefined, 403);
});

// UC-16 Report Technical Issue
async function reporting(browser: Browser) {
  const result = await patient(browser);
  await result.page.goto("/dashboard");
  await result.page.getByRole("link", { name: "Hỗ trợ kỹ thuật" }).click();
  await result.page.getByRole("link", { name: "Báo sự cố" }).click();
  return result;
}
async function describe(page: Page, subject: string, text: string) {
  await page.getByLabel("Vấn đề").fill(subject);
  await page.getByLabel("Bạn đã làm gì và thấy gì?").fill(text);
  await page.getByRole("button", { name: "Xem lại" }).click();
}

test("an issue is reviewed, sent and receives a ticket number", { tag: ["@UC-16", "@F-16.0", "@real-api"] }, async ({ browser }) => {
  const { page } = await reporting(browser);
  await describe(page, "Không mở được lịch", "Chọn ngày thì trang trắng");
  await expect(page.getByRole("main")).toContainText("Trang: /dashboard");
  await page.getByRole("button", { name: "Gửi yêu cầu" }).click();
  await expect(page.getByRole("status")).toContainText(/Đã gửi yêu cầu SUP-/);
  await page.goto("/support");
  await expect(page.getByRole("link", { name: /Không mở được lịch/ })).toBeVisible();
});

test("a report without a description cannot be sent", { tag: ["@UC-16", "@F-16.1", "@real-api"] }, async ({ browser }) => {
  const { page } = await reporting(browser);
  await describe(page, "Lỗi trang", "   ");
  await expect(page.getByRole("button", { name: "Gửi yêu cầu" })).toHaveCount(0);
  expect((await page.request.post("/api/v1/support/tickets", { data: { subject: "Lỗi trang", description: "  " } })).status()).toBe(422);
});

test("record ids are left out of the reported page", { tag: ["@UC-16", "@F-16.2", "@real-api"] }, async ({ browser }) => {
  const page = await staff(browser, "hcp");
  await page.goto("/hcp/patients/0a1b2c3d-1111-4222-8333-444455556666/summary");
  await page.getByRole("link", { name: "Hỗ trợ kỹ thuật" }).click();
  await page.getByRole("link", { name: "Báo sự cố" }).click();
  await describe(page, unique("Lỗi hồ sơ"), "Không tải được");
  await page.getByRole("button", { name: "Gửi yêu cầu" }).click();
  await expect(page.getByRole("status")).toContainText("Đã gửi yêu cầu");
  await expect(page.getByRole("main")).toContainText("/hcp/patients/…/summary");
  await expect(page.getByRole("main")).not.toContainText("0a1b2c3d");
});

test("cancelling a report creates no ticket", { tag: ["@UC-16", "@F-16.3", "@real-api"] }, async ({ browser }) => {
  const { page } = await reporting(browser);
  await page.getByLabel("Vấn đề").fill("Không gửi nữa");
  await page.getByRole("link", { name: "Hủy", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Bạn chưa gửi yêu cầu nào" })).toBeVisible();
  expect(await call(page, "GET", "/api/v1/support/tickets")).toEqual([]);
});

test("the browser details are sent only when the reporter keeps them", { tag: ["@UC-16", "@F-16.2", "@real-api"] }, async ({ browser }) => {
  const { page } = await reporting(browser);
  await page.getByLabel("Gửi kèm thông tin trình duyệt").uncheck();
  await describe(page, "Lỗi phông chữ", "Chữ bị vỡ");
  await page.getByRole("button", { name: "Gửi yêu cầu" }).click();
  await expect(page.getByRole("status")).toContainText("Đã gửi yêu cầu");
  await expect(page.getByRole("main")).not.toContainText("Trình duyệt:");
});

// UC-17 Handle Technical Support Request
/** A patient's ticket, assigned to Đỗ Văn Khoa by the administrator unless told otherwise. */
async function ticket(browser: Browser, assigned = true) {
  const { page } = await patient(browser), subject = unique("Sự cố");
  const row = await call(page, "POST", "/api/v1/support/tickets", { subject, description: "Trang trắng" }, 201);
  const admin = await staff(browser, "admin");
  if (assigned) {
    const { staff: people } = await call(admin, "GET", "/api/v1/support/assignments");
    const khoa = people.find((person: { full_name: string }) => person.full_name === "Đỗ Văn Khoa");
    await call(admin, "PUT", `/api/v1/support/tickets/${row.id}/assignee`, { staff_id: khoa.id });
  }
  const support = await staff(browser, "support");
  return { page, admin, support, subject, row };
}
async function reply(page: Page, id: string, text: string, status: string) {
  await page.goto(`/staff/tickets/${id}`);
  await page.getByLabel(/^Trả lời/).fill(text);
  await page.getByLabel("Trạng thái sau khi trả lời").selectOption(status);
  await page.getByRole("button", { name: "Gửi trả lời" }).click();
  await expect(page.getByRole("list", { name: "Trao đổi" })).toContainText(text);
}

test("the administrator assigns a ticket and support finds it in the queue", { tag: ["@UC-17", "@F-17.0", "@real-api"] }, async ({ browser }) => {
  const { admin, support, subject, row } = await ticket(browser, false);
  await support.goto("/staff/tickets");
  await expect(support.getByRole("link", { name: new RegExp(subject) })).toHaveCount(0);
  await admin.goto("/admin/tickets");
  await admin.getByLabel(`Người xử lý ${row.code}`).selectOption({ label: "Đỗ Văn Khoa" });
  await admin.getByRole("button", { name: `Giao ${row.code}` }).click();
  await expect(admin.getByRole("status")).toHaveText(`Đã giao ${row.code} cho Đỗ Văn Khoa.`);
  await support.reload();
  await expect(support.getByRole("link", { name: new RegExp(subject) })).toBeVisible();
});

test("a resolved ticket is closed by the requester", { tag: ["@UC-17", "@F-17.0", "@real-api"] }, async ({ browser }) => {
  const { page, support, row } = await ticket(browser);
  await reply(support, row.id, "Đã sửa, bạn thử lại nhé", "RESOLVED");
  await page.goto(`/support/${row.id}`);
  await expect(page.getByRole("main")).toContainText("Đã sửa, bạn thử lại nhé");
  await page.getByRole("button", { name: "Đóng yêu cầu" }).click();
  await expect(page.getByRole("main")).toContainText("Yêu cầu đã đóng.");
});

test("support asks for details and the requester answers in the ticket", { tag: ["@UC-17", "@F-17.1", "@real-api"] }, async ({ browser }) => {
  const { page, support, row } = await ticket(browser);
  await reply(support, row.id, "Bạn dùng trình duyệt nào?", "AWAITING_USER");
  await page.goto("/support");
  await expect(page.getByRole("link", { name: new RegExp(row.code) })).toContainText("Chờ bạn trả lời");
  await page.getByRole("link", { name: new RegExp(row.code) }).click();
  await page.getByLabel("Trả lời").fill("Tôi dùng Chrome");
  await page.getByRole("button", { name: "Gửi trả lời" }).click();
  await expect(page.getByRole("list", { name: "Trao đổi" })).toContainText("Tôi dùng Chrome");
  await support.reload();
  await expect(support.getByRole("list", { name: "Trao đổi" })).toContainText("Tôi dùng Chrome");
});

test("a requester whose problem remains reopens the work with an answer", { tag: ["@UC-17", "@F-17.2", "@real-api"] }, async ({ browser }) => {
  const { page, support, row, subject } = await ticket(browser);
  await reply(support, row.id, "Đã sửa", "RESOLVED");
  await page.goto(`/support/${row.id}`);
  await page.getByLabel("Trả lời").fill("Vẫn còn lỗi");
  await page.getByRole("button", { name: "Gửi trả lời" }).click();
  await expect(page.getByRole("main")).toContainText("Đang xử lý");
  await support.goto("/staff/tickets");
  await expect(support.getByRole("link", { name: new RegExp(subject) })).toContainText("Đang xử lý");
});

test("tickets of other people stay closed", { tag: ["@UC-17", "@F-17.4", "@real-api"] }, async ({ browser }) => {
  const { support, row } = await ticket(browser, false), { page: stranger } = await patient(browser);
  for (const page of [support, stranger])
    expect([403, 404]).toContain((await page.request.get(`/api/v1/support/tickets/${row.id}`)).status());
  await stranger.goto(`/support/${row.id}`);
  await expect(stranger.getByRole("button", { name: "Thử lại" })).toBeVisible();
  await expect(stranger.getByLabel("Trả lời")).toHaveCount(0);
});
