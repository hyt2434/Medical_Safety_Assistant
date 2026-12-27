import type { Browser, Page } from "@playwright/test";
import { test, expect, call, clock, confirmedMedicines, DOMESIM, HATACIL, keepOpen, newAccount, patient, providerId, schedule, signIn, staff, waitingCase } from "./helpers";

/** A patient with two confirmed medicines and a schedule for each of `medicines`, on the reminders page. */
async function scheduled(browser: Browser, medicines = [HATACIL], times = ["08:00"], assess = true) {
  const { account, page } = await patient(browser);
  const confirmed = await confirmedMedicines(page, [HATACIL, DOMESIM], { times, assess });
  const entries = confirmed.filter((entry) => medicines.some(({ name }) => name === entry.name)), schedules = [];
  for (const entry of entries) schedules.push(await schedule(page, entry.id, times));
  await page.goto("/reminders");
  await expect(page.getByRole("heading", { name: entries[0].name })).toBeVisible();
  return { account, page, entries, schedules };
}
const button = (page: Page, name: string) => page.getByRole("button", { name, exact: true });
async function fillRequest(page: Page, times?: string) {
  await button(page, "Gửi chuyên gia").click();
  if (times) await page.getByLabel("Giờ dùng đề xuất (HH:MM, phân cách bằng dấu phẩy)").fill(times);
  await page.getByLabel("Chuyên gia nhận ca").selectOption({ label: "Lê Minh An" });
  await page.getByRole("checkbox").check();
}
async function clinicianOpens(browser: Browser, id: string) {
  const page = await staff(browser, "hcp");
  await page.goto(`/hcp/case/${id}`);
  await expect(page.getByRole("heading", { name: "Kết quả rà soát" })).toBeVisible();
  return page;
}
async function review(page: Page, decision: string, notes: string) {
  await page.getByRole("combobox", { name: "Quyết định" }).selectOption(decision);
  await page.getByLabel("Nhận định chuyên môn").fill(notes);
  await button(page, "Lưu kết quả rà soát").click();
  const label = { APPROVED: "Đồng ý", CHANGES_REQUESTED: "Cần chỉnh sửa", REJECTED: "Không đồng ý" }[decision];
  await expect(page.getByText(`${label} ${notes}`, { exact: true })).toBeVisible();
}

// UC-04 Arrange HCP Review
test("a schedule is sent to the chosen clinician", { tag: ["@UC-04", "@F-04.0", "@real-api"] }, async ({ browser }) => {
  const { page } = await scheduled(browser);
  await fillRequest(page);
  await button(page, "Gửi ca cho chuyên gia").click();
  await expect(page.getByText("Đã gửi ca. Chờ kết quả rà soát.")).toBeVisible();
  const [row] = await call(page, "GET", "/api/v1/hcp/cases/mine");
  const clinician = await clinicianOpens(browser, row.id);
  await expect(clinician.getByRole("main")).toContainText("Nghiêm trọng Tương tác thuốc: DOMESIM 20 mg và Hatacil 500");
});

test("the latest safety check is sent from the results section and followed there", { tag: ["@UC-04", "@F-04.0", "@real-api"] }, async ({ browser }) => {
  const { page } = await patient(browser);
  await confirmedMedicines(page, [HATACIL, DOMESIM]);
  await page.goto("/review-request");
  await expect(page.getByRole("main")).toContainText("DOMESIM 20 mg, Hatacil 500");
  await page.getByLabel("Chuyên gia nhận ca").selectOption({ label: "Lê Minh An" });
  await page.getByRole("checkbox").check();
  await button(page, "Gửi ca cho chuyên gia").click();
  await expect(page).toHaveURL(/\/review-tracking$/);
  await expect(button(page, "Rút yêu cầu")).toBeVisible();
  const [row] = await call(page, "GET", "/api/v1/hcp/cases/mine");
  expect(row.case_type).toBe("SAFETY");
  const clinician = await clinicianOpens(browser, row.id);
  await expect(clinician.getByRole("main")).toContainText("Nghiêm trọng Tương tác thuốc: DOMESIM 20 mg và Hatacil 500");
  await button(page, "Rút yêu cầu").click();
  await expect(button(page, "Rút yêu cầu")).toHaveCount(0);
  await call(clinician, "GET", `/api/v1/hcp/cases/${row.id}`, undefined, 403);
});

test("without a finished safety check there is nothing to send", { tag: ["@UC-04", "@F-04.2", "@real-api"] }, async ({ browser }) => {
  const { page } = await patient(browser);
  await page.goto("/review-request");
  await expect(page.getByRole("heading", { name: "Chưa có kết quả đánh giá" })).toBeVisible();
  await page.goto("/review-tracking");
  await expect(page.getByText("Chưa gửi ca nào.")).toBeVisible();
});

test("nothing is sent without the patient's consent", { tag: ["@UC-04", "@F-04.1", "@real-api"] }, async ({ browser }) => {
  const { page, schedules } = await scheduled(browser);
  await fillRequest(page);
  await page.getByRole("checkbox").uncheck();
  await expect(button(page, "Gửi ca cho chuyên gia")).toBeDisabled();
  const body = { kind: "SCHEDULE", schedule_id: schedules[0].id, times: ["08:00"], dose_raw: "1 viên", hcp_id: await providerId(page), consent: false };
  expect((await page.request.post("/api/v1/hcp/cases", { data: body })).ok()).toBe(false);
  expect(await call(page, "GET", "/api/v1/hcp/cases/mine")).toEqual([]);
});

test("without an active clinician no request can be sent", { tag: ["@UC-04", "@F-04.2", "@real-api"] }, async ({ browser }) => {
  const { page } = await scheduled(browser), admin = await staff(browser, "admin");
  const clinicians = await call<{ id: string }[]>(page, "GET", "/api/v1/hcp/providers");
  const lock = async (locked: boolean) => { for (const { id } of clinicians) await call(admin, "PUT", `/api/admin/accounts/${id}/lock`, { locked }); };
  await lock(true);
  try {
    await button(page, "Gửi chuyên gia").click();
    await expect(page.getByText("Chưa có chuyên gia khả dụng.")).toBeVisible();
    await expect(button(page, "Gửi ca cho chuyên gia")).toBeDisabled();
  } finally { await lock(false); }
});

test("a second request for the same medicine is refused", { tag: ["@UC-04", "@F-04.3", "@real-api"] }, async ({ browser }) => {
  const { page, schedule: saved } = await waitingCase(browser, ["09:00"]);
  await page.goto("/reminders");
  await expect(page.getByRole("region", { name: "Lịch đề xuất" })).toContainText("09:00");
  await expect(button(page, "Gửi chuyên gia")).toHaveCount(0);
  await call(page, "POST", "/api/v1/hcp/cases", { kind: "SCHEDULE", schedule_id: saved.id, times: ["10:00"], dose_raw: "1 viên", hcp_id: await providerId(page), consent: true }, 409);
});

test("a clinician who became unavailable is refused and the request stays open", { tag: ["@UC-04", "@F-04.4", "@real-api"] }, async ({ browser }) => {
  const clinician = await newAccount(browser, "hcp"), admin = await staff(browser, "admin"), { page } = await scheduled(browser);
  await fillRequest(page);
  await page.getByLabel("Chuyên gia nhận ca").selectOption({ label: clinician.name });
  await call(admin, "PUT", `/api/admin/accounts/${clinician.id}/lock`, { locked: true });
  await button(page, "Gửi ca cho chuyên gia").click();
  await expect(page.getByRole("alert")).toBeVisible();
  await expect(page.getByLabel("Chuyên gia nhận ca")).toBeVisible();
  expect(await call(page, "GET", "/api/v1/hcp/cases/mine")).toEqual([]);
});

// UC-05 Review Medication Safety Case
test("an approved schedule is activated by the patient", { tag: ["@UC-05", "@F-05.0", "@UC-06", "@F-06.0", "@real-api"] }, async ({ browser }) => {
  const { page, request } = await waitingCase(browser);
  await review(await clinicianOpens(browser, request.id), "APPROVED", "Đồng ý với lịch này");
  await page.goto("/reminders");
  await button(page, "Kích hoạt lịch đã duyệt").click();
  await expect(button(page, "Tắt nhắc")).toBeVisible();
});

test("the clinician asks for more information", { tag: ["@UC-05", "@F-05.1", "@real-api"] }, async ({ browser }) => {
  const { page, request } = await waitingCase(browser);
  await review(await clinicianOpens(browser, request.id), "CHANGES_REQUESTED", "Cần thêm kết quả xét nghiệm");
  await page.goto("/reminders");
  await expect(page.getByRole("main")).toContainText("Cần thêm kết quả xét nghiệm");
  await expect(button(page, "Kích hoạt lịch đã duyệt")).toHaveCount(0);
});

test("questions and follow-ups stay in the case", { tag: ["@UC-05", "@F-05.2", "@real-api"] }, async ({ browser }) => {
  const { page, request } = await waitingCase(browser), clinician = await clinicianOpens(browser, request.id);
  await clinician.getByLabel("Tin nhắn", { exact: true }).fill("Bạn có uống thuốc khác không?");
  await button(clinician, "Gửi tin nhắn").click();
  await expect(clinician.getByText("Bạn có uống thuốc khác không?")).toBeVisible();
  await page.goto("/reminders");
  await button(page, "Xem trao đổi").click();
  await expect(page.getByText("Bạn có uống thuốc khác không?")).toBeVisible();
  await page.getByLabel("Tin nhắn cho chuyên gia").fill("Tôi chỉ uống thuốc này");
  await button(page, "Gửi tin nhắn").click();
  await expect(page.getByText("Tôi chỉ uống thuốc này")).toBeVisible();
  await clinician.reload();
  await expect(clinician.getByText("Tôi chỉ uống thuốc này")).toBeVisible();
});

test("a case without a decision stays in the queue and off the reminders", { tag: ["@UC-05", "@F-05.3", "@real-api"] }, async ({ browser }) => {
  const { page, request } = await waitingCase(browser), clinician = await clinicianOpens(browser, request.id);
  await clinician.getByRole("link", { name: "Hàng đợi" }).first().click().catch(() => clinician.goto("/hcp/queue"));
  await expect(clinician.locator(`a[href="/hcp/case/${request.id}"]`)).toBeVisible();
  await page.goto("/reminders");
  await expect(page.getByRole("region", { name: "Lịch đề xuất" })).toContainText("Chờ rà soát");
  await expect(button(page, "Kích hoạt lịch đã duyệt")).toHaveCount(0);
});

test("a rejected proposal cannot be activated", { tag: ["@UC-05", "@F-05.4", "@real-api"] }, async ({ browser }) => {
  const { page, request } = await waitingCase(browser, ["09:00"]);
  await review(await clinicianOpens(browser, request.id), "REJECTED", "Không đổi giờ dùng");
  await page.goto("/reminders");
  await expect(page.getByRole("main")).toContainText("Không đổi giờ dùng");
  await expect(button(page, "Kích hoạt lịch đã duyệt")).toHaveCount(0);
  expect((await page.request.post(`/api/v1/reminders/schedules/${request.schedule_id}/activate`)).status()).toBe(409);
});

test("a clinician without the assignment cannot read or decide", { tag: ["@UC-05", "@F-05.5", "@real-api"] }, async ({ browser }) => {
  const { page, request } = await waitingCase(browser), other = await signIn(browser, await newAccount(browser, "hcp"));
  await call(other, "GET", `/api/v1/hcp/cases/${request.id}`, undefined, 403);
  const decision = { data: { decision: "APPROVED", notes: "Không được giao" } };
  for (const person of [other, page]) expect((await person.request.post(`/api/v1/hcp/cases/${request.id}/review`, decision)).status()).toBe(403);
  await other.goto(`/hcp/case/${request.id}`);
  await expect(other.locator(".notice--warning")).toBeVisible();
  await expect(other.getByRole("main")).not.toContainText("Hatacil 500");
});

// UC-06 Set Up Medication Reminders
async function scheduleForm(browser: Browser, times: string) {
  const { page } = await patient(browser);
  await confirmedMedicines(page, [HATACIL]);
  await page.goto("/reminders/new");
  await page.getByLabel("Thuốc đã xác nhận").selectOption({ label: "Hatacil 500" });
  await page.getByLabel("Giờ dùng (HH:MM, phân cách bằng dấu phẩy)").fill(times);
  await page.getByRole("checkbox").check();
  await button(page, "Lưu lịch dùng thuốc").click();
  return page;
}
test("a schedule is copied from the confirmed instructions", { tag: ["@UC-06", "@F-06.0", "@real-api"] }, async ({ browser }) => {
  const page = await scheduleForm(browser, "08:00");
  await expect(page).toHaveURL("/reminders");
  await expect(page.getByRole("main")).toContainText("1 viên");
  await expect(button(page, "Bật nhắc")).toBeVisible();
});

test("times that differ from the confirmed instructions are refused", { tag: ["@UC-06", "@F-06.1", "@real-api"] }, async ({ browser }) => {
  const page = await scheduleForm(browser, "8h");
  await expect(page.getByRole("alert")).toContainText("HH:MM");
  await page.getByLabel("Giờ dùng (HH:MM, phân cách bằng dấu phẩy)").fill("21:00");
  await button(page, "Lưu lịch dùng thuốc").click();
  await expect(page.getByRole("alert")).not.toContainText("HH:MM");
  await expect(page).toHaveURL("/reminders/new");
  expect(await call(page, "GET", "/api/v1/reminders/schedules")).toEqual([]);
});

test("a patient without confirmed medicines is told to enter them first", { tag: ["@UC-06", "@F-06.1", "@real-api"] }, async ({ browser }) => {
  const { page } = await patient(browser);
  await page.goto("/reminders/new");
  await expect(page.getByText("Chưa có thuốc đã xác nhận")).toBeVisible();
  await expect(button(page, "Lưu lịch dùng thuốc")).toBeDisabled();
});

test("new timing goes to the clinician and the current schedule stays", { tag: ["@UC-06", "@F-06.2", "@UC-07", "@F-07.2", "@real-api"] }, async ({ browser }) => {
  const { page } = await scheduled(browser);
  await fillRequest(page, "07:30");
  await button(page, "Gửi ca cho chuyên gia").click();
  await expect(page.getByRole("region", { name: "Lịch đề xuất" })).toContainText("07:30");
  const [current] = await call(page, "GET", "/api/v1/reminders/schedules");
  expect(current.schedule_details.times).toEqual(["08:00"]);
});

test("a severe interaction keeps new reminders off until a clinician approves", { tag: ["@UC-06", "@F-06.3", "@UC-03", "@F-03.3", "@real-api"] }, async ({ browser }) => {
  const { page, schedules } = await scheduled(browser, [HATACIL, DOMESIM]);
  await button(page, "Bật nhắc").first().click();
  await expect(page.getByText("Lịch này cần chuyên gia phê duyệt trước khi bật nhắc.")).toBeVisible();
  for (const row of schedules) await call(page, "PUT", `/api/v1/reminders/schedules/${row.id}/reminder`, { enabled: true }, 409);
  await expect(button(page, "Tắt nhắc")).toHaveCount(0);
});

test("a reminder waits for the safety check", { tag: ["@UC-06", "@F-06.4", "@real-api"] }, async ({ browser }) => {
  const { page } = await scheduled(browser, [HATACIL], ["08:00"], false);
  await button(page, "Bật nhắc").click();
  await expect(page.locator(".notice--warning")).toBeVisible();
  await expect(button(page, "Bật nhắc")).toBeVisible();
});

// UC-07 Manage Medication Reminders
async function active(browser: Browser) {
  const { page, request } = await waitingCase(browser);
  await review(await clinicianOpens(browser, request.id), "APPROVED", "Đồng ý");
  await call(page, "POST", `/api/v1/reminders/schedules/${request.schedule_id}/activate`);
  await page.goto("/reminders");
  await expect(button(page, "Tắt nhắc")).toBeVisible();
  return page;
}
test("a reminder is switched off and on again", { tag: ["@UC-07", "@F-07.0", "@F-07.1", "@real-api"] }, async ({ browser }) => {
  const page = await active(browser);
  await button(page, "Tắt nhắc").click();
  await expect(button(page, "Bật nhắc")).toBeVisible();
  await page.reload();
  await button(page, "Bật nhắc").click();
  await expect(button(page, "Tắt nhắc")).toBeVisible();
});

test("a switched-off reminder keeps its verified schedule", { tag: ["@UC-07", "@F-07.1", "@real-api"] }, async ({ browser }) => {
  const page = await active(browser);
  await button(page, "Tắt nhắc").click();
  await expect(button(page, "Bật nhắc")).toBeVisible();
  const [row] = await call(page, "GET", "/api/v1/reminders/schedules");
  expect(row).toMatchObject({ reminder_enabled: false, verification_status: "HCP_VERIFIED", schedule_details: { times: ["08:00"] } });
});

test("a withdrawn change leaves the schedule as it was", { tag: ["@UC-07", "@F-07.3", "@real-api"] }, async ({ browser }) => {
  const { page } = await waitingCase(browser, ["09:00"]);
  await page.goto("/reminders");
  await button(page, "Rút yêu cầu").click();
  await expect(page.getByRole("region", { name: "Lịch đề xuất" })).toHaveCount(0);
  await expect(button(page, "Gửi chuyên gia")).toBeVisible();
  const [row] = await call(page, "GET", "/api/v1/reminders/schedules");
  expect(row.schedule_details.times).toEqual(["08:00"]);
});

test("the reminder of another patient cannot be changed", { tag: ["@UC-07", "@F-07.3", "@real-api"] }, async ({ browser }) => {
  const [owner, other] = [await scheduled(browser), await patient(browser)];
  const response = await other.page.request.put(`/api/v1/reminders/schedules/${owner.schedules[0].id}/reminder`, { data: { enabled: false } });
  expect([403, 404]).toContain(response.status());
});

// UC-08 Record Dose Status and UC-09 View Adherence History. Doses exist from the moment a schedule is
// confirmed, so one patient waits for a dose due in the next minutes and the scenarios share it. A dose enters
// the adherence rate 60 minutes after its time: the rate itself is checked in the tests of module5_reminders.
test.describe("recorded doses", () => {
  test.describe.configure({ mode: "serial" });
  let page: Page, due: string;
  test.beforeAll(async ({ browser }) => {
    test.setTimeout(240_000);
    due = clock(2);
    ({ page } = await scheduled(browser, [HATACIL, DOMESIM], [due]));
    keepOpen(page);
  });
  test.afterAll(() => page?.context().close());
  const dose = (name: string) => page.locator(".list-row").filter({ hasText: name });
  /** The status of each dose on the server; two rows for one dose would show as a different length. */
  const recorded = async () => {
    const rows = await call(page, "GET", "/api/v1/reminders/history?days=7");
    expect(rows).toHaveLength(2);
    return Object.fromEntries(rows.map((row: { name: string; status: string }) => [row.name, row.status]));
  };

  test("a dose that is not due cannot be recorded", { tag: ["@UC-08", "@F-08.3", "@real-api"] }, async () => {
    const [row] = await call(page, "GET", "/api/v1/reminders/today");
    expect(row.due).toBe(false);
    await expect(dose("Hatacil 500").getByRole("button", { name: "Đã uống" })).toBeDisabled();
    await call(page, "POST", "/api/v1/reminders/doses", { schedule_id: row.schedule_id, scheduled_for: row.scheduled_for, status: "TAKEN" }, 409);
  });
  test("a due dose without an answer stays open and is not counted yet", { tag: ["@UC-08", "@F-08.2", "@UC-09", "@F-09.2", "@real-api"] }, async () => {
    test.setTimeout(240_000);
    await expect.poll(async () => (await call(page, "GET", "/api/v1/reminders/today"))[0].due, { timeout: 180_000, intervals: [3_000] }).toBe(true);
    await page.goto("/dose-history");
    await expect(page.getByText("Chưa có dữ liệu")).toBeVisible();
    await expect(dose("Hatacil 500")).toContainText("Chưa ghi nhận");
    expect(await recorded()).toEqual({ "Hatacil 500": "PENDING", "DOMESIM 20 mg": "PENDING" });
  });
  test("a taken dose is recorded once", { tag: ["@UC-08", "@F-08.0", "@real-api"] }, async () => {
    await page.goto("/reminders");
    await dose("Hatacil 500").getByRole("button", { name: "Đã uống" }).click();
    await expect(dose("Hatacil 500").getByRole("button", { name: "Đã uống" })).toBeDisabled();
    await expect.poll(recorded).toEqual({ "Hatacil 500": "TAKEN", "DOMESIM 20 mg": "PENDING" });
  });
  test("a wrong record is corrected without counting twice", { tag: ["@UC-08", "@F-08.1", "@real-api"] }, async () => {
    await dose("Hatacil 500").getByRole("button", { name: "Bỏ qua" }).click();
    await expect.poll(async () => (await recorded())["Hatacil 500"]).toBe("SKIPPED");
    await dose("Hatacil 500").getByRole("button", { name: "Đã uống" }).click();
    await expect.poll(async () => (await recorded())["Hatacil 500"]).toBe("TAKEN");
  });
  test("a forgotten dose is recorded as missed", { tag: ["@UC-08", "@F-08.0", "@real-api"] }, async () => {
    await dose("DOMESIM 20 mg").getByRole("button", { name: "Đã quên" }).click();
    await expect(dose("DOMESIM 20 mg").locator(".badge")).toHaveText("Đã quên");
  });
  test("the history shows the recorded doses", { tag: ["@UC-09", "@F-09.0", "@real-api"] }, async () => {
    await page.goto("/dose-history");
    await expect(dose("Hatacil 500").locator(".badge")).toHaveText("Đã uống");
    await expect(dose("DOMESIM 20 mg").locator(".badge")).toHaveText("Đã quên");
  });
  test("a dose is corrected in the history", { tag: ["@UC-09", "@F-09.0", "@UC-08", "@F-08.1", "@real-api"] }, async () => {
    await dose("DOMESIM 20 mg").getByRole("button", { name: "Đã uống" }).click();
    await expect(dose("DOMESIM 20 mg").locator(".badge")).toHaveText("Đã uống");
    expect(await recorded()).toEqual({ "Hatacil 500": "TAKEN", "DOMESIM 20 mg": "TAKEN" });
  });
});

test("a history without doses says so", { tag: ["@UC-09", "@F-09.1", "@real-api"] }, async ({ browser }) => {
  const { page } = await patient(browser);
  await page.goto("/dose-history");
  await expect(page.getByText("Chưa có liều dùng trong khoảng thời gian này.")).toBeVisible();
  await expect(page.getByRole("main")).toContainText("Chưa có dữ liệu");
});

test("the dose history needs the patient's session", { tag: ["@UC-09", "@F-09.2", "@real-api"] }, async ({ browser }) => {
  const { page } = await patient(browser);
  await call(page, "POST", "/api/auth/logout", undefined, 204);
  await page.goto("/dose-history");
  await expect(page).toHaveURL("/login");
  await call(page, "GET", "/api/v1/reminders/history?days=7", undefined, 401);
});
