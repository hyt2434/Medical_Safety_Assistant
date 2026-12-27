// @vitest-environment jsdom
import { cleanup, fireEvent } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { browser, button, fixture, Http, http, openWorkflow, screen, text, waitFor, within } from "../tests/unit/kit";

beforeEach(browser);
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals(); });
const see = (value: string | RegExp) => waitFor(() => { if (typeof value === "string") expect(text()).toContain(value); else expect(text()).toMatch(value); });
void [fireEvent, fixture, Http, http, openWorkflow, within, button];
import { render } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { useState } from "react";
import { api, ApiError, RequestStopped } from "./api";
import { acknowledge, chatDraft, clearChat, submission, track } from "./chatRecovery";
import { INSTRUCTION_RULE_VERSION, reviewInstruction, reviewStrength } from "./instructionFormatting";
import { InstructionReview } from "./InstructionReview";
import { StrengthReview } from "./StrengthReview";
import { MedicineSpelling, missingMedicineFields } from "./MedicineSpelling";
import { collectEvidence, EvidenceCrop, evidenceKey } from "./OcrEvidence";
import { VoiceActivity } from "./VoiceActivity";
import { MedicationCard } from "./MedicationCard";
import { workspaceFor, initials } from "./access";
import { isRecentDueDose } from "./reminderTiming";
import { Caregivers } from "./pages/Flows";
import { DemoProvider, formatDate } from "./state";
import type { Medicine } from "./state";
import { server, user as newUser } from "../tests/unit/kit";

const medicine = (patch: Partial<Medicine> = {}): Medicine => ({ id: "m", name: "Paracetamon", strength: "500mg", ingredient: "", instruction: "uóng sau ăn", time: "", verified: false, ...patch });

describe("API client", () => {
  it("maps errors, codes and an empty answer", async () => {
    server("", { "GET /a": http(409, "Xung đột", "STALE"), "GET /b": new Http(204, null), "GET /c": new Http(500, {}), "POST /d": { ok: true } });
    await expect(api("/a")).rejects.toMatchObject({ status: 409, code: "STALE", message: "Xung đột" }); expect(await api("/b")).toBeNull();
    await expect(api("/c")).rejects.toThrow("Không thể thực hiện yêu cầu"); expect(await api("/d", { method: "POST", body: new FormData() })).toEqual({ ok: true });
  });
  it("tells a timeout from a cancellation", async () => {
    server("", { "GET /slow": () => new Promise(done => setTimeout(() => done({}), 60)) });
    await expect(api("/slow", { timeoutMs: 10 })).rejects.toMatchObject({ reason: "timeout" }); const stop = new AbortController(); stop.abort();
    await expect(api("/slow", { signal: stop.signal })).rejects.toBeInstanceOf(RequestStopped); expect(new ApiError(1, "x").code).toBeUndefined();
  });
  it.each([[401, "auth:expired"], [403, "auth:refresh"]])("announces the status %i", async (status, name) => {
    const heard = vi.fn(); window.addEventListener(name as string, heard, { once: true }); server("", { "GET /x": http(status as number) }); await api("/x").catch(() => undefined); expect(heard).toHaveBeenCalledOnce();
  });
});

describe("Chat recovery", () => {
  it("reuses the key of the same text and blocks a second pending message", () => {
    const draft = chatDraft("p1"); draft.text = "a"; const first = submission(draft, "w", 1, "a")!; expect(submission(draft, "w", 1, "a")).toBe(first); expect(submission(draft, "w", 1, "b")).toBeNull();
    first.unknown = true; const next = submission(draft, "w", 2, "b")!; expect(next.key).not.toBe(first.key); acknowledge(draft, first); expect(draft.pending).toBe(next); draft.text = "b"; acknowledge(draft, next); expect(draft).toMatchObject({ text: "", pending: null });
  });
  it("restores only the identifiers after a reload", () => {
    const draft = chatDraft("p2"); sessionStorage.setItem("p2", "w"); track(draft, { workflow: "w", revision: 3, key: "11111111-1111-4111-8111-111111111111", text: "bí mật" }); expect(sessionStorage.getItem("p2:pending")).not.toContain("bí mật");
    chatDraft("other"); sessionStorage.setItem("p2:pending", JSON.stringify({ workflow: "w", revision: 3, key: "11111111-1111-4111-8111-111111111111" })); expect(chatDraft("p2").pending).toMatchObject({ workflow: "w", text: "" }); clearChat(); expect(sessionStorage.getItem("p2:pending")).toBeNull();
  });
});

describe("Prescription text rules", () => {
  it.each([["uóng 1 viên", "uống 1 viên"], ["Sáng:1 viên Tối:1 viên", "Sáng: 1 viên; Tối: 1 viên"], ["Uống ; sau ăn", "Uống sau ăn"]])("suggests %s → %s", (from, to) => { expect(reviewInstruction(from).suggestion).toBe(to); expect(INSTRUCTION_RULE_VERSION).toBeTruthy(); });
  it("never invents a unit", () => { expect(reviewInstruction("Sáng: 1; Tối: 1").missingUnit).toBe(true); expect(reviewInstruction("Sáng: 1 viên").missingUnit).toBe(false); });
  it.each([["5OOmg", null, true], ["500mg", "500 mg", false], ["500 mg", null, false], ["5mg+10mg", "5 mg + 10 mg", false]])("formats the strength %s", (from, to, ambiguous) => expect(reviewStrength(from as string)).toEqual({ suggestion: to, ambiguous }));
  it("lists the fields that are still unknown", () => expect(missingMedicineFields(medicine({ name: "chưa rõ", strength: "", instruction: "x" })).map(field => field.key)).toEqual(["name", "strength"]));
});

function Editable({ of, start }: { of: typeof InstructionReview; start: Medicine }) { const [value, set] = useState(start), Part = of; return <><Part medicine={value} onChange={set} /><output>{value.name}|{value.strength}|{value.instruction}|{String(value.verified)}</output></>; }
describe("Suggestions change nothing until they are chosen", () => {
  it("applies, undoes and dismisses an instruction", async () => {
    const user = newUser(); render(<Editable of={InstructionReview} start={medicine({ verified: true })} />); expect(document.querySelector("output")!.textContent).toContain("uóng sau ăn|true"); await user.click(await button("Áp dụng cách trình bày")); await see("uống sau ăn|false"); await user.click(await button("Hoàn tác chỉnh cách dùng")); await see("|uóng sau ăn|"); cleanup();
    render(<Editable of={InstructionReview} start={medicine({ instruction: "uóng Sáng: 1" })} />); await user.click(await button("Giữ nguyên cách dùng")); await see("Chưa rõ đơn vị");
  });
  it("applies and undoes a strength format", async () => {
    const user = newUser(); render(<Editable of={StrengthReview} start={medicine()} />); await user.click(await button("Áp dụng định dạng")); await see("|500 mg|"); await user.click(await button(/Hoàn tác/)); await see("|500mg|"); cleanup();
    render(<Editable of={StrengthReview} start={medicine()} />); await user.click(await button("Giữ nguyên hàm lượng")); cleanup(); render(<Editable of={StrengthReview} start={medicine({ strength: "5OOmg" })} />); await see("ký tự dễ nhầm với số");
  });
  it("offers a spelling from the catalogue", async () => {
    const user = newUser(), mock = server("patient"); render(<Editable of={MedicineSpelling} start={medicine()} />); await user.click(await button("Dùng tên Paracetamol")); await see("Paracetamol|500mg"); await user.click(await button("Hoàn tác đổi tên")); await see("Paracetamon|500mg"); cleanup();
    render(<Editable of={MedicineSpelling} start={medicine({ name: "Paracetamo" })} />); await user.click(await button("Giữ nguyên tên")); cleanup(); mock.set("GET /api/reference/medication-spelling", http(500)); render(<Editable of={MedicineSpelling} start={medicine()} />); await see("Chưa tải được gợi ý");
  });
});

describe("OCR evidence, voice level, cards", () => {
  const box = { left: 10, top: 10, right: 60, bottom: 30 }, field = { box, min_confidence: 40, low_confidence: true, match: "exact" as const };
  const entry = { entry_version_id: "v1", confirmed: false, medication: { name_raw: "Loral" } };
  it("pairs entries with their page area only when the counts agree", () => {
    expect(Object.keys(collectEvidence(new Set(), [entry], [{ field_evidence: { name_raw: field } }], [100, 100], "blob:x"))).toEqual([evidenceKey(entry)]); expect(collectEvidence(new Set(), [entry], [], [100, 100], "x")).toEqual({}); expect(collectEvidence(new Set(["v1"]), [entry], [{}], [100, 100], "x")).toEqual({});
  });
  it("crops the page around the words", () => {
    const evidence = { image: "blob:x", size: [100, 100] as [number, number], fields: { name_raw: field }, original: {} }; const { container } = render(<><EvidenceCrop evidence={evidence} field="name_raw" label="Tên thuốc" /><EvidenceCrop evidence={evidence} field="dose_raw" label="Liều" /></>); expect(container.querySelectorAll(".ocr-evidence")).toHaveLength(1); expect(container.querySelector(".is-low")).toBeTruthy();
    expect(render(<EvidenceCrop evidence={{ ...evidence, size: [5, 5], fields: { name_raw: { ...field, box: { left: 80, top: 80, right: 90, bottom: 90 } } } }} field="name_raw" label="x" />).container.innerHTML).toBe("");
  });
  it("shows the microphone level or says it cannot", async () => {
    vi.stubGlobal("AudioContext", class { state = "running"; createAnalyser() { return { fftSize: 0, getFloatTimeDomainData(samples: Float32Array) { samples.fill(0.1); } }; } createMediaStreamSource() { return { connect() {}, disconnect() {} }; } resume = async () => {}; close = async () => {}; });
    render(<VoiceActivity stream={{} as MediaStream} />); await waitFor(() => expect([...document.querySelectorAll<HTMLElement>(".voice-wave span")].at(-1)!.style.height).not.toBe("2px")); cleanup(); vi.stubGlobal("AudioContext", undefined); render(<VoiceActivity stream={{} as MediaStream} />); await see("Không hiển thị được sóng âm");
  });
  it("shows only the catalogue fields it has", () => { expect(render(<MedicationCard block={{ type: "medication_card" }} />).container.innerHTML).toBe(""); render(<MedicationCard block={{ type: "medication_card", name: "Loral", content_review: "APPROVED" }} />); expect(text()).not.toContain("chưa thẩm định"); });
  it("knows a dose that is due now", () => { const now = Date.now(), dose = { schedule_id: "s", name: "x", time: "", scheduled_for: new Date(now - 60000).toISOString(), status: "PENDING", record_id: null, due: true, reminder_enabled: true } as const; expect(isRecentDueDose(dose, now)).toBe(true); expect(isRecentDueDose(dose, now + 3600001)).toBe(false); expect(isRecentDueDose({ ...dose, reminder_enabled: false }, now)).toBe(false); });
  it("maps roles to workspaces", () => { expect([workspaceFor("patient"), workspaceFor("hcp"), workspaceFor("medical_reviewer"), workspaceFor("admin"), workspaceFor("technical_support")]).toEqual(["/dashboard", "/hcp", "/reviewer", "/admin", "/staff"]); expect(initials("Trần Thị Mai").length).toBeGreaterThan(0); expect(formatDate("2026-12-27T05:00:00Z")).toContain("2026"); });
  it("keeps caregiver invitations on this device", async () => {
    server("patient"); const user = newUser(); render(<MemoryRouter><DemoProvider><Caregivers /></DemoProvider></MemoryRouter>); await user.type(screen.getByLabelText("Email / số liên hệ"), "con@example.com"); await user.selectOptions(screen.getByLabelText("Thời hạn"), "7"); await user.click(screen.getAllByRole("checkbox")[0]); await user.click(await button("Lưu lời mời")); await see("con@example.com"); await see("Chưa gửi"); await user.click(await button("Thu hồi")); expect(text()).not.toContain("con@example.com");
  });
});
