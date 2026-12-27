// @vitest-environment jsdom
import { cleanup, fireEvent } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { browser, button, fixture, Http, http, open, openWorkflow, screen, text, waitFor, within } from "../tests/unit/kit";

beforeEach(browser);
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals(); });
const see = (value: string | RegExp) => waitFor(() => { if (typeof value === "string") expect(text()).toContain(value); else expect(text()).toMatch(value); });
void [fireEvent, fixture, Http, http, openWorkflow, within, button];

const draft = (name: string) => fixture("details:draft:" + name);
const file = (name: string, type: string, size = 10) => { const value = new File(["x".repeat(10)], name, { type }); Object.defineProperty(value, "size", { value: size }); return value; };

describe("UC-02 enter and confirm medicines", () => {
  it("adds a medicine chosen from the catalogue", async () => {
    const { api, user } = await open("/intake?mode=manual", "patient", { "POST /api/v1/intake/manual": draft("single").review });
    await user.type(await screen.findByLabelText("Tìm thuốc trong danh mục"), "Panadol");
    await user.click(await button(/^Chọn Panadol Extra — /));
    await user.type(screen.getByLabelText("Hàm lượng theo nhãn"), "500mg");
    await user.type(screen.getByLabelText("Liều mỗi lần"), "1 viên");
    await user.type(screen.getByLabelText("Thời điểm dùng"), "sáng");
    api.set("GET /api/v1/intake/workflows/:id/details", draft("single"));
    await user.click(screen.getByRole("button", { name: "Lưu thuốc vào bản nháp" }));
    await see("Agigout 100");
    const { body } = api.sent("POST", "/api/v1/intake/manual")[0];
    expect(body).toMatchObject({ source_medication_id: "PC_0a21f51299b2228afb933211", medication: { name_raw: "Panadol Extra", strength_raw: "500mg", dose_raw: "1 viên" } });
  });
  it("says when the catalogue has no match or cannot be read", async () => {
    const { api, user } = await open("/intake?mode=manual", "patient", { "GET /api/reference/medications": { ...fixture("catalog"), medications: [] } });
    const box = await screen.findByLabelText("Tìm thuốc trong danh mục");
    await user.type(box, "zzz"); await see("Không tìm thấy thuốc");
    api.set("GET /api/reference/medications", http(503, "Danh mục tạm dừng"));
    await user.type(box, "a"); await see("Danh mục tạm dừng");
  });
  it.each([["toa.gif", "image/gif", 10], ["toa.jpg", "image/jpeg", 10 * 1024 * 1024 + 1]])("refuses the image %s", async (name, type, size) => {
    await open("/intake"); await waitFor(() => expect((screen.getByRole("button", { name: /Chọn hoặc kéo ảnh/ }) as HTMLButtonElement).matches(":disabled")).toBe(false));
    fireEvent.change(screen.getByLabelText("Chọn ảnh toa thuốc"), { target: { files: [file(name, type, size)] } });
    await see("Chọn ảnh JPG, PNG hoặc WebP tối đa 10 MB.");
  });
  async function read(reply: unknown, details = fixture("details:ocr")) {
    const { api, user } = await open("/intake", "patient", { "POST /api/v1/intake/workflows/:id/ocr": reply });
    await waitFor(() => expect(screen.getByRole("button", { name: /Chọn hoặc kéo ảnh/ }).matches(":disabled")).toBe(false));
    fireEvent.change(screen.getByLabelText("Chọn ảnh toa thuốc"), { target: { files: [file("toa.jpg", "image/jpeg", 10 * 1024 * 1024)] } });
    api.set("GET /api/v1/intake/workflows/:id/details", details);
    return { api, user };
  }
  it("reads a prescription image, shows where each value came from and asks for what is missing", async () => {
    const { api, user } = await read(fixture("ocr"));
    await user.click(screen.getByText(/Chọn vùng cần đọc/));
    await user.click(screen.getByRole("button", { name: /Điều chỉnh bằng bàn phím/ }));
    fireEvent.change(screen.getByLabelText("Dưới"), { target: { value: "80" } });
    await user.click(screen.getByRole("button", { name: "Đọc thông tin từ ảnh" }));
    await see("Ảnh vừa đọc thêm 1 thuốc."); await see("Cần bổ sung: Dạng thuốc");
    const body = api.sent("POST", "/ocr")[0].body as FormData;
    expect(JSON.parse(String(body.get("region")))).toEqual({ left: 0, top: 0, right: 1, bottom: 0.8 });
    expect(document.querySelectorAll(".ocr-evidence").length).toBeGreaterThan(0);
  });
  it("explains text without medicines, an unreadable image and a failed request", async () => {
    const empty = fixture("ocr"); empty.ocr.medication_entries = []; delete empty.ocr.extraction_run.raw_output.parsed.review_guidance;
    const first = await read(empty, fixture("details:new"));
    await first.user.click(screen.getByRole("button", { name: "Đọc thông tin từ ảnh" }));
    await see("Đã đọc được chữ nhưng chưa tách được danh sách thuốc"); 
    const blank = structuredClone(empty); blank.ocr.extraction_run.raw_output.ocr.text = "  ";
    first.api.set("POST /api/v1/intake/workflows/:id/ocr", blank);
    await first.user.click(screen.getByRole("button", { name: "Đọc thông tin từ ảnh" }));
    await see("Chưa đọc được chữ từ ảnh");
    first.api.set("POST /api/v1/intake/workflows/:id/ocr", http(503, "Dịch vụ đọc ảnh tạm dừng"));
    await first.user.click(screen.getByRole("button", { name: "Đọc thông tin từ ảnh" }));
    await see("Dịch vụ đọc ảnh tạm dừng");
    await first.user.click(screen.getByRole("button", { name: "Bỏ ảnh đã chọn" }));
    await button(/Chọn hoặc kéo ảnh/);
  });
  it("draws the reading area with the pointer", async () => {
    const { user } = await read(fixture("ocr"));
    const area = screen.getByLabelText("Ảnh chọn vùng đọc");
    area.getBoundingClientRect = () => ({ left: 0, top: 0, width: 100, height: 100 }) as DOMRect;
    area.setPointerCapture = vi.fn(); area.releasePointerCapture = vi.fn();
    fireEvent.pointerDown(area, { button: 0, clientX: 10, clientY: 20 }); fireEvent.pointerMove(area, { clientX: 50, clientY: 60 }); fireEvent.pointerUp(area, { clientX: 90, clientY: 70 });
    await see("Đã chọn một phần ảnh");
    fireEvent.pointerDown(area, { button: 0, clientX: 10, clientY: 20 }); fireEvent.pointerCancel(area);
    await user.click(screen.getByText(/Chọn vùng cần đọc/)); await user.click(screen.getByRole("button", { name: "Đọc toàn bộ ảnh" }));
    await see("· Toàn bộ ảnh");
  });
  it("edits one of several medicines with a new catalogue product and saves a new version", async () => {
    const { api, user } = await openWorkflow("/intake", draft("major"), { "POST /api/v1/intake/entries/edit": draft("major").review });
    await user.click(await button("Sửa thuốc 2"));
    const form = within(await screen.findByRole("form", { name: "Thuốc 2" }));
    await user.clear(form.getByLabelText(/^Hàm lượng/)); await user.type(form.getByLabelText(/^Hàm lượng/), "250mg");
    await see("Bạn còn thay đổi chưa lưu");
    await user.click(form.getByRole("button", { name: /Lưu thay đổi thuốc/ }));
    await waitFor(() => expect(api.sent("POST", "/entries/edit")[0].body.medication.strength_raw).toBe("250mg"));
  });
  it("confirms only after the list was compared with the prescription", async () => {
    const { api, user } = await openWorkflow("/verify", draft("major"), { "POST /api/v1/intake/confirm": fixture("details:confirmed:major").review });
    const confirm = await button("Xác nhận danh sách") as HTMLButtonElement;
    expect(confirm.disabled).toBe(true);
    await user.click(screen.getByLabelText(/Tôi đã đối chiếu danh sách/));
    api.set("GET /api/v1/intake/workflows/:id/details", fixture("details:confirmed:major"));
    await user.click(confirm);
    await see("Thuốc chưa được đánh giá");
    expect(api.sent("POST", "/api/v1/intake/confirm")[0].body).toMatchObject({ explicit_confirmation: true, revision: 4 });
  });
  it("starts a new prescription only after a second question", async () => {
    const { api, user } = await openWorkflow("/intake", draft("major"));
    await user.click(await button("Nhập toa mới")); await see("Bắt đầu toa mới?");
    api.set("GET /api/v1/intake/workflows/:id/details", fixture("details:new"));
    await user.click(await button("Bắt đầu toa mới"));
    await see("Chọn ảnh toa rồi bấm");
    expect(text()).not.toContain("Hatacil");
  });
  it("forgets a workflow the server no longer has", async () => {
    await openWorkflow("/intake", draft("major"), { "GET /api/v1/intake/workflows/:id/details": http(404, "Không có") });
    await see("Chưa có thuốc");
    expect(Object.keys(sessionStorage).some(key => key.startsWith("msa-intake-workflow"))).toBe(false);
  });
  it("offers to reconnect when prescriptions cannot be stored", async () => {
    const { api, user } = await open("/intake", "patient", { "GET /api/v1/intake/capabilities": { persistent_intake: false } });
    await see("Chưa thể lưu toa thuốc");
    api.set("GET /api/v1/intake/capabilities", { persistent_intake: true, assistant: "ready" });
    await user.click(await button("Thử kết nối lại"));
    await waitFor(() => expect(text()).not.toContain("Chưa thể lưu toa thuốc"));
  });
});

describe("UC-03 medication safety", () => {
  it("runs the check and shows the severity with its source", async () => {
    const { api, user } = await openWorkflow("/results", fixture("details:confirmed:major"), { "POST /api/v1/intake/actions": fixture("details:assessed:major").review });
    await see("Chưa kiểm tra không có nghĩa là an toàn.");
    api.set("GET /api/v1/intake/workflows/:id/details", fixture("details:assessed:major"));
    await user.click(await button("Kiểm tra tương tác"));
    await see("Có 1 cảnh báo cần hỏi bác sĩ hoặc dược sĩ sớm");
    const card = within(screen.getByRole("article", { name: /Nghiêm trọng/ }));
    expect(card.getByText(/xếp mức nghiêm trọng/).textContent).toContain("DDInter");
    expect(card.getByText("Cơ sở dữ liệu tương tác thuốc DDInter")).toBeTruthy();
    expect(api.sent("POST", "/api/v1/intake/actions")[0].body).toMatchObject({ action: "ASSESS", explicit_request: true });
  });
  it.each([["moderate", "Trung bình", "cảnh báo cần lưu ý"], ["duplicate", "Trùng hoạt chất", "Cả hai thuốc đều có"]])("shows a %s finding", async (name, badge, body) => {
    await openWorkflow("/results", fixture("details:assessed:" + name));
    await see(badge); await see(body); await see("Chưa thấy cảnh báo không có nghĩa là an toàn.");
  });
  it("never calls an incomplete check safe", async () => {
    await openWorkflow("/results", fixture("details:assessed:ambiguous"));
    await see("Kiểm tra chưa đầy đủ"); await see("Chưa xác định được đúng sản phẩm trong danh mục.");
    expect(document.querySelector(".safety-summary")!.textContent).not.toMatch(/an toàn/i);
  });
  it("lets the patient choose the product when several match, then confirm again", async () => {
    const details = fixture("details:assessed:ambiguous"), chosen = fixture("details:draft:ambiguous");
    const { api, user } = await openWorkflow("/results", details, { "POST /api/v1/intake/workflows/:id/revise": chosen.review, "POST /api/v1/intake/entries/edit": chosen.review });
    const use = await button("Dùng sản phẩm đã chọn và xác nhận lại") as HTMLButtonElement;
    expect(use.disabled).toBe(true);
    await user.click(screen.getAllByRole("radio")[0]);
    api.set("GET /api/v1/intake/workflows/:id/details", chosen);
    await user.click(use);
    await button("Xác nhận danh sách");
    expect(api.sent("POST", "/entries/edit")[0].body.source_medication_id).toBe(details.review.identification_results[0].candidates[0].source_medication_id);
  });
  it("reopens a confirmed list", async () => {
    const { api, user } = await openWorkflow("/results", fixture("details:assessed:single"), { "POST /api/v1/intake/workflows/:id/revise": draft("single").review });
    const revise = await button("Sửa danh sách đã xác nhận");
    api.set("GET /api/v1/intake/workflows/:id/details", draft("single"));
    await user.click(revise); await see("Bước tiếp theo:"); await button("Tiếp tục xác nhận");
  });
  it.each([
    ["CONTRAINDICATED", "Chống chỉ định", "xếp mức chống chỉ định"], ["MINOR", "Nhẹ", "xếp mức nhẹ"], ["UNKNOWN", "Chưa rõ mức độ", "chưa xếp mức độ"], ["NEW_CODE", "Chưa rõ mức độ", "chưa xếp mức độ"],
  ])("words the severity %s cautiously", async (severity, badge, body) => {
    const details = fixture("details:assessed:major"); details.assessment.findings[0].severity = severity;
    await openWorkflow("/results", details); await see(badge); await see(body);
  });
  it.each([["SOURCE_CONFLICT", "Nguồn chưa thống nhất"], ["FUTURE_TYPE", "Cần xem lại"]])("shows the finding type %s", async (type, badge) => {
    const details = fixture("details:assessed:major"); Object.assign(details.assessment.findings[0], { finding_type: type, evidence: {} });
    await openWorkflow("/results", details); await see(badge); await see("Phát hiện này không kèm bản ghi nguồn.");
  });
  it("reports an interrupted check and one without any assessed pair", async () => {
    const details = fixture("details:assessed:major"); details.assessment.execution_status = "FAILED"; details.assessment.findings = [];
    details.assessment.check_results.ddi.pair_results.forEach((pair: { status: string }) => { pair.status = "UNASSESSED"; });
    await openWorkflow("/results", details); await see("Lần kiểm tra bị gián đoạn"); await see("Chưa kiểm tra được tương tác giữa các thuốc này");
  });
  it("explains a stopped medicine and a missing dataset", async () => {
    const details = fixture("details:assessed:single"); details.review.entries.push({ ...details.review.entries[0], entry_version_id: "x2", medication: { ...details.review.entries[0].medication, name_raw: "Loral", negation_raw: "đã ngừng" } });
    details.assessment = null; await openWorkflow("/results", details); await see("Thuốc không kiểm tra"); await see("Không còn dùng"); cleanup();
    details.review.qa_results = [{ text: "Status: x", status: "UNAVAILABLE", coverage: "NONE", limitations: ["DDInter dataset unavailable"], evidence_refs: [] }];
    await openWorkflow("/results", details); await see("Chưa thể kiểm tra tương tác");
  });
  it("keeps the saved result visible when a new check fails", async () => {
    const { user } = await openWorkflow("/results", fixture("details:assessed:major"), { "POST /api/v1/intake/actions": http(503, "Module kiểm tra tạm dừng") });
    await user.click(await button("Kiểm tra tương tác"));
    await see("Đây là kết quả đã lưu trước đó"); await see("Module kiểm tra tạm dừng");
    await user.click(await button("Tải lại bản đã lưu")); await waitFor(() => expect(text()).not.toContain("Module kiểm tra tạm dừng"));
  });
});
