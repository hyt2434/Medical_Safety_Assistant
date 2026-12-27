import { tc, expect, actual, shot, as, newPerson, ok, refused, reads, type Person } from "./pa5.helpers";
import { randomUUID } from "node:crypto";
import type { Browser } from "@playwright/test";

// UC-14 Review Medication Reference Data, UC-16 Report Technical Issue, UC-17 Handle Technical Support Request
/* eslint-disable @typescript-eslint/no-explicit-any */
type Json = any;
/** A record without a decision, so that every run starts from the same state. */
async function record(p: Person, skip = 0): Promise<Json> {
  const body = await ok(p.api.get("/api/v1/reference-review/records", { params: { status: "UNREVIEWED", page: "2" } })); const rows = body.records ?? body.items; return rows[skip];
}
const idOf = (row: Json) => encodeURIComponent(row.id ?? row.medication_id ?? row.source_medication_id);
const detail = (p: Person, id: string) => ok(p.api.get(`/api/v1/reference-review/records/${id}`));
async function openRecord(p: Person, skip: number) { const id = idOf(await record(p, skip)); await p.page.goto(`/reviewer/records/${id}`); await expect(p.page.getByLabel("Lý do")).toBeVisible(); return id; }

tc("TC14-01", async ({ browser }) => {
  const p = await as(browser, "reviewer"); const { page } = p; const id = await openRecord(p, 0); await page.getByRole("radio", { name: "Đúng nguồn" }).check(); await page.getByLabel("Lý do").fill("Khớp số đăng ký"); await page.getByRole("button", { name: "Lưu quyết định" }).click();
  await expect(page.getByText("Đã lưu quyết định.")).toBeVisible(); await shot(page, "decision-saved", true); expect((await detail(p, id)).subject.decision).toBe("ACCEPT"); await page.goto("/reviewer/history"); await expect(page.locator(".review-decisions li").first()).toContainText("Đúng nguồn"); await shot(page, "decision-history", true);
  actual("The decision \"Đúng nguồn\" was stored with its reason and is the first entry of the decision history.");
});
tc("TC14-02", async ({ browser }) => {
  const p = await as(browser, "reviewer"); const { page } = p; const id = await openRecord(p, 1); const before = await detail(p, id); await page.getByRole("radio", { name: "Cần sửa", exact: true }).check(); await page.getByLabel("Lý do").fill("Đề nghị sửa dạng bào chế"); await page.getByRole("button", { name: "Lưu quyết định" }).click();
  await expect(page.getByText("Đã lưu quyết định.")).toBeVisible(); await shot(page, "correction", true); const after = await detail(p, id); expect(after.subject.decision).toBe("PROPOSE_CORRECTION"); expect(after.brand_name).toBe(before.brand_name); expect(after.components.length).toBe(before.components.length);
  actual("The correction was stored as a proposal (\"Cần sửa\"); the source record itself was not changed.");
});
tc("TC14-03", async ({ browser }) => {
  const p = await as(browser, "reviewer"); const { page } = p; const id = await openRecord(p, 2); const row = await detail(p, id); await page.getByRole("radio", { name: "Không dùng" }).check(); await page.getByRole("button", { name: "Lưu quyết định" }).click(); await expect(page.getByText("Đã lưu quyết định.")).toHaveCount(0); await shot(page, "reason-required", true);
  await refused(p.api.post(`/api/v1/reference-review/records/${id}/decisions`, { data: { subject_type: row.subject.type, subject_id: row.subject.id, decision: "REJECT", reason: "   ", dataset_build: row.dataset_build, seen_decision_id: row.subject.decision_id } }), 422);
  expect((await detail(p, id)).subject.decision).toBeNull(); actual("The form asked for the reason; the API returned 422 for a blank reason; no decision was stored.");
});
tc("TC14-04", async ({ browser }) => {
  for (const role of ["patient", "hcp"] as const) { const p = await as(browser, role); await refused(p.api.get("/api/v1/reference-review/records"), 403); if (role === "patient") { await p.page.goto("/reviewer/queue"); await expect(p.page.getByLabel("Tìm tên thuốc")).toHaveCount(0); await shot(p.page, "patient-denied"); } }
  actual("The records returned 403 for patient and HCP; the page did not open for the patient.");
});
tc("TC14-05", async ({ browser }) => {
  const p = await as(browser, "reviewer"), second = await as(browser, "reviewer"); const { page } = p; const id = await openRecord(p, 3); const row = await detail(second, id);
  await ok(second.api.post(`/api/v1/reference-review/records/${id}/decisions`, { data: { subject_type: row.subject.type, subject_id: row.subject.id, decision: "REJECT", reason: "Phiên thứ hai", dataset_build: row.dataset_build, seen_decision_id: row.subject.decision_id } }), 201);
  await page.getByRole("radio", { name: "Đúng nguồn" }).check(); await page.getByLabel("Lý do").fill("Phiên thứ nhất"); await page.getByRole("button", { name: "Lưu quyết định" }).click(); await expect(page.getByText(/Bản ghi vừa thay đổi, quyết định chưa được lưu/)).toBeVisible(); await shot(page, "changed-meanwhile", true);
  expect((await detail(p, id)).subject.decision).toBe("REJECT"); actual("The save was refused with \"Bản ghi vừa thay đổi, quyết định chưa được lưu\"; the decision of the other session was kept.");
});
tc("TC14-06", async ({ browser }) => {
  const { page } = await as(browser, "reviewer"); await page.goto("/reviewer/queue"); const search = page.getByLabel("Tìm tên thuốc"); await search.fill("Panadol"); await expect(page.locator('a[href^="/reviewer/records/"]').first()).toContainText(/panadol/i); await shot(page, "search", true); const found = await page.locator('a[href^="/reviewer/records/"]').count();
  await search.fill(""); const filtered = page.waitForResponse((r) => r.url().includes("/reference-review/records?") && /missing|unmapped|true/.test(r.url())); await page.getByRole("checkbox", { name: /thiếu mã DDInter/ }).click(); expect((await filtered).status()).toBe(200); await expect(page.locator('a[href^="/reviewer/records/"]').first()).toBeVisible();
  await page.getByRole("checkbox", { name: /thiếu mã DDInter/ }).click(); await expect(page.getByRole("checkbox", { name: /thiếu mã DDInter/ })).not.toBeChecked(); await search.fill("khôngcóthuốcnày"); await expect(page.locator('a[href^="/reviewer/records/"]')).toHaveCount(0); await shot(page, "no-match", true); actual(`"Panadol" matched ${found} records on the first page; the DDInter filter worked; an unknown name gave an explained empty result.`);
});

// ---------- UC-16 ----------
const SUBJECT = "Không mở được lịch", TEXT = "Tôi bấm vào lịch nhưng trang không hiện gì.";
const fill = async (p: Person, subject = SUBJECT) => { await p.page.getByLabel("Vấn đề").fill(subject); await p.page.getByLabel("Bạn đã làm gì và thấy gì?").fill(TEXT); };
const review = (p: Person) => p.page.getByRole("button", { name: "Xem lại", exact: true });
const tickets = async (p: Person): Promise<Json[]> => { const body = await ok(p.api.get("/api/v1/support/tickets")); return body.tickets ?? body.items ?? body; };
const report = (p: Person, subject = SUBJECT) => ok(p.api.post("/api/v1/support/tickets", { data: { subject, description: TEXT } }), 201);
tc("TC16-01", async ({ browser }) => {
  const p = await newPerson(browser); await p.page.goto("/support/new"); await fill(p); await shot(p.page, "form"); await review(p).click(); await shot(p.page, "review"); await p.page.getByRole("button", { name: "Gửi yêu cầu", exact: true }).click(); const status = p.page.getByText(/Đã gửi yêu cầu SUP-/); await expect(status).toBeVisible(); await shot(p.page, "ticket", true);
  expect((await tickets(p))[0].status).toBe("OPEN"); actual(`"${reads(await status.textContent())}" was shown; the ticket is OPEN.`);
});
tc("TC16-02", async ({ browser }) => {
  const p = await newPerson(browser); await p.page.goto("/support/new"); await review(p).click(); await expect(p.page.getByRole("button", { name: "Gửi yêu cầu", exact: true })).toHaveCount(0); await shot(p.page, "required"); await refused(p.api.post("/api/v1/support/tickets", { data: { subject: "  ", description: "  " } }), 422);
  expect(await tickets(p)).toHaveLength(0); actual("The review step did not open; blanks returned 422; no ticket was stored.");
});
tc("TC16-03", async ({ browser }) => {
  const p = await newPerson(browser); const ticket = await report(p); await p.page.goto(`/support/${ticket.id}`); await p.page.locator(".footer-links, nav[aria-label='Trợ giúp']").getByRole("link", { name: "Hỗ trợ kỹ thuật" }).click();
  await p.page.getByRole("link", { name: "Báo sự cố" }).click(); await fill(p); await review(p).click(); await shot(p.page, "review-step"); const main = reads(await p.page.locator("main").innerText());
  expect(main).toContain("Trang: /support/…"); expect(main).not.toContain(ticket.id); await p.page.getByRole("button", { name: "Gửi yêu cầu", exact: true }).click(); await expect(p.page.getByText(/Đã gửi yêu cầu SUP-/)).toBeVisible();
  const second = (await tickets(p)).find((t) => t.id !== ticket.id); expect(JSON.stringify(await ok(p.api.get(`/api/v1/support/tickets/${second.id}`)))).not.toContain(ticket.id); actual("The page address was sent as \"Trang: /support/…\"; the identifier appears neither in the review step nor in the stored ticket.");
});
tc("TC16-04", async ({ browser }) => {
  const p = await newPerson(browser); await p.page.goto("/support/new"); await fill(p); await review(p).click(); await expect(p.page.getByRole("button", { name: "Gửi yêu cầu", exact: true })).toBeVisible(); await p.page.goto("/support"); expect(await tickets(p)).toHaveLength(0); await shot(p.page, "no-ticket"); actual("No ticket was stored after leaving the review step.");
});
tc("TC16-05", async ({ browser }) => {
  const p = await newPerson(browser); const ticket = await report(p); const { signIn } = await import("./pa5.helpers"); const again = await signIn(browser, p.email, p.password); await again.page.goto("/support"); await expect(again.page.locator("main")).toContainText(SUBJECT); await expect(again.page.locator("main")).toContainText(ticket.code); await shot(again.page, "ticket-list");
  actual(`${ticket.code} was listed in a second browser session.`);
});
tc("TC16-06", async ({ browser }) => {
  const p = await newPerson(browser); await report(p, "a".repeat(150)); await refused(p.api.post("/api/v1/support/tickets", { data: { subject: "a".repeat(151), description: TEXT } }), 422); expect(await tickets(p)).toHaveLength(1); actual("150 characters returned 201; 151 characters returned 422; one ticket is stored.");
});

// ---------- UC-17 ----------
async function assigned(browser: Browser) {
  const p = await newPerson(browser), staff = await as(browser, "support"), admin = await as(browser, "admin"); const ticket = await report(p, `${SUBJECT} ${randomUUID().slice(0, 4)}`);
  await ok(admin.api.put(`/api/v1/support/tickets/${ticket.id}/assignee`, { data: { staff_id: staff.id } })); return { p, staff, ticket };
}
const answer = async (staff: Person, id: string, text: string, status: string) => { await staff.page.goto(`/staff/tickets/${id}`); await staff.page.getByRole("textbox", { name: /^Trả lời/ }).fill(text); await staff.page.getByLabel("Trạng thái sau khi trả lời").selectOption(status); await staff.page.getByRole("button", { name: "Gửi trả lời" }).click(); await expect(staff.page.getByRole("list", { name: "Trao đổi" })).toContainText(text); };
const status = async (p: Person, id: string) => { const body = await ok(p.api.get(`/api/v1/support/tickets/${id}`)); return (body.ticket ?? body).status; };
tc("TC17-01", async ({ browser }) => {
  const { p, staff, ticket } = await assigned(browser); await staff.page.goto("/staff/tickets"); await expect(staff.page.locator("main")).toContainText(ticket.code); await shot(staff.page, "queue", true); await answer(staff, ticket.id, "Đã sửa, mời bạn mở lại lịch.", "RESOLVED"); await shot(staff.page, "resolved", true); expect(await status(p, ticket.id)).toBe("RESOLVED");
  await p.page.goto(`/support/${ticket.id}`); await expect(p.page.getByText("Đã sửa, mời bạn mở lại lịch.")).toBeVisible(); await shot(p.page, "requester-view", true); actual("The reply was stored, the status became RESOLVED and the requester sees both.");
});
tc("TC17-02", async ({ browser }) => {
  const { p, staff, ticket } = await assigned(browser); await answer(staff, ticket.id, "Bạn dùng trình duyệt nào?", "AWAITING_USER"); expect(await status(p, ticket.id)).toBe("AWAITING_USER"); await p.page.goto(`/support/${ticket.id}`); await p.page.getByRole("textbox", { name: /^Trả lời/ }).fill("Tôi dùng Edge."); await p.page.getByRole("button", { name: "Gửi trả lời" }).click();
  await expect(p.page.getByRole("list", { name: "Trao đổi" })).toContainText("Tôi dùng Edge."); expect(await status(p, ticket.id)).toBe("IN_PROGRESS"); await shot(p.page, "answered", true); actual("AWAITING_USER after the question; IN_PROGRESS after the requester answered.");
});
tc("TC17-03", async ({ browser }) => {
  const { p, staff, ticket } = await assigned(browser); await answer(staff, ticket.id, "Chúng tôi đang kiểm tra.", "IN_PROGRESS"); expect(await status(p, ticket.id)).toBe("IN_PROGRESS"); await shot(staff.page, "in-progress", true); actual("The reply was stored and the ticket stayed IN_PROGRESS.");
});
tc("TC17-04", async ({ browser }) => {
  const staff = await as(browser, "support"); const paths = ["/api/v1/profile", "/api/v1/history", "/api/v1/reminders/schedules", "/api/v1/cabinet", "/api/v1/summaries", "/api/v1/hcp/cases"]; for (const path of paths) await refused(staff.api.get(path), 403); actual(`${paths.length} patient and clinical endpoints returned 403 for support staff.`);
});
tc("TC17-05", async ({ browser }) => {
  const p = await newPerson(browser); await refused(p.api.get("/api/v1/support/queue"), 403); await p.page.goto("/staff/tickets"); await expect(p.page.getByLabel("Tìm yêu cầu")).toHaveCount(0); await shot(p.page, "denied"); actual("The queue returned 403 and the page did not open for the patient.");
});
tc("TC17-06", async ({ browser }) => {
  const p = await newPerson(browser), admin = await as(browser, "admin"); const ticket = await report(p, `${SUBJECT} ${randomUUID().slice(0, 4)}`); await admin.page.goto("/admin/tickets"); const person = admin.page.getByLabel(`Người xử lý ${ticket.code}`); await expect(person).toBeVisible(); const staff = await as(browser, "support"); await person.selectOption(staff.id);
  await admin.page.getByRole("button", { name: `Giao ${ticket.code}` }).click(); await expect.poll(async () => JSON.stringify(await ok(staff.api.get("/api/v1/support/queue"))).includes(ticket.code)).toBe(true); await shot(admin.page, "assigned", true); await expect(admin.page.locator("main")).not.toContainText(TEXT);
  await refused(admin.api.get(`/api/v1/support/tickets/${ticket.id}`), 403, 404); actual("The ticket was assigned to the support member; the administrator page does not show the conversation and the API refuses it.");
});
tc("TC17-07", async ({ browser }) => {
  const { p, staff, ticket } = await assigned(browser); const reply = (text: string) => staff.api.post(`/api/v1/support/tickets/${ticket.id}/messages`, { data: { text, status: "IN_PROGRESS" } });
  for (const text of ["   ", "a".repeat(4001)]) await refused(reply(text), 422); await ok(reply("b"), 201); await ok(reply("c".repeat(4000)), 201);
  await p.page.goto(`/support/${ticket.id}`); const list = p.page.getByRole("list", { name: "Trao đổi" }); await expect(list).toContainText("c".repeat(4000)); await expect(list).not.toContainText("a".repeat(4001));
  await shot(p.page, "long-reply"); actual("A blank reply and 4001 characters returned 422; replies with 1 and 4000 characters returned 201 and are shown to the requester.");
});
