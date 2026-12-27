// @vitest-environment jsdom
import { cleanup, fireEvent } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { browser, button, fixture, Http, http, open, openWorkflow, screen, text, waitFor, within } from "../tests/unit/kit";

beforeEach(browser);
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals(); });
const see = (value: string | RegExp) => waitFor(() => { if (typeof value === "string") expect(text()).toContain(value); else expect(text()).toMatch(value); });
void [fireEvent, fixture, Http, http, openWorkflow, within, button];
// Prototype pages that the build still contains (shown only while the server reports preview mode or a sample prescription is loaded).
const preview = { "GET /api/v1/hcp/capabilities": { preview: true } };
const seed = (state: object) => sessionStorage.setItem("tieu-bach-demo-v1", JSON.stringify({ version: 1, state: { profile: { name: "Mai", font: "normal", contrast: false }, cases: [], ...state } }));
const sample = [
  { id: "m1", name: "Clopidogrel", strength: "75 mg", ingredient: "Clopidogrel", instruction: "1 viên buổi sáng theo toa mẫu", time: "07:00", verified: false },
  { id: "m2", name: "Getzome Capsules", strength: "20 mg", ingredient: "Omeprazole", instruction: "1 viên trước ăn sáng theo toa mẫu", time: "07:00", verified: false },
];
const source = "Bộ dữ liệu mẫu Clopidogrel / Omeprazole";

describe("Prototype: sample prescription to review", () => {
  it("goes from comparison to result, question, answer and schedule", async () => {
    seed({ draft: sample, source });
    const { user } = await open("/verify"); await see("Đã xác nhận 0/2 thuốc");
    await user.click(await button(/Xem kết quả/)); await see("Hãy đối chiếu và xác nhận từng thuốc");
    await user.click(await button("Xác nhận thuốc Clopidogrel")); await user.click(await button("Bỏ xác nhận thuốc Clopidogrel")); await user.click(await button("Xác nhận tất cả"));
    await user.click(await button(/Xem kết quả/)); await see("Tình huống mẫu cần chuyên gia xem lại");
    await user.click(screen.getByLabelText(/Tôi đã xem thông tin lịch/)); await user.click(screen.getByLabelText(/Tôi muốn thiết lập lời nhắc riêng/)); await user.click(await button("Kiểm tra điều kiện tạo lịch")); await see("Lịch mới đang chờ review");
    await user.click(screen.getByRole("link", { name: /Soạn yêu cầu/ })); await user.type(await screen.findByLabelText(/Bạn muốn hỏi điều gì/), "Hai thuốc này dùng chung được không?"); await user.click(screen.getByLabelText(/Tôi đồng ý đưa danh sách thuốc/)); await user.click(await button(/Tạo yêu cầu/)); await see("Mã yêu cầu: TC-");
    await user.click(screen.getByRole("link", { name: "Theo dõi yêu cầu" })); await see("Hai thuốc này dùng chung được không?");
    const stored = JSON.parse(sessionStorage.getItem("tieu-bach-demo-v1")!); Object.assign(stored.state.cases[0], { status: "responded", response: "Hãy hỏi bác sĩ.", conclusion: "Cần trao đổi", scheduleConfirmed: true });
    cleanup(); sessionStorage.setItem("tieu-bach-demo-v1", JSON.stringify(stored));
    const again = await open("/results"); await see("Hãy hỏi bác sĩ."); await again.user.click(screen.getByLabelText(/Tôi đã xem thông tin lịch/).closest("label")!.querySelector("input")!.checked ? screen.getByText(/Cần trao đổi/) : screen.getByLabelText(/Tôi đã xem thông tin lịch/));
    const opt = screen.getByLabelText(/Tôi muốn thiết lập lời nhắc riêng/) as HTMLInputElement; if (!opt.checked) await again.user.click(opt); await again.user.click(await button("Kiểm tra điều kiện tạo lịch")); await see("Đã tạo lịch");
  });
  it("asks for missing details and explains an empty state", async () => {
    seed({ draft: [{ ...sample[0], strength: "" }], source }); const { user } = await open("/verify"); await see("Cần bổ sung hàm lượng."); await user.click(await button(/Xem kết quả/)); await see("Tên thuốc, hàm lượng và cách dùng cần được điền đầy đủ"); cleanup();
    seed({ draft: [], source }); await open("/verify"); await see("Chưa có toa để xác nhận"); cleanup(); await open("/results"); await see("Chưa có kết quả hợp lệ"); cleanup();
    seed({ draft: sample, source }); await open("/intake/review"); await see("1. Clopidogrel"); cleanup(); seed({ draft: [], source: "" }); await open("/review-request"); await see("Chưa có kết quả để gửi review");
  });
  it("keeps an unknown ingredient unassessed", async () => {
    seed({ draft: [{ ...sample[0], ingredient: "", verified: true }], source }); const { user } = await open("/verify"); await user.click(await button(/Xem kết quả/)); await see("Chưa đủ thông tin để đánh giá");
  });
});

describe("Prototype: expert workspace", () => {
  it("filters, sorts and exports the sample queue", async () => {
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    const { user } = await open("/hcp/queue", "hcp", preview); await see("Hiển thị 3/3 ca mẫu"); await user.click(await button(/^Cần bổ sung/)); await see("Hiển thị 1/3"); await user.click(await button(/^Tất cả/)); await user.selectOptions(screen.getByLabelText("Sắp xếp ca"), "newest");
    await user.type(screen.getByLabelText("Tìm ca review"), "zzz"); await see("Không có ca phù hợp"); await user.click(await button(/Xuất CSV mẫu/)); expect(click).toHaveBeenCalled();
  });
  it("corrects a case, assesses and answers it", async () => {
    const { user } = await open("/hcp/case/TC01", "hcp", preview); await user.click(await button("Xem thông tin nguồn")); await see("Ca này chưa có ảnh toa gốc"); await user.click(await button(/Đóng/));
    const name = screen.getAllByLabelText("Tên thuốc *")[0]; await user.type(name, " A"); await user.click(await button(/Xác nhận thuốc/)); await see("Hãy xác nhận đối chiếu từng thuốc");
    for (const label of ["Hàm lượng *", "Hoạt chất (nếu đã biết)", "Cách dùng trên toa *"]) await user.type(screen.getAllByLabelText(label)[0], "x"); fireEvent.change(screen.getAllByLabelText(/^Giờ trong lịch mẫu/)[0], { target: { value: "08:00" } });
    await user.click(await button("Lưu nháp")); await see("Đã lưu nháp"); await user.click(screen.getAllByLabelText(/Đã kiểm tra dữ liệu nguồn/)[0]); await user.click(await button(/Xác nhận thuốc/)); await see("Đánh giá tương tác thuốc");
    await user.click(screen.getByRole("link", { name: /Soạn phản hồi/ })); await user.click(await screen.findByLabelText(/Xác nhận lịch trên toa/)); await user.click(screen.getByLabelText(/Tôi đã phân biệt kết quả/)); await user.click(await button(/Ghi nhận phản hồi/)); await see("Đã lưu phản hồi trong phiên demo");
  });
  it("keeps an incomplete case waiting for information and explains unknown cases", async () => {
    const { user } = await open("/hcp/confirmation/TC03", "hcp", preview); await user.click(await screen.findByLabelText(/Tôi đã phân biệt kết quả/)); await user.click(await button(/Ghi nhận phản hồi/)); await see("Cần bổ sung"); cleanup();
    await open("/hcp/assessment/TC03", "hcp", preview); await see("Thuốc còn thiếu hoạt chất"); cleanup();
    for (const path of ["/hcp/case/none", "/hcp/assessment/none", "/hcp/confirmation/none"]) { await open(path, "hcp", preview); await see("Không tìm thấy ca review"); cleanup(); }
  });
});

describe("Prototype: reminders", () => {
  it("records, undoes and switches sample doses", async () => {
    const { user } = await open("/reminders", "patient", preview); await see("1/3 cữ được ghi nhận đã uống"); await user.click((await screen.findAllByRole("button", { name: /Đã uống/ }))[0]); await see("2/3 cữ"); await user.click(screen.getAllByRole("button", { name: "Bỏ qua" })[0]); await user.click(screen.getAllByRole("button", { name: "Hoàn tác ghi nhận" })[0]); await user.click(screen.getAllByLabelText("Lịch đang bật")[0]); await see("Lịch đã tắt");
    await user.click(document.querySelectorAll<HTMLButtonElement>(".date-strip button")[0]); await see("Chưa có lịch cho ngày này");
  });
  it.each([["monitor", "Đã lưu ghi nhận mẫu"], ["emergency", "hãy đến cơ sở cấp cứu ngay"], ["review", "Cần hỏi chuyên gia"]])("stores a symptom with the level %s", async (route, message) => {
    const { user } = await open("/reminders", "patient", preview); await user.click(await button("Ghi nhận triệu chứng")); await user.type(screen.getByLabelText(/Triệu chứng bạn muốn ghi lại/), "Đau đầu nhẹ"); await user.selectOptions(screen.getByLabelText(/Mức hỗ trợ bạn đang cần/), route); await user.click(await button("Lưu ghi nhận")); await see(message);
  });
  it("creates and edits a sample reminder and filters the sample history", async () => {
    const { user } = await open("/reminders/new", "patient", preview); await user.selectOptions(await screen.findByLabelText("Thuốc đã xác nhận"), "s2"); fireEvent.change(screen.getByLabelText("Giờ nhắc"), { target: { value: "09:15" } }); await user.click(screen.getByLabelText(/Tôi đã đối chiếu lịch này/)); await user.click(await button("Lưu lời nhắc")); await see("09:15"); cleanup();
    const edit = await open("/reminders/edit/s1", "patient", preview); await see("Chỉnh sửa lời nhắc"); await edit.user.click(screen.getByLabelText(/Tôi đã đối chiếu lịch này/)); await edit.user.click(await button("Lưu lời nhắc")); await see("Lịch thuốc của bạn"); cleanup();
    const past = await open("/dose-history", "patient", preview); await see("Amlodipine 5 mg"); await past.user.selectOptions(screen.getByLabelText("Trạng thái"), "skipped"); await see("Chưa có lần ghi nhận");
  });
});
