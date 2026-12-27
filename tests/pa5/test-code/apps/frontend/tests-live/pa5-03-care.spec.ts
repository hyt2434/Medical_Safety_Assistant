import { test, expect, tc, actual, shot, as, signIn, newPerson, ok, refused, prescription, scheduleCall, entryId, hcpId, sendSchedule,
  approvedSchedule, nextMinute, until, MAJOR, ADHERENCE_FILE, type Person } from "./pa5.helpers";
import { randomUUID } from "node:crypto";
import { readFileSync } from "node:fs";
import type { Browser } from "@playwright/test";

// UC-04 Arrange HCP Review ... UC-09 View Adherence History
const TIMES = ["08:00", "20:00"];
const MED = MAJOR[0];
/** Patient with a confirmed, assessed prescription and an own schedule that is still off. */
async function withSchedule(browser: Browser) {
  const p = await newPerson(browser); const wf = await prescription(p, MAJOR);
  return { p, wf, schedule: await ok(scheduleCall(p, entryId(wf, MED), TIMES), 201) };
}
const openForm = async (p: Person) => { await p.page.goto("/reminders"); await p.page.getByRole("button", { name: "Gửi chuyên gia", exact: true }).click(); };
const schedules = (p: Person) => ok(p.api.get("/api/v1/reminders/schedules"));
const mine = (p: Person) => ok(p.api.get("/api/v1/hcp/cases/mine"));

tc("TC04-01", async ({ browser }) => {
  const { p } = await withSchedule(browser); await openForm(p);
  await p.page.getByLabel("Chuyên gia nhận ca").selectOption({ label: "Lê Minh An" });
  const send = p.page.getByRole("button", { name: "Gửi ca cho chuyên gia" }); await expect(send).toBeDisabled();
  await p.page.getByRole("checkbox").check(); await shot(p.page, "consent", true); await send.click();
  await expect(p.page.getByText("Đã gửi ca. Chờ kết quả rà soát.")).toBeVisible();
  await expect(p.page.getByRole("region", { name: "Lịch đề xuất" })).toContainText("Chờ rà soát"); await shot(p.page, "case-sent", true);
  const cases = await mine(p); expect(cases).toHaveLength(1); expect(cases[0].status).toBe("OPEN");
  actual("The case was created with status OPEN and the proposal shows \"Chờ rà soát\".");
});
tc("TC04-02", async ({ browser }) => {
  const { p, schedule } = await withSchedule(browser); await openForm(p);
  await p.page.getByLabel("Chuyên gia nhận ca").selectOption({ label: "Lê Minh An" });
  await expect(p.page.getByRole("button", { name: "Gửi ca cho chuyên gia" })).toBeDisabled(); await shot(p.page, "no-consent", true);
  const data = { kind: "SCHEDULE", schedule_id: schedule.id, hcp_id: await hcpId(p) };
  await refused(p.api.post("/api/v1/hcp/cases", { data }), 422); await refused(p.api.post("/api/v1/hcp/cases", { data: { ...data, consent: false } }), 422);
  expect(await mine(p)).toHaveLength(0); actual("The button stayed disabled; the API returned 422 without consent and stored no case.");
});
tc("TC04-03", async ({ browser }) => {
  const { p, schedule } = await withSchedule(browser);
  const answer = await refused(p.api.post("/api/v1/hcp/cases", { data: { kind: "SCHEDULE", schedule_id: schedule.id, hcp_id: randomUUID(), consent: true } }), 403, 404, 409, 422);
  expect(await mine(p)).toHaveLength(0); actual(`The unknown provider was refused (${answer.status()}); no case was stored.`);
});
tc("TC04-04", async ({ browser }) => {
  const p = await newPerson(browser); await prescription(p, MAJOR, { assess: false }); const hcp_id = await hcpId(p);
  const unknown = await refused(p.api.post("/api/v1/hcp/cases", { data: { kind: "SAFETY", assessment_id: randomUUID(), hcp_id, consent: true } }), 403, 404, 409, 422);
  await refused(p.api.post("/api/v1/hcp/cases", { data: { kind: "SAFETY", hcp_id, consent: true } }), 422);
  expect(await mine(p)).toHaveLength(0); actual(`Without a completed assessment the request was refused (${unknown.status()} and 422).`);
});
tc("TC04-05", async ({ browser }) => {
  const { p, schedule } = await withSchedule(browser); await sendSchedule(p, schedule); await p.page.goto("/reminders");
  const card = p.page.locator(".card").filter({ has: p.page.getByRole("heading", { name: "Ca đã gửi" }) });
  await expect(card).toContainText("SCHEDULE · OPEN"); await shot(p.page, "own-case", true);
  actual("\"Ca đã gửi\" lists the case as SCHEDULE · OPEN.");
});
tc("TC04-06", async ({ browser }) => {
  const { p, schedule } = await withSchedule(browser); await sendSchedule(p, schedule);
  const again = await refused(p.api.post("/api/v1/hcp/cases", { data: { kind: "SCHEDULE", schedule_id: schedule.id, hcp_id: await hcpId(p), consent: true } }), 409);
  expect((await mine(p)).filter((c: { status: string }) => c.status === "OPEN")).toHaveLength(1);
  actual(`The second request returned ${again.status()}; one case is open.`);
});
tc("TC04-07", async ({ browser }) => {
  const { p, schedule } = await withSchedule(browser); await sendSchedule(p, schedule); await p.page.goto("/reminders");
  await p.page.getByRole("button", { name: "Rút yêu cầu", exact: true }).click(); await expect(p.page.getByText(/SCHEDULE · CANCELLED/)).toBeVisible();
  const [row] = await schedules(p); expect(row.schedule_details.times).toEqual(TIMES); expect(row.verification_status).toBe("PATIENT_CONFIRMED");
  await shot(p.page, "withdrawn", true); actual("The case became CANCELLED; the schedule kept 08:00, 20:00 and PATIENT_CONFIRMED.");
});

tc("TC04-08", async ({ browser }) => {
  const { p, schedule } = await withSchedule(browser); const times = (n: number) => Array.from({ length: n }, (_, i) => i < 24 ? `${String(i).padStart(2, "0")}:00` : "00:30");
  const request = async (list: string[]) => p.api.post("/api/v1/hcp/cases", { data: { kind: "SCHEDULE", schedule_id: schedule.id, hcp_id: await hcpId(p), consent: true, times: list } });
  await refused(request(times(25)), 422); await refused(request([]), 422); expect(await mine(p)).toHaveLength(0);
  await ok(request(times(24)), 201); const cases = await mine(p); expect(cases).toHaveLength(1); expect(cases[0].status).toBe("OPEN");
  const [row] = await schedules(p); expect(row.pending_proposal.schedule_details.times).toHaveLength(24); expect(row.schedule_details.times).toEqual(TIMES);
  await p.page.goto("/reminders"); await expect(p.page.getByRole("region", { name: "Lịch đề xuất" })).toContainText("23:00"); await shot(p.page, "proposal-24-times", true);
  actual("25 and 0 times returned 422 and stored nothing; 24 times returned 201 and are shown in the proposal; the current schedule kept 08:00 and 20:00.");
});

// ---------- UC-05 ----------
tc("TC05-01", async ({ browser }) => {
  const { p, schedule } = await withSchedule(browser); const sent = await sendSchedule(p, schedule);
  const { page } = await as(browser, "hcp"); await page.goto("/hcp/queue"); await shot(page, "queue");
  await page.locator(`a[href="/hcp/case/${sent.id}"]`).click(); await expect(page.getByRole("heading", { name: /SCHEDULE · OPEN/ })).toBeVisible();
  await expect(page.getByText(`${MED} · 1 viên · 08:00, 20:00 · Asia/Ho_Chi_Minh`)).toBeVisible(); await expect(page.getByText(/MAJOR:/).first()).toBeVisible();
  await expect(page.getByRole("heading", { name: "Trao đổi trong ca" })).toBeVisible(); await shot(page, "case-detail", true);
  actual("The case shows the proposed schedule, both medicines, the MAJOR finding and the conversation.");
});
tc("TC05-02", async ({ browser }) => {
  const { p, schedule } = await withSchedule(browser); const sent = await sendSchedule(p, schedule);
  const { page } = await as(browser, "hcp"); await page.goto(`/hcp/case/${sent.id}`);
  await page.getByRole("combobox", { name: "Quyết định", exact: true }).selectOption({ label: "Chấp thuận" });
  await page.getByLabel("Nhận định chuyên môn").fill("Đồng ý, theo dõi đau cơ."); await page.getByRole("button", { name: "Lưu kết quả rà soát" }).click();
  await expect(page.getByText("APPROVED: Đồng ý, theo dõi đau cơ.")).toBeVisible(); await shot(page, "approved", true);
  await p.page.goto("/reminders"); await expect(p.page.getByText("Đồng ý, theo dõi đau cơ.")).toBeVisible(); await shot(p.page, "patient-view", true);
  actual("The outcome APPROVED and its notes were stored and shown to the patient.");
});
tc("TC05-03", async ({ browser }) => {
  const { p, schedule } = await withSchedule(browser); const sent = await sendSchedule(p, schedule); const { page, api } = await as(browser, "hcp");
  await ok(api.post(`/api/v1/hcp/cases/${sent.id}/review`, { data: { decision: "CHANGES_REQUESTED", notes: "Tách giờ uống" } }), 201);
  await page.goto(`/hcp/case/${sent.id}`); await expect(page.getByText("CHANGES_REQUESTED: Tách giờ uống")).toBeVisible();
  await expect(page.getByRole("button", { name: "Lưu kết quả rà soát" })).toHaveCount(0); await shot(page, "no-second-form", true);
  const second = await refused(api.post(`/api/v1/hcp/cases/${sent.id}/review`, { data: { decision: "REJECTED", notes: "x" } }), 409);
  expect((await ok(api.get(`/api/v1/hcp/cases/${sent.id}`))).outcomes).toHaveLength(1);
  actual(`The form was hidden after the outcome; a second outcome returned ${second.status()} and one outcome is stored.`);
});
tc("TC05-04", async ({ browser }) => {
  const { p, schedule } = await withSchedule(browser); const sent = await sendSchedule(p, schedule);
  const other = await signIn(browser, "multi.demo@example.com", "Multi-role-2026"); await ok(other.api.post("/api/auth/switch-context", { data: { context: "hcp" } }));
  const answer = await refused(other.api.get(`/api/v1/hcp/cases/${sent.id}`), 403, 404);
  await refused(other.api.post(`/api/v1/hcp/cases/${sent.id}/messages`, { data: { text: "x" } }), 403, 404);
  await other.page.goto(`/hcp/case/${sent.id}`); await expect(other.page.getByRole("heading", { name: "Chi tiết ca chuyên gia" })).toBeVisible();
  await expect(other.page.getByText(MED)).toHaveCount(0); await shot(other.page, "denied"); actual(`Another HCP received ${answer.status()} and saw no case data.`);
});
tc("TC05-05", async ({ browser }) => {
  const { p, schedule } = await withSchedule(browser); const sent = await sendSchedule(p, schedule); const hcp = await as(browser, "hcp");
  await hcp.page.goto(`/hcp/case/${sent.id}`); await hcp.page.getByLabel("Tin nhắn", { exact: true }).fill("Bạn uống lúc mấy giờ?");
  await hcp.page.getByRole("button", { name: "Gửi tin nhắn", exact: true }).click(); await expect(hcp.page.getByText("Bạn uống lúc mấy giờ?")).toBeVisible();
  await p.page.goto("/reminders"); await p.page.getByRole("button", { name: "Xem trao đổi" }).click(); await expect(p.page.getByText("Bạn uống lúc mấy giờ?")).toBeVisible();
  await p.page.getByLabel("Tin nhắn cho chuyên gia").fill("Sáng 8 giờ ạ"); await p.page.getByRole("button", { name: "Gửi tin nhắn", exact: true }).click();
  await expect(p.page.getByText("Sáng 8 giờ ạ")).toBeVisible(); await shot(p.page, "patient-reply", true);
  await hcp.page.reload(); await expect(hcp.page.getByText("Sáng 8 giờ ạ")).toBeVisible(); await shot(hcp.page, "hcp-conversation", true);
  actual("Both messages were stored in the same case and visible to both users.");
});
tc("TC05-06", async ({ browser }) => {
  const { p, wf, schedule } = await withSchedule(browser); const plan = await sendSchedule(p, schedule);
  const assessment_id = wf.assessment_id ?? (await ok(p.api.get(`/api/v1/intake/workflows/${wf.workflow_id}/details`))).assessment.id;
  const safety = await ok(p.api.post("/api/v1/hcp/cases", { data: { kind: "SAFETY", assessment_id, hcp_id: await hcpId(p), consent: true } }), 201);
  const { page } = await as(browser, "hcp"); await page.goto("/hcp/assessment"); await expect(page.locator(`a[href="/hcp/case/${safety.id}"]`)).toBeVisible();
  await expect(page.locator(`a[href="/hcp/case/${plan.id}"]`)).toHaveCount(0); await shot(page, "safety-queue");
  actual("The SAFETY case was listed and the SCHEDULE case was not.");
});
tc("TC05-07", async ({ browser }) => {
  const { p, schedule } = await withSchedule(browser); const sent = await sendSchedule(p, schedule);
  const send = (text: string) => p.api.post(`/api/v1/hcp/cases/${sent.id}/messages`, { data: { text } });
  await refused(send("   "), 422); await refused(send("a".repeat(5001)), 422); await ok(send("a".repeat(5000)), 201);
  expect((await ok(p.api.get(`/api/v1/hcp/cases/${sent.id}`))).messages).toHaveLength(1);
  actual("Blank and 5,001 characters returned 422; 5,000 characters returned 201; one message is stored.");
});

// ---------- UC-06 ----------
const TIME_LABEL = "Giờ dùng (HH:MM, phân cách bằng dấu phẩy)";
async function editor(p: Person, times: string) {
  await p.page.goto("/reminders/new"); const entries = p.page.getByLabel("Thuốc đã xác nhận");
  await expect(entries.locator("option", { hasText: MED })).toBeAttached(); await entries.selectOption({ label: MED });
  await expect(p.page.getByLabel("Liều trên toa")).toHaveValue("1 viên"); await p.page.getByLabel(TIME_LABEL).fill(times); await p.page.getByRole("checkbox").check();
}
tc("TC06-01", async ({ browser }) => {
  const p = await newPerson(browser); await prescription(p, MAJOR); await editor(p, "08:00, 20:00"); await shot(p.page, "schedule-form", true);
  await p.page.getByRole("button", { name: "Lưu lịch dùng thuốc" }).click(); await expect(p.page).toHaveURL(/\/reminders$/);
  await expect(p.page.getByText(/PATIENT_CONFIRMED/)).toBeVisible(); await expect(p.page.getByRole("button", { name: "Bật nhắc", exact: true })).toBeVisible();
  await shot(p.page, "schedule-saved", true); actual("The schedule 08:00, 20:00 was stored as PATIENT_CONFIRMED with the reminder off.");
});
tc("TC06-03", async ({ browser }) => {
  const { p, schedule } = await withSchedule(browser);
  const answer = await refused(p.api.put(`/api/v1/reminders/schedules/${schedule.id}/reminder`, { data: { enabled: true } }), 409);
  expect((await answer.json()).error.code).toBe("HCP_REVIEW_REQUIRED"); await p.page.goto("/reminders");
  await p.page.getByRole("button", { name: "Bật nhắc", exact: true }).click(); await expect(p.page.getByLabel("Chuyên gia nhận ca")).toBeVisible();
  await shot(p.page, "hcp-review-required", true); actual("The API returned 409 HCP_REVIEW_REQUIRED and the page opened the form for sending the schedule to an HCP.");
});
tc("TC06-04", async ({ browser }) => {
  const { p, schedule } = await withSchedule(browser); const sent = await sendSchedule(p, schedule); const hcp = await as(browser, "hcp");
  await ok(hcp.api.post(`/api/v1/hcp/cases/${sent.id}/review`, { data: { decision: "APPROVED", notes: "Đồng ý." } }), 201);
  await p.page.goto("/reminders"); await p.page.getByRole("button", { name: "Kích hoạt lịch đã duyệt" }).click();
  await expect(p.page.getByText(/HCP_VERIFIED/)).toBeVisible(); await expect(p.page.getByRole("button", { name: "Tắt nhắc", exact: true })).toBeVisible();
  await shot(p.page, "activated", true); expect((await mine(p))[0].status).toBe("CLOSED"); actual("The schedule became HCP_VERIFIED, the reminder was turned on and the case is CLOSED.");
});
tc("TC06-05", async ({ browser }) => {
  const p = await newPerson(browser); const wf = await prescription(p, MAJOR, { timing: "uống lúc 00:00 và 23:59" }); await editor(p, "8:00");
  await p.page.getByRole("button", { name: "Lưu lịch dùng thuốc" }).click(); const alert = p.page.locator("main").getByRole("alert"); await expect(alert).toContainText("HH:MM");
  await shot(p.page, "invalid-time", true); for (const time of ["8:00", "24:00", "23:60", "25:00"]) await refused(scheduleCall(p, entryId(wf, MED), [time]), 422);
  await ok(scheduleCall(p, entryId(wf, MED), ["00:00", "23:59"]), 201);
  actual("The form showed the HH:MM rule; 8:00, 24:00, 23:60 and 25:00 returned 422; 00:00 and 23:59 were accepted.");
});
tc("TC06-06", async ({ browser }) => {
  const p = await newPerson(browser); const wf = await prescription(p, MAJOR); const old = entryId(wf, MED);
  let next = await ok(p.api.post(`/api/v1/intake/workflows/${wf.workflow_id}/revise`, { data: { revision: wf.revision } }));
  const entry = next.entries.find((e: { medication: { name_raw: string } }) => e.medication.name_raw === MED);
  next = await ok(p.api.post("/api/v1/intake/entries/edit", { data: { workflow_id: next.workflow_id, revision: next.revision, entry_version_id: entry.entry_version_id,
    medication: { ...entry.medication, dose_raw: "2 viên", administrations: [{ timing_raw: "uống lúc 08:00 và 20:00", dose_raw: "2 viên", timing_slots_raw: [] }] } } }));
  await ok(p.api.post("/api/v1/intake/confirm", { data: { workflow_id: next.workflow_id, revision: next.revision, request_key: randomUUID(), explicit_confirmation: true } }));
  const answer = await refused(scheduleCall(p, old, TIMES), 404, 409); expect(await schedules(p)).toHaveLength(0);
  actual(`The outdated version was refused (${answer.status()}); no schedule was stored.`);
});
tc("TC06-07", async ({ browser }) => {
  const p = await newPerson(browser); const wf = await prescription(p, MAJOR);
  for (const timezone of ["Asia", "Hanoi", "", "Asia/Hanoi "]) await refused(scheduleCall(p, entryId(wf, MED), TIMES, { timezone }), 422);
  expect(await schedules(p)).toHaveLength(0); actual("Each invalid time zone returned 422; no server error occurred and no schedule was stored.");
});

// ---------- UC-07 ----------
const active = async (browser: Browser) => { const p = await newPerson(browser); return { p, ...(await approvedSchedule(browser, p, MAJOR, TIMES, "uống lúc 08:00 và 20:00, hoặc 21:00")) }; };
const toggle = (p: Person, name: "Tắt nhắc" | "Bật nhắc") => p.page.getByRole("button", { name, exact: true });
async function propose(p: Person, time: string) {
  await openForm(p); await p.page.getByLabel(/^Giờ dùng đề xuất/).fill(time); await p.page.getByLabel("Chuyên gia nhận ca").selectOption({ label: "Lê Minh An" });
  await p.page.getByRole("checkbox").check(); await p.page.getByRole("button", { name: "Gửi ca cho chuyên gia" }).click();
}
tc("TC07-01", async ({ browser }) => {
  const { p } = await active(browser); await p.page.goto("/reminders"); await shot(p.page, "enabled", true); await toggle(p, "Tắt nhắc").click(); await expect(toggle(p, "Bật nhắc")).toBeVisible();
  const [row] = await schedules(p); expect(row.reminder_enabled).toBe(false); expect(row.schedule_details.times).toEqual(TIMES); await shot(p.page, "disabled", true);
  actual("The reminder was turned off; the times 08:00, 20:00 were unchanged.");
});
tc("TC07-02", async ({ browser }) => {
  const { p } = await active(browser); await propose(p, "21:00"); await expect(p.page.getByRole("region", { name: "Lịch đề xuất" })).toContainText("21:00");
  await toggle(p, "Tắt nhắc").click(); await expect(toggle(p, "Bật nhắc")).toBeVisible(); await shot(p.page, "off-while-pending", true);
  const [row] = await schedules(p); expect(row.reminder_enabled).toBe(false); expect(row.pending_proposal).toBeTruthy(); actual("The reminder was turned off while the 21:00 proposal was still pending.");
});
tc("TC07-03", async ({ browser }) => {
  const { p } = await active(browser); await p.page.goto("/reminders"); await toggle(p, "Tắt nhắc").click(); await toggle(p, "Bật nhắc").click(); await expect(toggle(p, "Tắt nhắc")).toBeVisible();
  expect((await schedules(p))[0]).toMatchObject({ reminder_enabled: true, verification_status: "HCP_VERIFIED" }); await shot(p.page, "enabled-again", true); actual("The reminder was turned on again without a new review.");
});
tc("TC07-04", async ({ browser }) => {
  const { p } = await active(browser); await propose(p, "21:00"); await expect(p.page.getByText("Đã gửi ca. Chờ kết quả rà soát.")).toBeVisible();
  const area = p.page.getByRole("region", { name: "Lịch đề xuất" }); await expect(area).toContainText("21:00"); await expect(area).toContainText("Chờ rà soát"); await shot(p.page, "proposal", true);
  actual("The proposal shows 21:00 and \"Chờ rà soát\".");
});
tc("TC07-05", async ({ browser }) => {
  const { p, schedule } = await active(browser); await sendSchedule(p, schedule, { times: ["21:00"], dose_raw: "1 viên" }); await p.page.goto("/reminders");
  const card = p.page.locator(".card").filter({ has: p.page.getByRole("heading", { name: MED }) }); await expect(card).toContainText("08:00, 20:00"); await expect(card).toContainText("HCP_VERIFIED");
  await toggle(p, "Tắt nhắc").click(); await toggle(p, "Bật nhắc").click(); await expect(toggle(p, "Tắt nhắc")).toBeVisible(); await shot(p.page, "current-still-active", true);
  expect((await schedules(p))[0].schedule_details.times).toEqual(TIMES); actual("The current schedule stayed 08:00, 20:00, HCP_VERIFIED, and its reminder could be turned off and on.");
});
tc("TC07-06", async ({ browser }) => {
  const { p } = await active(browser); await openForm(p); await p.page.getByLabel(/^Giờ dùng đề xuất/).fill("21:00"); await p.page.goto("/dashboard"); await p.page.goto("/reminders");
  await expect(p.page.getByText(/08:00, 20:00 · Asia/)).toBeVisible(); await expect(p.page.getByRole("region", { name: "Lịch đề xuất" })).toHaveCount(0); expect(await mine(p)).toHaveLength(1);
  actual("The schedule still shows 08:00, 20:00; no proposal and no new case were stored.");
});
tc("TC07-07", async ({ browser }) => {
  const { p, schedule } = await active(browser); await propose(p, "24:00"); await expect(p.page.locator("main").getByRole("alert")).toContainText("HH:MM"); await shot(p.page, "invalid-proposal", true);
  await refused(p.api.post("/api/v1/hcp/cases", { data: { kind: "SCHEDULE", schedule_id: schedule.id, times: ["24:00"], hcp_id: await hcpId(p), consent: true } }), 422); expect(await mine(p)).toHaveLength(1);
  actual("The form showed the HH:MM rule; the API returned 422 for 24:00; no new case was stored.");
});

// ---------- UC-08 and UC-09 on one patient whose dose becomes due during the run ----------
test.describe("due dose", () => {
  test.describe.configure({ mode: "serial" });
  let account: Pick<Person, "email" | "password">, schedule: { id: string }, dose: ReturnType<typeof nextMinute>;
  const again = (browser: Browser) => signIn(browser, account.email, account.password);
  const today = async (p: Person) => ok(p.api.get("/api/v1/reminders/today"));
  const record = (p: Person, scheduled_for: string, status: string, extra = {}) => p.api.post("/api/v1/reminders/doses", { data: { schedule_id: schedule.id, scheduled_for, status, ...extra } });
  const row = (p: Person) => p.page.locator(".list-row").filter({ hasText: `${MED} · ${dose.time}` });

  tc("TC08-07", async ({ browser }) => {
    const p = await newPerson(browser); account = p; dose = nextMinute(1);
    ({ schedule } = await approvedSchedule(browser, p, MAJOR, [dose.time, "23:58"], `uống lúc ${dose.time} và 23:58`));
    const before = await ok(p.api.get("/api/v1/reminders/adherence")); await p.page.goto("/dashboard");
    await expect(p.page.getByText("Đến giờ dùng thuốc")).toHaveCount(0); await until(dose.due);
    const alert = p.page.locator(".dose-alert"); await expect(alert).toContainText("Đến giờ dùng thuốc", { timeout: 70000 }); await expect(alert).toContainText(MED);
    await expect(alert.getByRole("button", { name: /^Đã uống/ }).first()).toBeVisible(); await shot(p.page, "dose-alert");
    const after = await ok(p.api.get("/api/v1/reminders/adherence")); expect(after.total_due).toBe(before.total_due);
    actual(`At ${dose.time} the open dashboard showed "Đến giờ dùng thuốc" for ${MED} with its actions, without a reload.`);
  }, 240000);
  tc("TC09-04", async ({ browser }) => {
    const p = await again(browser); const stats = await ok(p.api.get("/api/v1/reminders/adherence")); const due = (await today(p)).find((d: { time: string }) => d.time === dose.time);
    expect(due).toMatchObject({ due: true, status: "PENDING" }); expect(stats).toMatchObject({ total_due: 0, taken: 0, rate: null }); await p.page.goto("/dose-history");
    await expect(p.page.getByText(/0 \/ 0 liều đến hạn · Chưa có dữ liệu/)).toBeVisible(); await shot(p.page, "grace-period", true);
    actual("The dose that became due minutes ago was PENDING and not counted: 0 / 0, no rate.");
  });
  tc("TC08-03", async ({ browser }) => {
    const p = await again(browser); const later = (await today(p)).find((d: { time: string }) => d.time === "23:58"); expect(later.due).toBe(false); await p.page.goto("/reminders");
    const future = p.page.locator(".list-row").filter({ hasText: `${MED} · 23:58` }); for (const name of ["Đã uống", "Bỏ qua", "Đã quên"]) await expect(future.getByRole("button", { name, exact: true })).toBeDisabled();
    await shot(p.page, "future-dose", true); const answer = await refused(record(p, later.scheduled_for, "TAKEN"), 409, 422); actual(`The buttons of the 23:58 dose were disabled; the API returned ${answer.status()}.`);
  });
  tc("TC08-04", async ({ browser }) => {
    const p = await again(browser); const answer = await refused(record(p, new Date(dose.due.getTime() - 86400000).toISOString(), "TAKEN"), 404, 409, 422); actual(`The dose of the day before the schedule existed was refused (${answer.status()}).`);
  });
  tc("TC08-01", async ({ browser }) => {
    const p = await again(browser); await p.page.goto("/reminders"); await row(p).getByRole("button", { name: "Đã uống", exact: true }).click(); await expect(row(p)).toContainText(/· Đã uống/);
    await shot(p.page, "taken", true); expect((await today(p)).find((d: { time: string }) => d.time === dose.time).status).toBe("TAKEN"); actual("The due dose was recorded as TAKEN and shown as \"Đã uống\".");
  });
  tc("TC08-06", async ({ browser }) => {
    const p = await again(browser); const at = (await today(p)).find((d: { time: string }) => d.time === dose.time).scheduled_for;
    const first = await record(p, at, "TAKEN"), second = await record(p, at, "TAKEN"); expect([200, 201, 409]).toContain(first.status()); expect(second.status()).toBe(first.status());
    if (first.ok()) expect((await first.json()).id).toBe((await second.json()).id);
    const rows = (await ok(p.api.get("/api/v1/reminders/history"))).filter((d: { time: string }) => d.time === dose.time); expect(rows).toHaveLength(1);
    actual(`Repeating the same record returned ${first.status()} twice${first.ok() ? " with the same record" : ""}; the history holds one dose.`);
  });
  tc("TC08-02", async ({ browser }) => {
    const p = await again(browser); await p.page.goto("/reminders"); await row(p).getByRole("button", { name: "Bỏ qua", exact: true }).click(); await expect(row(p)).toContainText(/· Bỏ qua/); await shot(p.page, "corrected", true);
    expect((await today(p)).find((d: { time: string }) => d.time === dose.time).status).toBe("SKIPPED"); actual("The record was corrected from TAKEN to SKIPPED and is shown as \"Bỏ qua\".");
  });
  tc("TC09-07", async ({ browser }) => {
    const p = await again(browser); await p.page.goto("/dose-history"); await expect(row(p)).toHaveCount(1); await expect(row(p)).toContainText("Bỏ qua"); await shot(p.page, "history", true);
    actual("The dose is listed once with its latest status \"Bỏ qua\".");
  });
  tc("TC09-06", async ({ browser }) => {
    const p = await again(browser); await p.page.goto("/dose-history"); await expect(row(p)).toHaveCount(1); await shot(p.page, "no-medicine-filter", true);
    const filter = p.page.locator("main").getByRole("combobox").or(p.page.locator("main").getByRole("textbox")).or(p.page.locator("main").getByRole("searchbox"));
    actual(`The page offers ${await filter.count()} filter controls; the doses of a single medicine cannot be selected.`); await expect(filter.first()).toBeVisible();
  });
});
tc("TC09-01", async ({ browser }) => {
  const old = JSON.parse(readFileSync(ADHERENCE_FILE, "utf8")); expect(Date.now() - Date.parse(old.due), "doses older than 60 minutes (pa5-00-prepare)").toBeGreaterThan(3600000);
  const p = await signIn(browser, old.email, old.password); await p.page.goto("/dose-history");
  const card = p.page.locator(".card").filter({ has: p.page.getByRole("heading", { name: "Tuân thủ 7 ngày" }) });
  await expect(card).toContainText("1 / 2 liều đến hạn · 50%"); await shot(p.page, "adherence", true);
  expect(await ok(p.api.get("/api/v1/reminders/adherence"))).toMatchObject({ taken: 1, total_due: 2, rate: 0.5 });
  actual("One taken and one skipped dose: the page shows \"1 / 2 liều đến hạn · 50%\", the same values as the API.");
});
tc("TC09-03", async ({ browser }) => {
  const { page } = await newPerson(browser); await page.goto("/dose-history"); await expect(page.getByText(/Chưa có dữ liệu/).first()).toBeVisible(); await expect(page.locator("main")).not.toContainText("0%");
  await shot(page, "no-schedules", true); actual("The page shows \"Chưa có dữ liệu\" and no 0%.");
});
tc("TC09-08", async ({ browser }) => {
  const { api } = await as(browser, "hcp"); for (const path of ["adherence", "history", "schedules"]) await refused(api.get(`/api/v1/reminders/${path}`), 403); actual("Adherence, history and schedules returned 403 for the HCP.");
});
