// @vitest-environment jsdom
import { cleanup, fireEvent } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { browser, button, fixture, Http, http, open, openWorkflow, screen, text, waitFor, within } from "../tests/unit/kit";

beforeEach(browser);
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals(); });
const see = (value: string | RegExp) => waitFor(() => { if (typeof value === "string") expect(text()).toContain(value); else expect(text()).toMatch(value); });
void [fireEvent, fixture, Http, http, openWorkflow, within, button];

const chat = (name: string) => fixture("details:chat:" + name);
async function ask(question: string, overrides: Parameters<typeof open>[2] = {}, details = fixture("details:new")) {
  const value = await openWorkflow("/chat", details, overrides);
  const box = await screen.findByLabelText("Tin nhắn");
  await waitFor(() => expect((box as HTMLTextAreaElement).disabled).toBe(false));
  await value.user.type(box, question);
  return { ...value, box: box as HTMLTextAreaElement };
}
/** The saved conversation after a turn, with the receipt the client waits for. */
const answered = (name: string, workflow: string) => (call: { url: string }) => {
  const key = new URL(call.url, "http://x").searchParams.get("request_key");
  const details = chat(name); details.review.workflow_id = workflow; details.review.revision = 9;
  return { ...details, turn: key ? { key, status: "completed", workflow_id: workflow, revision: 9 } : null };
};
const start = fixture("details:new").review.workflow_id;

describe("UC-11 ask a medication question", () => {
  it("shows a sourced answer with the medicine card", async () => {
    const { api, user, box } = await ask("Panadol Extra là thuốc gì?", { "POST /api/v1/intake/messages": { ...fixture("message:card"), workflow_id: start } });
    api.set("GET /api/v1/intake/workflows/:id/details", answered("card", start));
    await user.keyboard("{Enter}");
    const card = within(await screen.findByLabelText("Thẻ thuốc: Panadol Extra"));
    expect(card.getByText("539100184523")).toBeTruthy(); expect(card.getByText(/Nguồn:/)).toBeTruthy();
    await waitFor(() => expect(box.value).toBe(""));
    expect(api.sent("POST", "/api/v1/intake/messages")[0].body).toMatchObject({ text: "Panadol Extra là thuốc gì?", workflow_id: start });
  });
  it("shows the 115 action for an emergency", async () => {
    await openWorkflow("/chat", chat("emergency"));
    expect((await screen.findByRole("alert")).getAttribute("href")).toBe("tel:115");
    await see("Gọi 115 ngay.");
  });
  it("does not send an empty message and adds a line with Shift+Enter", async () => {
    const { api, user } = await ask("   "); await user.keyboard("{Enter}");
    expect(api.sent("POST", "/api/v1/intake/messages")).toHaveLength(0);
    await user.keyboard("a{Shift>}{Enter}{/Shift}b");
    expect((screen.getByLabelText("Tin nhắn") as HTMLTextAreaElement).value).toContain("a\nb");
  });
  it.each([
    [http(503, "Tiểu Bạch đang quá tải"), "Câu hỏi của bạn vẫn còn trong ô nhập"], [new TypeError("network"), "Không kết nối được máy chủ"],
    [http(409, "stale workflow revision"), "Hội thoại vừa được cập nhật"], [http(409, "pending voice draft exists"), "Bạn còn bản chép lời chưa gửi"],
    [http(409, "a turn is already in progress"), "Câu hỏi trước vẫn đang được xử lý"], [http(409, "display a review before confirming"), "Chưa có danh sách thuốc nào để xác nhận"],
    [http(409, "x", "TURN_RECOVERY_REQUIRED"), "Có tin nhắn chưa xử lý xong"], [http(409, "x", "TURN_KEY_CONFLICT"), "Nội dung không khớp với lần gửi trước"],
    [http(409, "x", "TURN_SUPERSEDED"), "Tin nhắn đã được xử lý"], [http(403, "x"), "Không có quyền truy cập"], [http(422, "Tin nhắn quá dài"), "Tin nhắn quá dài"],
  ])("explains a failed send %#", async (reply, message) => {
    const { user, box } = await ask("Panadol là gì?", { "POST /api/v1/intake/messages": reply });
    await user.keyboard("{Enter}"); await see(message);
    expect(box.value).toBe("Panadol là gì?");
  });
  it("stops waiting on request and keeps the question", async () => {
    const { user } = await ask("Câu hỏi lâu", { "POST /api/v1/intake/messages": () => new Promise(done => setTimeout(() => done({}), 400)) });
    await user.keyboard("{Enter}"); await user.click(await button("Dừng chờ"));
    await see("Đã dừng chờ câu trả lời");
  });
  it("sends suggestions, searches the question history and reads aloud", async () => {
    const speak = vi.fn(); vi.stubGlobal("speechSynthesis", { cancel: vi.fn(), speak }); vi.stubGlobal("SpeechSynthesisUtterance", class { lang = ""; constructor(public text: string) {} });
    const { api, user } = await openWorkflow("/chat", chat("card"), { "POST /api/v1/intake/messages": http(503) });
    await user.click((await screen.findAllByRole("button", { name: /Nghe nội dung/ }))[0]); expect(speak).toHaveBeenCalled();
    await user.type(screen.getByLabelText("Tìm trong lịch sử câu hỏi"), "panadol");
    await user.click(within(screen.getByRole("navigation", { name: "Lịch sử câu hỏi" })).getByRole("button"));
    await user.click(screen.getByRole("button", { name: /Cách nhập toa thuốc/ }));
    await waitFor(() => expect(api.sent("POST", "/api/v1/intake/messages")[0].body.text).toBe("Cách nhập toa thuốc"));
  });
  it("starts a new conversation after a cancelled one", async () => {
    const closed = chat("clarify"); closed.review.state = "CANCELLED";
    const { api, user } = await openWorkflow("/chat", closed);
    expect((await screen.findByLabelText("Tin nhắn") as HTMLTextAreaElement).disabled).toBe(true);
    api.set("GET /api/v1/intake/workflows/:id/details", fixture("details:new"));
    await user.click(await button("Cuộc hội thoại mới"));
    await waitFor(() => expect((screen.getByLabelText("Tin nhắn") as HTMLTextAreaElement).disabled).toBe(false));
  });
  it("restores a turn that was still running before a reload", async () => {
    const waiting = chat("clarify"); waiting.pending_turn = "11111111-1111-4111-8111-111111111111"; waiting.pending_message = { text: "Câu đang xử lý", revision: 3 };
    await openWorkflow("/chat", waiting); await see("Chưa xác định được kết quả gửi");
    await button("Thử lại tin trước");
  });
  it.each([[1, "ready", "đang soạn"], [1, "warming", "đang khởi động"], [5, "ready", "đối chiếu nguồn"], [20, "ready", "Vẫn đang xử lý"], [40, "ready", "Dừng chờ"]])("words %i seconds of waiting (%s)", async (seconds, state, words) => {
    const { waitingText } = await import("./IntakeChat"); expect(waitingText(seconds as number, state as string)).toContain(words);
  });
});

describe("UC-02 voice intake", () => {
  const heard = (patch = {}) => ({ workflow_id: start, revision: 3, error_code: null, retry_allowed: true, emergency_text: null,
    hints: [{ kind: "NAME", heard: "panadon", in_catalog: false, options: ["Panadol Extra", "Panadol Cảm Cúm"] }, { kind: "NAME", heard: "vascam", in_catalog: true, options: [] }],
    draft: { draft_id: "d1", raw_transcript: "tôi uống panadon và vascam 500 mg", text: "tôi uống panadon và vascam 500 mg", confidence_score: 0.4, language: "vi", unsure_numbers: ["500", "50"] }, ...patch });
  const wav = () => { const value = new File([new Uint8Array(64)], "noi.wav", { type: "audio/wav" }); value.arrayBuffer = async () => new Uint8Array(64).buffer; return value; };
  it("turns a recording into a transcript that is sent only after review", async () => {
    const { api, user } = await openWorkflow("/chat?mode=voice", fixture("details:new"), { "POST /api/v1/intake/voice": heard(), "POST /api/v1/intake/voice/edit": { ...heard(), revision: 4 }, "POST /api/v1/intake/voice/submit": fixture("message:clarify") });
    await user.upload(await screen.findByLabelText("Tải âm thanh"), wav()).catch(() => undefined);
    fireEvent.change(screen.getByLabelText("Tải âm thanh"), { target: { files: [wav()] } });
    api.set("GET /api/v1/intake/workflows/:id/voice", heard());
    await user.click(await button("Chuyển thành văn bản"));
    await see("Mình nghe chưa rõ câu này"); await see("nghe chưa chắc (500 hay 50)"); await see("có tên này trong danh mục");
    expect(api.sent("POST", "/voice/submit")).toHaveLength(0);
    await user.click(await button("Panadol Extra")); await see("Bạn đã chọn Panadol Extra");
    await user.click(await button("Hoàn tác"));
    await user.click(await button("Không phải các tên này")); await see("chưa thấy tên này trong danh mục");
    fireEvent.change(screen.getByLabelText("Bản chép lời để gửi"), { target: { value: "tôi uống Panadol Extra" } });
    api.set("GET /api/v1/intake/workflows/:id/voice", (call: { path: string }) => ({ ...fixture("voice:none"), workflow_id: call.path.split("/")[5] }));
    api.set("GET /api/v1/intake/workflows/:id/details", chat("clarify"));
    await user.click(await button("Xác nhận và gửi"));
    await waitFor(() => expect(api.sent("POST", "/voice/edit")[0].body.text).toBe("tôi uống Panadol Extra"));
    expect(api.sent("POST", "/voice/submit")[0].body).toMatchObject({ draft_id: "d1", explicit_confirmation: true, revision: 4 });
  });
  it("discards a transcript", async () => {
    const { api, user } = await openWorkflow("/chat", fixture("details:new"), { "GET /api/v1/intake/workflows/:id/voice": heard({ emergency_text: "Gọi 115 ngay." }), "POST /api/v1/intake/voice/discard": heard() });
    await see("Gọi 115 ngay.");
    api.set("GET /api/v1/intake/workflows/:id/voice", { ...fixture("voice:none"), workflow_id: start });
    await user.click(await button("Bỏ bản chép lời này"));
    await waitFor(() => expect(screen.queryByLabelText("Bản chép lời để gửi")).toBeNull());
    expect(api.sent("POST", "/voice/discard")).toHaveLength(1);
  });
  it.each([["NO_SPEECH_DETECTED", "Chưa nghe rõ lời nói"], ["AUDIO_TOO_LONG", "dài quá 30 giây"], ["INVALID_AUDIO", "Không đọc được tệp âm thanh"], ["ASR_UNAVAILABLE", "Tạm thời chưa chuyển được"], ["OTHER", "Chưa nhận dạng được giọng nói"]])("explains %s", async (code, message) => {
    const { user } = await openWorkflow("/chat?mode=voice", fixture("details:new"), { "POST /api/v1/intake/voice": heard({ error_code: code, draft: null }) });
    fireEvent.change(await screen.findByLabelText("Tải âm thanh"), { target: { files: [wav()] } });
    await user.click(await button("Chuyển thành văn bản")); await see(message);
  });
  it("records with the microphone, converts to WAV and can cancel", async () => {
    let recorder: { onstop: () => void; ondataavailable: (event: unknown) => void } | undefined;
    vi.stubGlobal("navigator", Object.assign(Object.create(navigator), { mediaDevices: { getUserMedia: async () => ({ getTracks: () => [{ stop() {} }] }) } }));
    vi.stubGlobal("MediaRecorder", class { state = "inactive"; mimeType = "audio/webm"; onstop = () => {}; ondataavailable = (_: unknown) => {}; constructor() { recorder = this as never; }
      start() { this.state = "recording"; } stop() { this.state = "inactive"; this.ondataavailable({ data: Object.assign(new Blob(["abc"]), {}) }); this.onstop(); } });
    const samples = new Float32Array([0, 0.5, -1, 2]);
    vi.stubGlobal("AudioContext", class { state = "running"; createAnalyser() { return { fftSize: 0, getFloatTimeDomainData() {} }; } createMediaStreamSource() { return { connect() {}, disconnect() {} }; } resume = async () => {}; close = async () => {}; decodeAudioData = async () => ({ duration: 1 }); });
    vi.stubGlobal("OfflineAudioContext", class { destination = {}; createBufferSource() { return { connect() {}, start() {} }; } startRendering = async () => ({ getChannelData: () => samples }); });
    File.prototype.arrayBuffer = async () => new Uint8Array(8).buffer;
    const { api, user } = await openWorkflow("/chat?mode=voice", fixture("details:new"), { "POST /api/v1/intake/voice": heard() });
    await user.click(await button(/^Thu âm|Bắt đầu/)); await see("Đang thu âm… Bấm dừng khi nói xong.");
    await user.click(await button("Hủy thu âm")); await waitFor(() => expect(text()).not.toContain("Bấm dừng khi nói xong"));
    await user.click(await button(/^Thu âm|Bắt đầu/)); expect(recorder).toBeTruthy();
    await user.click(await button(/Dừng/)); await see("Đã thu âm");
    await user.click(await button("Chuyển thành văn bản"));
    await waitFor(() => expect(atob(api.sent("POST", "/api/v1/intake/voice")[0].body.audio_payload).slice(0, 4)).toBe("RIFF"));
  });
  it("explains a refused microphone", async () => {
    const { user } = await openWorkflow("/chat?mode=voice", fixture("details:new"));
    await user.click(await button(/^Thu âm|Bắt đầu/)); await see("Microphone chưa được cấp quyền hoặc không khả dụng");
  });
});
