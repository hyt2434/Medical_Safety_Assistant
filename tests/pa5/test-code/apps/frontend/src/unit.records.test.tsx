// @vitest-environment jsdom
import { cleanup, fireEvent } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { browser, button, fixture, Http, http, open, openWorkflow, screen, text, waitFor, within } from "../tests/unit/kit";

beforeEach(browser);
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals(); });
const see = (value: string | RegExp) => waitFor(() => { if (typeof value === "string") expect(text()).toContain(value); else expect(text()).toMatch(value); });
void [fireEvent, fixture, Http, http, openWorkflow, within, button];
const id = "11111111-1111-4111-8111-111111111111";

describe("UC-10 history", () => {
  it("filters by kind, name and date", async () => {
    const { api, user } = await open("/medication-history");
    await user.click(await button("Kết quả kiểm tra"));
    await user.type(screen.getByLabelText("Tên thuốc"), "Hatacil");
    fireEvent.change(screen.getByLabelText("Từ ngày"), { target: { value: "2026-12-01" } }); fireEvent.change(screen.getByLabelText("Đến ngày"), { target: { value: "2026-12-31" } });
    await user.click(screen.getByRole("button", { name: "Lọc" }));
    await waitFor(() => { const query = new URL(api.calls.filter(call => call.path === "/api/v1/history").at(-1)!.url, "http://x").searchParams;
      expect(Object.fromEntries(query)).toEqual({ kind: "ASSESSMENT", q: "Hatacil", start: "2026-12-01", end: "2026-12-31", page: "1" }); });
  });
  it("opens a stored check with its findings, coverage and expert answer", async () => {
    const { user } = await open("/medication-history");
    await user.click(await button("Xem kiểm tra an toàn: DOMESIM 20 mg, Hatacil 500"));
    const dialog = within(await screen.findByRole("dialog"));
    await dialog.findByText("Phạm vi kiểm tra"); expect(dialog.getAllByText("Nghiêm trọng").length).toBeGreaterThan(0);
  });
  it("opens the versions of one medicine and closes them", async () => {
    const { user } = await open("/medication-history");
    await user.click(await button("Xem xác nhận thuốc: Hatacil 500")); await see("Bản hiện tại");
    fireEvent(screen.getByRole("dialog"), new Event("cancel", { cancelable: true }));
  });
  it("opens the result a link points to and explains one that is not available", async () => {
    await open({ pathname: "/medication-history", search: "?assessment=" + id } as never, "patient", { "GET /api/v1/history/assessments/:id": http(404) });
    await see("Không mở được mục này");
  });
  it("shows an outdated check without findings or answer", async () => {
    const detail = { ...fixture("history:assessment"), outdated: true, findings: [], reviews: [] };
    detail.checks.ddi.execution = "FAILED";
    await open({ pathname: "/medication-history", search: "?assessment=" + id } as never, "patient", { "GET /api/v1/history/assessments/:id": detail });
    await see("không còn khớp với danh sách thuốc hiện tại"); await see("Điều này không có nghĩa là an toàn"); await see("Chưa gửi bác sĩ xem."); await see("Lỗi khi kiểm tra");
  });
  it("turns pages, clears filters and tells an empty history from an empty filter", async () => {
    const page = { ...fixture("history"), total: 60 };
    const { api, user } = await open("/medication-history", "patient", { "GET /api/v1/history": page });
    await user.click(await button("Trang sau")); await see(/Trang 2\//); await user.click(await button("Trang trước")); await see(/Trang 1\//);
    api.set("GET /api/v1/history", fixture("empty:history"));
    await user.click(await button("Thuốc")); await see("Không có mục phù hợp");
    await user.click(await button("Bỏ lọc")); await see("Chưa có lịch sử");
  });
  it("retries a failed load", async () => {
    const { api, user } = await open("/medication-history", "patient", { "GET /api/v1/history": http(500, "Lỗi lịch sử") });
    await see("Lỗi lịch sử"); api.set("GET /api/v1/history", fixture("history")); await user.click(await button("Thử lại")); await see("Hatacil 500");
  });
  it.each([
    [{ kind: "ASSESSMENT", status: "RUNNING" }, "Chưa hoàn tất"], [{ kind: "ASSESSMENT", status: "FAILED" }, "Lỗi khi kiểm tra"], [{ kind: "ASSESSMENT", status: "COMPLETED", coverage: "ASSESSED" }, "Chưa thấy cảnh báo"],
    [{ kind: "ASSESSMENT", status: "COMPLETED", coverage: "PARTIAL" }, "Chưa kiểm tra đủ"], [{ kind: "ASSESSMENT", status: "COMPLETED", severity: "MAJOR", finding_count: 2 }, "2 cảnh báo, cao nhất: nghiêm trọng"],
    [{ kind: "MEDICATION" }, "Đã xác nhận"], [{ kind: "REVIEW", status: "REJECTED" }, "Không đồng ý"],
  ])("summarises %j", async (item, label) => {
    const { historySummary } = await import("./pages/History"); expect(historySummary(item as never).label).toBe(label);
  });
});

describe("UC-12 health summary", () => {
  it("creates a draft, shows its gaps and stores it after confirmation", async () => {
    const { api, user } = await open("/health-summary", "patient", { "POST /api/v1/summaries/draft": { ...fixture("summary:draft"), gaps: ["Bệnh nền"] }, "POST /api/v1/summaries/confirm": fixture("summary") });
    await user.click(await button("Tạo bản tóm tắt")); await see("Kiểm tra bản nháp"); await see("Còn thiếu thông tin");
    await user.click(await button("Tạo lại bản nháp")); await user.click(await button("Xác nhận và lưu")); await see("Đã lưu bản tóm tắt.");
    const draft = fixture("summary:draft");
    expect(api.sent("POST", "/api/v1/summaries/confirm")[0].body).toMatchObject({ digest: draft.digest, draft_revision: draft.draft_revision, confirm: true });
  });
  it("cancels a draft without storing it", async () => {
    const { api, user } = await open("/health-summary", "patient", { "POST /api/v1/summaries/draft": fixture("summary:draft") });
    await user.click(await button("Tạo bản tóm tắt")); await user.click(await button("Hủy")); await see("Tóm tắt sức khỏe");
    expect(api.sent("POST", "/api/v1/summaries/confirm")).toHaveLength(0);
  });
  it.each([[http(409, "x", "NO_SUMMARY_DATA"), "Chưa có dữ liệu để tóm tắt"], [http(409, "changed"), "Dữ liệu sức khỏe vừa thay đổi"], [http(500, "Lỗi tạo tóm tắt"), "Lỗi tạo tóm tắt"]])("explains a refused draft %#", async (reply, message) => {
    const { user } = await open("/health-summary", "patient", { "POST /api/v1/summaries/draft": reply }); await user.click(await button("Tạo bản tóm tắt")); await see(message);
  });
  it("opens an older version and starts empty for a new person", async () => {
    const { api, user } = await open("/health-summary"); const versions = fixture("summaries").versions;
    await user.selectOptions(await screen.findByLabelText(/Phiên bản/), versions[1].id);
    await waitFor(() => expect(api.sent("GET", "/api/v1/summaries/" + versions[1].id)).toHaveLength(1)); cleanup();
    await open("/health-summary", "patient", { "GET /api/v1/summaries": fixture("empty:summaries") }); await see("Chưa có bản tóm tắt"); cleanup();
    await open("/health-summary", "patient", { "GET /api/v1/summaries": http(500, "Lỗi tải tóm tắt") }); await see("Lỗi tải tóm tắt");
  });
});

describe("UC-13 share the summary", () => {
  it("shares chosen sections for a chosen time after a review", async () => {
    const { api, user } = await open("/share-summary", "patient", { "POST /api/v1/summary-shares": {} });
    const submit = await button("Xem lại và chia sẻ") as HTMLButtonElement; expect(submit.disabled).toBe(true);
    await user.selectOptions(screen.getByLabelText("Người nhận"), "Lê Minh An"); await user.click(screen.getByLabelText("Thuốc đã xác nhận")); await user.click(screen.getByLabelText("Thông tin sức khỏe")); await user.click(screen.getByLabelText("Thông tin sức khỏe"));
    await user.selectOptions(screen.getByLabelText("Thời hạn"), "7"); await user.click(submit);
    const dialog = within(await screen.findByRole("dialog")); expect(dialog.getByText("7 ngày")).toBeTruthy(); dialog.getByText(/sẽ được thay bằng lựa chọn mới/);
    await user.click(dialog.getByRole("button", { name: "Đồng ý chia sẻ" })); await see("Đã chia sẻ bản tóm tắt.");
    expect(api.sent("POST", "/api/v1/summary-shares")[0].body).toMatchObject({ sections: [fixture("summary").sections.find((s: { title: string }) => s.title === "Thuốc đã xác nhận").key], expires_in_days: 7, consent: true });
  });
  it("withdraws a share", async () => {
    const { api, user } = await open("/share-summary", "patient", { "POST /api/v1/summary-shares/:id/revoke": {} });
    await user.click(await button("Thu hồi quyền xem của Lê Minh An")); await see("Đã thu hồi quyền xem của Lê Minh An."); expect(api.sent("POST", "/revoke")).toHaveLength(1);
  });
  it("reports a refused share and a failed withdrawal", async () => {
    const { user } = await open("/share-summary", "patient", { "POST /api/v1/summary-shares": http(409, "Bản tóm tắt không còn hợp lệ"), "POST /api/v1/summary-shares/:id/revoke": http(500, "Lỗi thu hồi") });
    await user.selectOptions(await screen.findByLabelText("Người nhận"), "Lê Minh An"); await user.click(screen.getByLabelText("Thuốc đã xác nhận")); await user.selectOptions(screen.getByLabelText("Thời hạn"), "");
    await user.click(await button("Xem lại và chia sẻ")); await user.click(await button("Đồng ý chia sẻ")); await see("Bản tóm tắt không còn hợp lệ"); await user.click(await button("Hủy"));
    await user.click(await button("Thu hồi quyền xem của Lê Minh An")); await see("Lỗi thu hồi"); await user.click(await button("Tải lại"));
  });
  it("needs a summary first and warns about an outdated one", async () => {
    await open("/share-summary", "patient", { "GET /api/v1/summaries": fixture("empty:summaries"), "GET /api/v1/summary-shares": [] }); await see("Chưa có bản tóm tắt để chia sẻ"); cleanup();
    const { api, user } = await open("/share-summary", "patient", { "GET /api/v1/summaries": { ...fixture("summaries"), outdated: true }, "GET /api/v1/hcp/providers": [] }); await see("Dữ liệu sức khỏe đã thay đổi sau bản này."); await see("Chưa có chuyên gia để chia sẻ.");
    const other = fixture("summaries").versions[1].id; await user.selectOptions(screen.getByLabelText("Bản tóm tắt"), other); await waitFor(() => expect(api.sent("GET", "/api/v1/summaries/" + other)).toHaveLength(1));
  });
  it("lets the expert read only what is shared", async () => {
    const [patient] = fixture("patients");
    const { api, user } = await open(`/hcp/patients/${patient.id}/summary`, "hcp"); await see("do bệnh nhân xác nhận");
    await user.type(screen.getByLabelText("Tìm bệnh nhân"), "zzz"); await see("Không tìm thấy bệnh nhân."); cleanup();
    void api; await open(`/hcp/patients/${patient.id}/summary`, "hcp", { "GET /api/v1/hcp/patients/:id/summary": http(403) }); await see("Không xem được hồ sơ này"); cleanup();
    await open("/hcp/patients", "hcp", { "GET /api/v1/hcp/patients": [] }); await see("Chưa có hồ sơ được chia sẻ"); cleanup();
    const failed = await open("/hcp/patients", "hcp", { "GET /api/v1/hcp/patients": http(500, "Lỗi hồ sơ") }); await see("Lỗi hồ sơ"); failed.api.set("GET /api/v1/hcp/patients", fixture("patients")); await failed.user.click(await button("Thử lại")); await see("Trần Thử Nghiệm");
  });
});

describe("UC-18 health profile", () => {
  const known = (items: unknown[]) => ({ state: "KNOWN", items, version: "v2", updated_at: "2026-12-27T05:00:00Z" });
  it("declares a medicine that was stopped", async () => {
    const { api, user } = await open("/profile", "patient", { "PUT /api/v1/profile/medication_use": (call: { body: { items: unknown[] } }) => known(call.body.items) });
    await user.click(await button("Khai báo Thuốc đã và đang dùng"));
    await user.type(await screen.findByLabelText("Nội dung"), "Loral 5 mg"); await user.selectOptions(screen.getByLabelText("Tình trạng dùng"), "DISCONTINUED");
    fireEvent.change(screen.getByLabelText("Bắt đầu"), { target: { value: "2026-05-01" } }); fireEvent.change(screen.getByLabelText("Ngừng"), { target: { value: "2026-04-01" } });
    await user.click(await button("Xác nhận và lưu")); await see("Ngày ngừng phải sau ngày bắt đầu."); expect(api.sent("PUT", "/medication_use")).toHaveLength(0);
    fireEvent.change(screen.getByLabelText("Ngừng"), { target: { value: "2026-06-01" } }); await user.click(screen.getByLabelText("Tôi chưa chắc chắn")); await user.selectOptions(screen.getByLabelText("Nguồn"), "DOCUMENT");
    await user.click(await button("Xác nhận và lưu")); await see("Đã lưu thuốc đã và đang dùng."); await see("Theo giấy tờ y tế, chưa chắc chắn");
  });
  it("adds and removes items and can declare none", async () => {
    const { api, user } = await open("/profile", "patient", { "PUT /api/v1/profile/allergies": (call: { body: { state: string } }) => ({ ...known([]), state: call.body.state }) });
    await user.click(await button("Sửa Dị ứng")); await user.click(await button("Thêm mục")); await button("Xóa mục 2"); await user.click(await button("Xóa mục 2"));
    await user.selectOptions(screen.getByLabelText("Tình trạng"), "NONE_REPORTED"); await user.click(await button("Xác nhận và lưu")); await see("Đã lưu dị ứng.");
    expect(api.sent("PUT", "/allergies")[0].body).toMatchObject({ state: "NONE_REPORTED", items: [], confirm: true });
  });
  it.each([[http(409, "stale"), "Hồ sơ vừa được sửa ở nơi khác"], [http(500, "Lỗi lưu hồ sơ"), "Lỗi lưu hồ sơ"]])("explains a failed save %#", async (reply, message) => {
    const { user } = await open("/profile", "patient", { "PUT /api/v1/profile/allergies": reply }); await user.click(await button("Sửa Dị ứng")); await user.click(await button("Xác nhận và lưu")); await see(message); await user.click(await button("Hủy"));
  });
  it("changes the text size and contrast and retries a failed load", async () => {
    const { api, user } = await open("/profile", "patient", { "GET /api/v1/profile": http(500, "Lỗi tải hồ sơ") }); await see("Lỗi tải hồ sơ"); api.set("GET /api/v1/profile", fixture("profile")); await user.click(await button("Thử lại")); await see("Penicillin");
    await user.selectOptions(screen.getByLabelText("Cỡ chữ"), "extra"); await user.click(screen.getByLabelText("Tăng độ tương phản")); expect(document.querySelector(".app")!.className).toContain("font-extra high-contrast");
  });
  it("reminds a person without allergies and conditions and can be put off", async () => {
    const { user } = await open("/dashboard", "patient", { "GET /api/v1/profile": fixture("empty:profile"), "GET /api/v1/history": fixture("empty:history"), "GET /api/v1/reminders/entries": [] });
    await see("Ghi lại dị ứng và bệnh nền"); await see("Bạn chưa kiểm tra tương tác thuốc lần nào."); await see("Chưa có thuốc nào được lưu.");
    await user.click(await button("Nhắc lại sau 7 ngày")); expect(text()).not.toContain("Ghi lại dị ứng và bệnh nền");
  });
  it("shows today's progress and the next dose on the dashboard", async () => {
    const dose = (time: string, status: string, due: boolean) => ({ schedule_id: time, name: "Vascam", time, dose_raw: "1 viên", scheduled_for: `2026-12-27T${time}:00+07:00`, status, record_id: null, due, reminder_enabled: false });
    const { api, user } = await open("/dashboard", "patient", { "GET /api/v1/reminders/today": [dose("07:00", "TAKEN", true), dose("08:00", "PENDING", true), dose("20:00", "PENDING", false)] });
    await see("20:00 · Vascam"); await see("1/3 lần"); await see("1 lần đã đến giờ, chưa ghi nhận."); cleanup(); void [api, user];
    const failed = await open("/dashboard", "patient", { "GET /api/v1/reminders/today": http(500), "GET /api/v1/reminders/entries": http(403) }); await see("Chưa tải được dữ liệu. Kiểm tra mạng"); await see("tài khoản chưa được liên kết dữ liệu thuốc");
    failed.api.set("GET /api/v1/reminders/today", []); await failed.user.click((await screen.findAllByRole("button", { name: "Thử lại" }))[0]);
  });
});

describe("UC-19 medicine cabinet", () => {
  it("adds a medicine linked to the catalogue", async () => {
    const { api, user } = await open("/cabinet", "patient", { "POST /api/v1/cabinet": {} });
    await user.click(await button("Thêm thuốc")); await user.type(await screen.findByLabelText("Tên thuốc"), "Panadol"); await user.click(await button("Tìm trong danh mục")); await see("Tìm thấy 2 sản phẩm.");
    const product = fixture("catalog").medications[0]; await user.selectOptions(screen.getByLabelText("Sản phẩm trong danh mục"), product.id);
    fireEvent.change(screen.getByLabelText("Hạn dùng"), { target: { value: "2028-01-31" } }); await user.selectOptions(screen.getByLabelText("Tình trạng dùng"), "UNKNOWN"); await user.click(await button("Lưu")); await see("Đã lưu Panadol.");
    expect(api.sent("POST", "/api/v1/cabinet")[0].body).toEqual({ name: "Panadol", expires_on: "2028-01-31", use_status: "UNKNOWN", product_id: product.id });
  });
  it("edits and removes, and shows what went wrong", async () => {
    const { api, user } = await open("/cabinet", "patient", { "PUT /api/v1/cabinet/:id": http(500, "Lỗi lưu tủ"), "DELETE /api/v1/cabinet/:id": http(500, "Lỗi gỡ") });
    await user.click(await button("Sửa Vitamin C")); await user.click(await button("Lưu")); await see("Lỗi lưu tủ"); api.set("PUT /api/v1/cabinet/:id", {}); await user.click(await button("Lưu")); await see("Đã lưu Vitamin C.");
    await user.click(await button("Gỡ Vitamin C")); await user.click(await button("Gỡ thuốc")); await see("Lỗi gỡ"); api.set("DELETE /api/v1/cabinet/:id", new Http(204, null)); await user.click(await button("Gỡ thuốc")); await see("Đã gỡ Vitamin C.");
  });
  it("filters medicines that expire and explains a failed product search", async () => {
    const { api, user } = await open("/cabinet"); await user.click(await button(/^Hết hạn hoặc sắp hết hạn/)); expect(screen.queryByText("Vitamin C")).toBeNull(); await see("Thuốc hết hạn");
    await user.click(await button("Thêm thuốc")); await user.type(await screen.findByLabelText("Tên thuốc"), "Pana"); api.set("GET /api/reference/medications", http(500)); await user.click(await button("Tìm trong danh mục")); await see("Bạn vẫn có thể lưu thuốc");
    api.set("GET /api/reference/medications", { medications: [] }); await user.click(await button("Tìm trong danh mục")); await see("Không tìm thấy sản phẩm."); await user.click(await button("Hủy"));
  });
  it("starts empty and retries a failed load", async () => {
    await open("/cabinet", "patient", { "GET /api/v1/cabinet": { items: [] } }); await see("Tủ thuốc đang trống"); cleanup();
    const { api, user } = await open("/cabinet", "patient", { "GET /api/v1/cabinet": http(500, "Lỗi tủ thuốc") }); await see("Lỗi tủ thuốc"); api.set("GET /api/v1/cabinet", fixture("cabinet")); await user.click(await button("Thử lại")); await see("Vitamin C");
  });
});
