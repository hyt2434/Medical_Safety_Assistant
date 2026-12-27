import { afterEach, beforeEach, expect, test, vi } from "vitest";
import * as client from "./api";
import { ApiError, api, invalidateRequests } from "./api";

const fetching = vi.fn();
const reply = (status: number, body?: unknown) => new Response(body === undefined ? null : JSON.stringify(body), { status });
/** A request that only ends when it is aborted. */
const hanging = (_: string, init: RequestInit) => new Promise((_resolve, reject) => init.signal!.addEventListener("abort", () => reject(new Error("aborted"))));
let events: string[];

beforeEach(() => {
  events = [];
  fetching.mockReset().mockImplementation(async () => reply(200, {}));
  vi.stubGlobal("fetch", fetching);
  vi.stubGlobal("window", { dispatchEvent: (event: Event) => events.push(event.type) });
});
afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers(); });

test("JSON is sent with its type and the session cookie, a file without a type", async () => {
  await api("/x", { method: "POST", body: "{}" });
  expect(fetching.mock.calls[0][1]).toMatchObject({ credentials: "include", headers: { "Content-Type": "application/json" } });
  await api("/x", { method: "POST", body: new FormData() });
  expect(fetching.mock.calls[1][1].headers).toEqual({});
});

test("an empty answer is null", async () => {
  fetching.mockResolvedValue(reply(204));
  expect(await api("/x")).toBeNull();
});

test.each([
  [409, { error: { message: "Đã thay đổi", code: "CONFLICT" } }, "Đã thay đổi", "CONFLICT"],
  [400, { detail: "Sai dữ liệu", code: "BAD" }, "Sai dữ liệu", "BAD"],
  [500, undefined, "Không thể thực hiện yêu cầu", undefined],
])("status %i keeps the server's explanation", async (status, body, message, code) => {
  fetching.mockResolvedValue(reply(status, body));
  const error = await api("/x").catch(reason => reason);
  expect(error).toBeInstanceOf(ApiError);
  expect(error).toMatchObject({ status, message, code });
});

test.each([
  [401, "/api/v1/profile", ["auth:expired"]], [401, "/api/auth/login", []], [401, "/api/auth/me", []],
  [403, "/api/v1/profile", ["auth:refresh"]], [403, "/api/auth/me", []], [404, "/api/v1/profile", []],
])("status %i on %s announces %j", async (status, path, expected) => {
  fetching.mockResolvedValue(reply(status, {}));
  await expect(api(path)).rejects.toBeInstanceOf(ApiError);
  expect(events).toEqual(expected);
});

test("a slow request stops at its time limit", async () => {
  vi.useFakeTimers();
  fetching.mockImplementation(hanging);
  const result = api("/x", { timeoutMs: 1000 }).catch(reason => reason);
  await vi.advanceTimersByTimeAsync(1000);
  expect(await result).toMatchObject({ name: "RequestStopped", reason: "timeout" });
});

test("a request can be cancelled before or while it runs", async () => {
  fetching.mockImplementation(hanging);
  const controller = new AbortController();
  const running = api("/x", { signal: controller.signal }).catch(reason => reason);
  controller.abort();
  expect(await running).toMatchObject({ reason: "cancelled" });
  fetching.mockImplementation(async () => reply(200, {}));
  await expect(api("/x", { signal: controller.signal })).rejects.toMatchObject({ reason: "cancelled" });
});

test("an answer for the previous account is dropped", async () => {
  fetching.mockImplementation(async () => { invalidateRequests(); return reply(200, { secret: 1 }); });
  await expect(api("/x")).rejects.toMatchObject({ reason: "cancelled" });
});

test("a network failure is passed on", async () => {
  fetching.mockRejectedValue(new TypeError("offline"));
  await expect(api("/x")).rejects.toThrow("offline");
});

const dose = { schedule_id: "s", scheduled_for: "t" } as client.DoseOccurrence;
const body = {} as never;
test.each<[string, () => Promise<unknown>, string, string, unknown?]>([
  ["profile", () => client.profileApi.get(), "GET", "/api/v1/profile"],
  ["save profile", () => client.profileApi.save("allergies", body), "PUT", "/api/v1/profile/allergies"],
  ["cabinet", () => client.cabinetApi.list(), "GET", "/api/v1/cabinet"],
  ["add to cabinet", () => client.cabinetApi.add(body), "POST", "/api/v1/cabinet"],
  ["update cabinet", () => client.cabinetApi.update("1", body), "PUT", "/api/v1/cabinet/1"],
  ["remove from cabinet", () => client.cabinetApi.remove("1"), "DELETE", "/api/v1/cabinet/1"],
  ["history without empty filters", () => client.historyApi.list({ q: "a b", kind: "" }), "GET", "/api/v1/history?q=a+b"],
  ["medicine history", () => client.historyApi.medication("1"), "GET", "/api/v1/history/medications/1"],
  ["assessment history", () => client.historyApi.assessment("1"), "GET", "/api/v1/history/assessments/1"],
  ["summaries", () => client.summaryApi.overview(), "GET", "/api/v1/summaries"],
  ["summary", () => client.summaryApi.get("1"), "GET", "/api/v1/summaries/1"],
  ["summary draft", () => client.summaryApi.draft(), "POST", "/api/v1/summaries/draft"],
  ["confirm summary", () => client.summaryApi.confirm(body), "POST", "/api/v1/summaries/confirm"],
  ["shares", () => client.sharingApi.list(), "GET", "/api/v1/summary-shares"],
  ["share", () => client.sharingApi.share(body), "POST", "/api/v1/summary-shares"],
  ["revoke share", () => client.sharingApi.revoke("1"), "POST", "/api/v1/summary-shares/1/revoke"],
  ["shared patients", () => client.sharingApi.patients(), "GET", "/api/v1/hcp/patients"],
  ["shared summary", () => client.sharingApi.patientSummary("1"), "GET", "/api/v1/hcp/patients/1/summary"],
  ["rename", () => client.accountApi.rename("A"), "PATCH", "/api/auth/me", { fullName: "A" }],
  ["change password", () => client.accountApi.changePassword("old", "new"), "POST", "/api/auth/password", { currentPassword: "old", newPassword: "new" }],
  ["staff", () => client.accountApi.staff(), "GET", "/api/admin/staff"],
  ["create account", () => client.accountApi.create(body), "POST", "/api/admin/accounts"],
  ["lock account", () => client.accountApi.lock("1", true), "PUT", "/api/admin/accounts/1/lock", { locked: true }],
  ["reset password", () => client.accountApi.resetPassword("1"), "POST", "/api/admin/accounts/1/reset-password"],
  ["my tickets", () => client.supportApi.mine(), "GET", "/api/v1/support/tickets"],
  ["ticket queue", () => client.supportApi.queue(), "GET", "/api/v1/support/queue"],
  ["assignments", () => client.supportApi.assignments(), "GET", "/api/v1/support/assignments"],
  ["report issue", () => client.supportApi.report(body), "POST", "/api/v1/support/tickets"],
  ["ticket", () => client.supportApi.detail("1"), "GET", "/api/v1/support/tickets/1"],
  ["reply", () => client.supportApi.reply("1", body), "POST", "/api/v1/support/tickets/1/messages"],
  ["close ticket", () => client.supportApi.close("1"), "POST", "/api/v1/support/tickets/1/close"],
  ["assign ticket", () => client.supportApi.assign("1", "s"), "PUT", "/api/v1/support/tickets/1/assignee", { staff_id: "s" }],
  ["review summary", () => client.reviewApi.summary(), "GET", "/api/v1/reference-review/summary"],
  ["review records", () => client.reviewApi.records({ q: "a", status: "", unmapped: true, page: 2 }), "GET", "/api/v1/reference-review/records?q=a&unmapped=true&page=2"],
  ["review record", () => client.reviewApi.record("a/b"), "GET", "/api/v1/reference-review/records/a%2Fb"],
  ["review decision", () => client.reviewApi.decide("1", body), "POST", "/api/v1/reference-review/records/1/decisions"],
  ["review history", () => client.reviewApi.history(2), "GET", "/api/v1/reference-review/history?page=2"],
  ["clinicians", () => client.hcpApi.providers(), "GET", "/api/v1/hcp/providers"],
  ["cases", () => client.hcpApi.cases(), "GET", "/api/v1/hcp/cases"],
  ["my cases", () => client.hcpApi.cases(true), "GET", "/api/v1/hcp/cases/mine"],
  ["case", () => client.hcpApi.detail("1"), "GET", "/api/v1/hcp/cases/1"],
  ["request review", () => client.hcpApi.create(body), "POST", "/api/v1/hcp/cases"],
  ["withdraw", () => client.hcpApi.withdraw("1"), "POST", "/api/v1/hcp/cases/1/withdraw"],
  ["case message", () => client.hcpApi.message("1", "hi"), "POST", "/api/v1/hcp/cases/1/messages", { text: "hi" }],
  ["case review", () => client.hcpApi.review("1", "OK", "n"), "POST", "/api/v1/hcp/cases/1/review", { decision: "OK", notes: "n" }],
  ["medicines to schedule", () => client.remindersApi.entries(), "GET", "/api/v1/reminders/entries"],
  ["schedules", () => client.remindersApi.schedules(), "GET", "/api/v1/reminders/schedules"],
  ["create schedule", () => client.remindersApi.create(body), "POST", "/api/v1/reminders/schedules"],
  ["reminder switch", () => client.remindersApi.reminder("1", false), "PUT", "/api/v1/reminders/schedules/1/reminder", { enabled: false }],
  ["activate", () => client.remindersApi.activate("1"), "POST", "/api/v1/reminders/schedules/1/activate"],
  ["today", () => client.remindersApi.today(), "GET", "/api/v1/reminders/today"],
  ["dose history", () => client.remindersApi.history(), "GET", "/api/v1/reminders/history?days=7"],
  ["adherence", () => client.remindersApi.adherence(), "GET", "/api/v1/reminders/adherence?days=7"],
  ["record dose", () => client.remindersApi.dose(dose, "TAKEN"), "POST", "/api/v1/reminders/doses", { schedule_id: "s", scheduled_for: "t", status: "TAKEN" }],
  ["correct dose", () => client.remindersApi.dose({ ...dose, record_id: "r" } as client.DoseOccurrence, "SKIPPED"), "POST", "/api/v1/reminders/doses",
    { schedule_id: "s", scheduled_for: "t", status: "SKIPPED", supersedes: "r" }],
])("%s", async (_name, call, method, path, sent) => {
  await call();
  const [url, init] = fetching.mock.calls[0];
  expect([init.method ?? "GET", url]).toEqual([method, path]);
  if (sent) expect(JSON.parse(init.body)).toEqual(sent);
});
