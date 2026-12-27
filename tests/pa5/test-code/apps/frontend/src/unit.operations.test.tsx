// @vitest-environment jsdom
import { cleanup, fireEvent } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { browser, button, fixture, Http, http, open, openWorkflow, screen, text, waitFor, within } from "../tests/unit/kit";

beforeEach(browser);
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals(); });
const see = (value: string | RegExp) => waitFor(() => { if (typeof value === "string") expect(text()).toContain(value); else expect(text()).toMatch(value); });
void [fireEvent, fixture, Http, http, openWorkflow, within, button];
describe("UC-14 reference data review", () => {
  it("searches and filters records", async () => {
    const { api, user } = await open("/reviewer/queue", "reviewer"); await see("Panadol Extra");
    await user.type(screen.getByLabelText("Tìm tên thuốc"), "Panadol"); await user.selectOptions(screen.getByLabelText("Trạng thái"), "ALL"); await user.click(screen.getByLabelText("Có hoạt chất thiếu mã DDInter"));
    await waitFor(() => { const last = new URL(api.calls.filter(call => call.path.endsWith("/records")).at(-1)!.url, "http://x").searchParams; expect(last.get("q")).toBe("Panadol"); expect(last.get("unmapped")).toBe("true"); expect(last.get("status")).toBeNull(); });
    api.set("GET /api/v1/reference-review/records", { total: 0, page: 1, page_size: 20, records: [] }); await user.selectOptions(screen.getByLabelText("Trạng thái"), "REJECT"); await see("Không có thuốc phù hợp");
  });
  it.each([["Đúng nguồn", "ACCEPT"], ["Cần sửa", "PROPOSE_CORRECTION"], ["Không dùng", "REJECT"]])("stores the decision %s with its reason", async (label, decision) => {
    const { api, user } = await open("/reviewer/records/r1", "reviewer", { "POST /api/v1/reference-review/records/:id/decisions": fixture("review:record") });
    await user.selectOptions(await screen.findByLabelText("Phần được rà soát"), "1"); await user.click(screen.getByLabelText(label)); await user.type(screen.getByLabelText("Lý do"), " Khớp nhãn "); await user.click(screen.getByRole("button", { name: "Lưu quyết định" })); await see("Đã lưu quyết định.");
    expect(api.sent("POST", "/decisions")[0].body).toMatchObject({ decision, reason: "Khớp nhãn", subject_type: "COMPONENT", seen_decision_id: null });
  });
  it.each([[409, "Bản ghi vừa thay đổi"], [500, "Chưa lưu được quyết định"]])("explains a refused decision %i", async (status, message) => {
    const { user } = await open("/reviewer/records/r1", "reviewer", { "POST /api/v1/reference-review/records/:id/decisions": http(status, "x") });
    await user.click(await screen.findByLabelText("Đúng nguồn")); await user.type(screen.getByLabelText("Lý do"), "x"); await user.click(screen.getByRole("button", { name: "Lưu quyết định" })); await see(message);
  });
  it("shows decisions of every kind, pages and an empty history", async () => {
    const decisions = [{ id: "d1", subject_type: "COMPONENT", source_record_id: "c", decision: "NEEDS_REVIEW", reason: "Thiếu nguồn", decided_at: "2026-12-20T01:00:00Z", reviewer: null, current_build: false, brand_name: "Loral", medication_id: "m1", ingredient: "Loratadine" }, { id: "d2", subject_type: "MEDICATION", source_record_id: "PC_x", decision: "ACCEPT", reason: "Ok", decided_at: "2026-12-20T01:00:00Z", reviewer: "Huy", current_build: true, medication_id: null }];
    const { api, user } = await open("/reviewer/history", "reviewer", { "GET /api/v1/reference-review/history": { total: 45, page: 1, page_size: 20, decisions } }); await see("Hoạt chất Loratadine: Thiếu nguồn"); await see("bản dữ liệu cũ"); await see("PC_x");
    await user.click(await button("Trang sau")); await waitFor(() => expect(api.calls.at(-1)!.url).toContain("page=2")); cleanup();
    await open("/reviewer/history", "reviewer", { "GET /api/v1/reference-review/history": { total: 0, page: 1, page_size: 20, decisions: [] } }); await see("Chưa có quyết định nào"); cleanup();
    await open("/reviewer/records/none", "reviewer", { "GET /api/v1/reference-review/records/:id": http(404, "Không tìm thấy bản ghi") }); await see("Không tìm thấy bản ghi");
  });
  it("searches the reference database and retries", async () => {
    const { api, user } = await open("/reviewer/sources", "reviewer", { "GET /api/reference/medications": http(500, "Lỗi danh mục") }); await see("Lỗi danh mục"); api.set("GET /api/reference/medications", fixture("catalog")); await user.click(await button("Thử lại")); await see("Panadol Extra");
    await user.type(screen.getByLabelText("Tìm tên thuốc"), "x"); api.set("GET /api/reference/medications", { ...fixture("catalog"), medications: [] }); await see("Không tìm thấy thuốc phù hợp");
  });
});

describe("UC-16/17 technical support", () => {
  it("reports an issue after a check of what is sent", async () => {
    const { api, user } = await open({ pathname: "/support/new", state: { from: "/hcp/case/11111111-1111-4111-8111-111111111111" } }, "patient", { "POST /api/v1/support/tickets": { ...fixture("tickets")[0], id: "t9" }, "GET /api/v1/support/tickets/:id": { ...fixture("ticket"), status: "OPEN" } });
    await user.type(await screen.findByLabelText("Vấn đề"), "Không mở được lịch"); await user.type(screen.getByLabelText(/Bạn đã làm gì/), "Trang trắng."); await user.click(await button("Xem lại")); await see("Trang: /hcp/case/…");
    await user.click(await button("Sửa lại")); await user.click(screen.getByLabelText("Gửi kèm thông tin trình duyệt")); await user.click(await button("Xem lại")); await user.click(await button("Gửi yêu cầu")); await see("Đã gửi yêu cầu");
    expect(api.sent("POST", "/api/v1/support/tickets")[0].body).toEqual({ subject: "Không mở được lịch", description: "Trang trắng." });
  });
  it("keeps the report when sending fails", async () => {
    const { user } = await open("/support/new", "patient", { "POST /api/v1/support/tickets": http(429, "Bạn đã gửi quá nhiều yêu cầu") }); await user.type(await screen.findByLabelText("Vấn đề"), "x"); await user.type(screen.getByLabelText(/Bạn đã làm gì/), "y"); await user.click(await button("Xem lại")); await user.click(await button("Gửi yêu cầu")); await see("quá nhiều yêu cầu");
  });
  it("answers and closes a ticket as its owner", async () => {
    const { api, user } = await open("/support/t1", "patient", { "POST /api/v1/support/tickets/:id/messages": fixture("ticket"), "POST /api/v1/support/tickets/:id/close": { ...fixture("ticket"), status: "CLOSED" } });
    await user.type(await screen.findByLabelText("Trả lời"), "Chrome 143"); await user.click(await button("Gửi trả lời")); await waitFor(() => expect(api.sent("POST", "/messages")[0].body).toEqual({ text: "Chrome 143" })); await user.click(await button("Đóng yêu cầu")); await see("Yêu cầu đã đóng.");
  });
  it.each(["IN_PROGRESS", "AWAITING_USER", "RESOLVED"])("answers as staff with the status %s", async status => {
    const { api, user } = await open("/staff/tickets/t1", "support", { "POST /api/v1/support/tickets/:id/messages": { ...fixture("ticket:staff"), status } });
    await user.type(await screen.findByLabelText(/^Trả lời/), "Đã xử lý"); await user.selectOptions(screen.getByLabelText("Trạng thái sau khi trả lời"), status); await user.click(await button("Gửi trả lời")); await waitFor(() => expect(api.sent("POST", "/messages")[0].body).toEqual({ text: "Đã xử lý", status }));
  });
  it("shows a refused answer and an unknown ticket", async () => {
    const { user } = await open("/support/t1", "patient", { "POST /api/v1/support/tickets/:id/messages": http(409, "Yêu cầu đã đóng trước đó") }); await user.type(await screen.findByLabelText("Trả lời"), "x"); await user.click(await button("Gửi trả lời")); await see("Yêu cầu đã đóng trước đó"); cleanup();
    await open("/support/none", "patient", { "GET /api/v1/support/tickets/:id": http(404, "Không tìm thấy yêu cầu") }); await see("Không tìm thấy yêu cầu"); cleanup();
    await open("/support", "patient", { "GET /api/v1/support/tickets": [] }); await see("Bạn chưa gửi yêu cầu nào");
  });
  it("searches and filters the queue of a staff member", async () => {
    const { user } = await open("/staff/tickets", "support"); await user.selectOptions(await screen.findByLabelText("Trạng thái"), "ALL"); await user.type(screen.getByLabelText("Tìm yêu cầu"), "SUP-0BAE"); expect(document.querySelectorAll(".overview-row")).toHaveLength(1); await user.type(screen.getByLabelText("Tìm yêu cầu"), "zzz"); await see("Không có yêu cầu nào"); cleanup();
    await open("/staff", "support", { "GET /api/v1/support/queue": [] }); await see("Không có yêu cầu đang chờ xử lý."); cleanup(); await open("/staff", "support", { "GET /api/v1/support/queue": http(500, "Lỗi hàng đợi") }); await see("Lỗi hàng đợi");
  });
  it("assigns a ticket and reports a refusal", async () => {
    const { tickets, staff } = fixture("assignments"); const waiting = tickets.find((t: { assignee_id: string | null; status: string }) => !t.assignee_id && t.status !== "CLOSED");
    const { api, user } = await open("/admin/tickets", "admin", { "PUT /api/v1/support/tickets/:id/assignee": http(409, "Nhân viên không còn hoạt động") });
    await user.selectOptions(await screen.findByLabelText("Người xử lý " + waiting.code), staff[0].id); await user.click(await button("Giao " + waiting.code)); await see("Nhân viên không còn hoạt động");
    api.set("PUT /api/v1/support/tickets/:id/assignee", { ...waiting, assignee_id: staff[0].id, assignee: staff[0].full_name }); await user.selectOptions(screen.getByLabelText("Hiển thị"), "ALL"); await user.selectOptions(await screen.findByLabelText("Người xử lý " + waiting.code), staff[0].id); await user.click(await button("Giao " + waiting.code)); await see(`Đã giao cho ${staff[0].full_name}.`);
    await user.selectOptions(screen.getByLabelText("Hiển thị"), "ACTIVE"); cleanup(); await open("/admin/tickets", "admin", { "GET /api/v1/support/assignments": { tickets: [{ ...waiting, assignee_id: "gone", assignee: "Người cũ" }], staff: [] } }); await see("Chưa có nhân viên hỗ trợ nào đang hoạt động.");
  });
});

describe("Public pages", () => {
  it("walks through the preview on the landing page", async () => {
    const { user } = await open("/", ""); await user.click(await button("Tiếp theo →")); await user.click(await button("Tiếp theo →")); await user.click(await button("← Trước")); await user.click(await button("← Trước")); await user.click(await button(/Xác nhận từng chi tiết/));
    fireEvent.change(document.querySelector('input[type="file"]') || document.body, { target: { files: [new File(["x"], "toa.png", { type: "image/png" })] } });
    window.dispatchEvent(new Event("scroll")); await user.click(await button("Ẩn trợ lý nổi")); expect(screen.queryByRole("button", { name: "Ẩn trợ lý nổi" })).toBeNull();
  });
});
