// @vitest-environment jsdom
import { cleanup, fireEvent } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { browser, button, fixture, Http, http, open, openWorkflow, screen, text, waitFor, within } from "../tests/unit/kit";

beforeEach(browser);
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals(); });
const see = (value: string | RegExp) => waitFor(() => { if (typeof value === "string") expect(text()).toContain(value); else expect(text()).toMatch(value); });
void [fireEvent, fixture, Http, http, openWorkflow, within, button];

describe("UC-06/07 reminders", () => {
  it("creates a schedule from a confirmed medicine", async () => {
    const { api, user } = await open("/reminders/new", "patient", { "POST /api/v1/reminders/schedules": fixture("schedules:off")[0] });
    await screen.findByRole("option", { name: "Hatacil 500" });
    await user.selectOptions(screen.getByLabelText("Thuốc đã xác nhận"), "Hatacil 500");
    const times = screen.getByLabelText(/^Giờ dùng/);
    await user.clear(times); await user.type(times, "08:00, 20:00");
    await user.click(screen.getByLabelText(/Tôi xác nhận lịch này/));
    await user.click(screen.getByRole("button", { name: "Lưu lịch dùng thuốc" }));
    await see("Tuân thủ 7 ngày");
    expect(api.sent("POST", "/api/v1/reminders/schedules")[0].body).toMatchObject({ times: ["08:00", "20:00"], dose_raw: "1 viên", timezone: "Asia/Ho_Chi_Minh", confirm: true });
  });
  it.each(["24:00", "8:00", "08:60", ","])("refuses the time %s before any request", async value => {
    const { api, user } = await open("/reminders/new");
    await screen.findByRole("option", { name: "Hatacil 500" });
    await user.selectOptions(screen.getByLabelText("Thuốc đã xác nhận"), "Hatacil 500");
    const times = screen.getByLabelText(/^Giờ dùng/);
    await user.clear(times); await user.type(times, value);
    await user.click(screen.getByLabelText(/Tôi xác nhận lịch này/));
    await user.click(screen.getByRole("button", { name: "Lưu lịch dùng thuốc" }));
    await see("định dạng HH:MM");
    expect(api.sent("POST", "/api/v1/reminders/schedules")).toHaveLength(0);
  });
  it("tells a person without confirmed medicines what is missing", async () => {
    await open("/reminders/new", "patient", { "GET /api/v1/reminders/entries": [] });
    await see("Chưa có thuốc đã xác nhận");
  });
  it("reports medicines that cannot be loaded", async () => {
    await open("/reminders/new", "patient", { "GET /api/v1/reminders/entries": http(500, "Không đọc được thuốc") });
    await see("Không đọc được thuốc");
  });
  it("turns a reminder off", async () => {
    const { api, user } = await open("/reminders", "patient", { "PUT /api/v1/reminders/schedules/:id/reminder": {} });
    await user.click(await button("Tắt nhắc"));
    await waitFor(() => expect(api.sent("PUT", "/reminder")[0].body).toEqual({ enabled: false }));
  });
  it("asks for an expert review when a schedule may not be switched on", async () => {
    const schedule = { ...fixture("schedules:active")[0], reminder_enabled: false, pending_proposal: undefined };
    const { api, user } = await open("/reminders", "patient", { "GET /api/v1/reminders/schedules": [schedule], "PUT /api/v1/reminders/schedules/:id/reminder": http(409, "Cần duyệt", "HCP_REVIEW_REQUIRED"), "POST /api/v1/hcp/cases": fixture("case:open") });
    await user.click(await button("Bật nhắc"));
    await see("Lịch này cần chuyên gia phê duyệt trước khi bật nhắc.");
    await user.selectOptions(await screen.findByLabelText("Chuyên gia nhận ca"), "Lê Minh An");
    const send = screen.getByRole("button", { name: "Gửi ca cho chuyên gia" }) as HTMLButtonElement;
    expect(send.disabled).toBe(true);
    await user.click(screen.getByLabelText(/Tôi đồng ý chia sẻ/));
    const dose = screen.getByLabelText("Liều đề xuất"); await user.clear(dose); await user.type(dose, "2 viên");
    const times = screen.getByLabelText(/^Giờ dùng đề xuất/); await user.clear(times); await user.type(times, "09:00");
    await user.click(send);
    await see("Đã gửi ca. Chờ kết quả rà soát.");
    expect(api.sent("POST", "/api/v1/hcp/cases")[0].body).toMatchObject({ kind: "SCHEDULE", times: ["09:00"], dose_raw: "2 viên", consent: true });
  });
  it("keeps a waiting proposal waiting", async () => {
    const [schedule] = fixture("schedules:active");
    const pending = { ...schedule, id: "p1", verification_status: "UNVERIFIED", review_decision: null };
    const { user } = await open("/reminders", "patient", { "GET /api/v1/reminders/schedules": [{ ...schedule, reminder_enabled: false, pending_proposal: pending }], "PUT /api/v1/reminders/schedules/:id/reminder": http(409, "Cần duyệt", "HCP_REVIEW_REQUIRED") });
    await see("Lịch đề xuất đang chờ");
    await user.click(await button("Bật nhắc"));
    await see("đang chờ chuyên gia rà soát");
  });
  it("activates an approved schedule", async () => {
    const { api, user } = await open("/reminders", "patient", { "GET /api/v1/reminders/schedules": fixture("schedules:approved"), "POST /api/v1/reminders/schedules/:id/activate": {} });
    await user.click((await screen.findAllByRole("button", { name: "Kích hoạt lịch đã duyệt" }))[0]);
    await waitFor(() => expect(api.sent("POST", "/activate")).toHaveLength(1));
  });
  it("shows a failed load", async () => {
    await open("/reminders", "patient", { "GET /api/v1/reminders/schedules": http(500, "Không tải được lịch") });
    await see("Không tải được lịch");
  });
});

describe("UC-08/09 doses and adherence", () => {
  const at = (minutes: number) => new Date(Date.now() + minutes * 60000).toISOString();
  const dose = (patch = {}) => ({ schedule_id: "s1", name: "Hatacil 500", time: "08:00", dose_raw: "1 viên", scheduled_for: at(-5), status: "PENDING", record_id: null, due: true, reminder_enabled: true, ...patch });
  it("records an answer and corrects it", async () => {
    let status = "PENDING", record: string | null = null;
    const { api, user } = await open("/reminders", "patient", { "GET /api/v1/reminders/today": () => [dose({ status, record_id: record, reminder_enabled: false })],
      "POST /api/v1/reminders/doses": (call: { body: { status: string } }) => { status = call.body.status; record = "r1"; return {}; } });
    await user.click(await button("Đã uống"));
    await see("· Đã uống");
    await user.click(await button("Bỏ qua"));
    await see("· Bỏ qua");
    expect(api.sent("POST", "/api/v1/reminders/doses").map(call => call.body.supersedes)).toEqual([undefined, "r1"]);
  });
  it("does not offer a dose that is not due yet", async () => {
    await open("/reminders", "patient", { "GET /api/v1/reminders/today": [dose({ due: false, scheduled_for: at(120), reminder_enabled: false })] });
    expect((await button("Đã uống") as HTMLButtonElement).disabled).toBe(true);
  });
  it("shows seven days with the adherence rate", async () => {
    await open("/dose-history", "patient", { "GET /api/v1/reminders/history": [dose({ status: "TAKEN" }), dose({ status: "MISSED", schedule_id: "s2" })], "GET /api/v1/reminders/adherence": { taken: 1, total_due: 2, rate: 0.5, days: 7 } });
    await see("50%"); await see("· Đã quên");
  });
  it("alerts at the time of the dose, snoozes it and lists it under the bell", async () => {
    vi.stubGlobal("AudioContext", class { currentTime = 0; destination = {}; close = async () => undefined;
      createOscillator = () => ({ frequency: {}, connect: (x: unknown) => x, start() {}, stop() {} }); createGain = () => ({ gain: { setValueAtTime() {}, exponentialRampToValueAtTime() {} }, connect: (x: unknown) => x }); });
    const shown = vi.fn();
    vi.stubGlobal("Notification", class { static permission = "granted"; static requestPermission = async () => "granted"; onclick = null; close() {} constructor(...args: unknown[]) { shown(...args); } });
    const { user } = await open("/profile", "patient", { "GET /api/v1/reminders/today": [dose(), dose({ schedule_id: "s2", name: "Vascam" })], "POST /api/v1/reminders/doses": {} });
    await see("Đến giờ dùng thuốc");
    await waitFor(() => expect(shown).toHaveBeenCalled());
    expect(JSON.stringify(shown.mock.calls[0])).not.toContain("Hatacil");
    await user.click(await button("Nhắc lại sau 10 phút"));
    await waitFor(() => expect(screen.queryByText("Đến giờ dùng thuốc")).toBeNull());
    await user.click(await button("Nhắc dùng thuốc, 2 liều chờ ghi nhận"));
    await user.click(screen.getByLabelText(/Phát âm báo/));
    expect(JSON.parse(localStorage.getItem(Object.keys(localStorage).find(key => key.startsWith("msa-dose-alerts"))!)!).muted).toBe(true);
    await button("Đã uống cả 2 thuốc");
  });
  it("records every waiting dose from the alert and reports a failure", async () => {
    const { api, user } = await open("/profile", "patient", { "GET /api/v1/reminders/today": [dose(), dose({ schedule_id: "s2", name: "Vascam" })], "POST /api/v1/reminders/doses": http(500) });
    await user.click(await button("Bỏ qua liều Hatacil 500 lúc 08:00"));
    await see("Chưa ghi nhận được. Hãy thử lại.");
    api.set("POST /api/v1/reminders/doses", {}); api.set("GET /api/v1/reminders/today", []);
    await user.click(await button("Đã uống cả 2 thuốc"));
    await waitFor(() => expect(screen.queryByText("Đến giờ dùng thuốc")).toBeNull());
    expect(api.sent("POST", "/api/v1/reminders/doses").slice(1).map(call => call.body.status)).toEqual(["TAKEN", "TAKEN"]);
  });
  it("offers browser notifications and retries a failed list", async () => {
    vi.stubGlobal("Notification", class { static permission = "default"; static requestPermission = async () => { (Notification as unknown as { permission: string }).permission = "denied"; return "denied"; }; });
    const { api, user } = await open("/profile", "patient", { "GET /api/v1/reminders/today": http(500) });
    await user.click(await button("Nhắc dùng thuốc"));
    await see("Chưa tải được lịch hôm nay");
    api.set("GET /api/v1/reminders/today", []);
    await user.click(await button("Thử lại"));
    await see("Không có liều nào chờ ghi nhận.");
    await user.click(await button("Bật thông báo của trình duyệt"));
    await see("Trình duyệt đang chặn thông báo");
  });
});

describe("UC-04/05 expert review", () => {
  it("lets the patient read, answer and withdraw a case", async () => {
    const { api, user } = await open("/reminders", "patient", { "POST /api/v1/hcp/cases/:id/messages": {}, "POST /api/v1/hcp/cases/:id/withdraw": {} });
    await user.click(await button("Xem trao đổi"));
    await see("Bạn uống lúc mấy giờ?");
    await user.type(screen.getByLabelText("Tin nhắn cho chuyên gia"), "Tôi uống lúc 8 giờ.");
    await user.click(screen.getByRole("button", { name: "Gửi tin nhắn" }));
    await waitFor(() => expect(api.sent("POST", "/messages")[0].body).toEqual({ text: "Tôi uống lúc 8 giờ." }));
    api.set("GET /api/v1/hcp/cases/mine", []);
    await user.click(await button("Rút yêu cầu"));
    await see("Chưa gửi ca nào.");
  });
  it("reports a case that cannot be opened or answered", async () => {
    const { api, user } = await open("/reminders", "patient", { "GET /api/v1/hcp/cases/:id": http(404, "Không tìm thấy ca") });
    await user.click(await button("Xem trao đổi")); await see("Không tìm thấy ca");
    api.set("GET /api/v1/hcp/cases/:id", fixture("case:open")); api.set("POST /api/v1/hcp/cases/:id/messages", http(409, "Ca đã đóng"));
    await user.click(await button("Xem trao đổi"));
    await user.type(await screen.findByLabelText("Tin nhắn cho chuyên gia"), "x"); await user.click(screen.getByRole("button", { name: "Gửi tin nhắn" }));
    await see("Ca đã đóng");
  });
  it.each(["APPROVED", "REJECTED", "CHANGES_REQUESTED"])("records the outcome %s", async decision => {
    const { api, user } = await open("/hcp/case/c1", "hcp", { "POST /api/v1/hcp/cases/:id/review": (call: { body: object }) => { api.set("GET /api/v1/hcp/cases/:id", { ...fixture("case:approved"), outcomes: [{ id: "o1", ...call.body, reviewed_at: new Date().toISOString() }] }); return {}; } });
    await user.selectOptions(await screen.findByLabelText("Quyết định"), decision);
    await user.type(screen.getByLabelText("Nhận định chuyên môn"), "Đã xem lịch.");
    await user.click(screen.getByRole("button", { name: "Lưu kết quả rà soát" }));
    await see(`${decision}: Đã xem lịch.`);
    expect(screen.queryByLabelText("Quyết định")).toBeNull();
  });
  it("sends a message and shows a refusal", async () => {
    const { api, user } = await open("/hcp/case/c1", "hcp", { "POST /api/v1/hcp/cases/:id/messages": {} });
    await user.type(await screen.findByLabelText("Tin nhắn"), "Bạn dùng thuốc nào khác?");
    await user.click(screen.getByRole("button", { name: "Gửi tin nhắn" }));
    await waitFor(() => expect((screen.getByLabelText("Tin nhắn") as HTMLTextAreaElement).value).toBe(""));
    api.set("POST /api/v1/hcp/cases/:id/review", http(409, "Ca đã được xử lý"));
    await user.type(screen.getByLabelText("Nhận định chuyên môn"), "x"); await user.click(screen.getByRole("button", { name: "Lưu kết quả rà soát" }));
    await see("Ca đã được xử lý");
  });
  it("explains an unknown case, an empty and a failed queue", async () => {
    await open("/hcp/case/none", "hcp", { "GET /api/v1/hcp/cases/:id": http(404, "Không tìm thấy ca") }); await see("Không tìm thấy ca"); cleanup();
    await open("/hcp/queue", "hcp", { "GET /api/v1/hcp/cases": [] }); await see("Chưa có ca được phân công."); cleanup();
    await open("/hcp/queue", "hcp", { "GET /api/v1/hcp/cases": http(500, "Hàng đợi lỗi") }); await see("Hàng đợi lỗi");
  });
});
