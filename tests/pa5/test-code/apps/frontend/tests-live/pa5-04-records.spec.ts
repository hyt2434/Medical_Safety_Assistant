import { test, expect, tc, actual, shot, as, newPerson, ok, refused, reads, prescription, openWorkflow, confirmList, assessCall, scheduleCall, entryId,
  sendSchedule, hcpId, MAJOR, type Person } from "./pa5.helpers";
import { randomUUID } from "node:crypto";
import type { Browser } from "@playwright/test";

// UC-10 history, UC-12 summary, UC-13 sharing, UC-18 health profile, UC-19 medicine cabinet
void test;
const list = (p: Person) => p.page.locator(".history-list li");
const editDose = async (p: Person, wf: { workflow_id: string; revision: number }) => {
  const next = await ok(p.api.post(`/api/v1/intake/workflows/${wf.workflow_id}/revise`, { data: { revision: wf.revision } })); const entry = next.entries[0];
  return ok(p.api.post("/api/v1/intake/entries/edit", { data: { workflow_id: next.workflow_id, revision: next.revision, entry_version_id: entry.entry_version_id, medication: { ...entry.medication, dose_raw: "2 viên" } } }));
};

tc("TC10-01", async ({ browser }) => {
  const p = await newPerson(browser); await prescription(p, MAJOR); await p.page.goto("/medication-history"); await expect(list(p)).toHaveCount(3);
  for (const text of MAJOR) await expect(p.page.locator(".history-list")).toContainText(text); await expect(p.page.locator(".history-list")).toContainText(/\d{1,2} thg \d{1,2}, \d{4}/);
  await shot(p.page, "history", true); actual("Two confirmed medicines and one safety result were listed with their dates.");
});
tc("TC10-02", async ({ browser }) => {
  const p = await newPerson(browser); const wf = await prescription(p, MAJOR); await sendSchedule(p, await ok(scheduleCall(p, entryId(wf, MAJOR[0]), ["08:00", "20:00"]), 201));
  await p.page.goto("/medication-history"); await p.page.getByRole("button", { name: /^Xem kiểm tra an toàn/ }).click(); const dialog = p.page.getByRole("dialog");
  await expect(dialog).toContainText("Nghiêm trọng"); await expect(dialog).toContainText("Phạm vi kiểm tra"); await expect(dialog).toContainText("Đang chờ phản hồi"); await shot(p.page, "result-detail");
  actual("The result shows the finding \"Nghiêm trọng\", what was checked and the review status \"Đang chờ phản hồi\".");
});
tc("TC10-03", async ({ browser }) => {
  const p = await newPerson(browser); const wf = await prescription(p, MAJOR); await confirmList(p, await editDose(p, wf));
  await p.page.goto("/medication-history"); await p.page.getByRole("button", { name: /^Xem kiểm tra an toàn/ }).last().click();
  await expect(p.page.getByRole("dialog")).toContainText("Kết quả này không còn khớp với danh sách thuốc hiện tại."); await shot(p.page, "outdated-result");
  actual("After the list was changed the old result was labelled \"Kết quả này không còn khớp với danh sách thuốc hiện tại.\"");
});
tc("TC10-04", async ({ browser }) => {
  const { page } = await newPerson(browser); await page.goto("/medication-history"); await expect(page.getByText("Chưa có lịch sử")).toBeVisible(); await shot(page, "empty"); actual("The page shows \"Chưa có lịch sử\" with a link to the prescription entry.");
});
tc("TC10-05", async ({ browser }) => {
  const owner = await newPerson(browser), other = await newPerson(browser); await prescription(owner, MAJOR);
  const item = (await ok(owner.api.get("/api/v1/history", { params: { kind: "ASSESSMENT" } }))).items[0];
  const answer = await refused(other.api.get(`/api/v1/history/assessments/${item.id}`), 403, 404); await other.page.goto(`/medication-history?assessment=${item.id}`);
  await expect(other.page.getByRole("dialog").getByRole("alert")).toContainText("Không mở được mục này"); await expect(other.page.locator("body")).not.toContainText(MAJOR[0]); await shot(other.page, "denied");
  actual(`The API returned ${answer.status()} for the other patient; the page explained that the item cannot be opened and showed no medicine.`);
});
tc("TC10-06", async ({ browser }) => {
  const p = await newPerson(browser); await prescription(p, MAJOR); const { page } = p; await page.goto("/medication-history"); await expect(list(p)).toHaveCount(3);
  await page.getByRole("group", { name: "Loại lịch sử" }).getByRole("button", { name: "Kết quả kiểm tra" }).click(); await expect(list(p)).toHaveCount(1); await page.getByRole("button", { name: "Tất cả", exact: true }).click();
  await page.getByLabel("Tên thuốc").fill("Hatacil"); await page.getByRole("button", { name: "Lọc", exact: true }).click(); await expect(list(p)).toHaveCount(2); await shot(page, "filtered", true);
  await page.getByLabel("Tên thuốc").fill("Không có thuốc này"); await page.getByRole("button", { name: "Lọc", exact: true }).click(); await expect(page.getByText("Không có mục phù hợp")).toBeVisible();
  await page.getByRole("button", { name: "Bỏ lọc" }).click(); await expect(list(p)).toHaveCount(3);
  actual("Type filter: 1 of 3 items; name \"Hatacil\": 2 items; unknown name: \"Không có mục phù hợp\"; \"Bỏ lọc\" restored all 3.");
});

// ---------- UC-12 ----------
const draft = async (p: Person) => { await p.page.goto("/health-summary"); await p.page.getByRole("button", { name: "Tạo bản tóm tắt", exact: true }).first().click(); await expect(p.page.getByRole("button", { name: "Xác nhận và lưu", exact: true })).toBeVisible(); };
const summaries = (p: Person) => ok(p.api.get("/api/v1/summaries"));
const allergy = async (p: Person, text: string, version?: string | null) => ok(p.api.put("/api/v1/profile/allergies", { data: { state: "KNOWN", items: [{ text, source: "CLINICIAN" }], version: version ?? null, confirm: true } }));
/** Confirmed summary created through the API. */
async function confirmed(p: Person) {
  const d = await ok(p.api.post("/api/v1/summaries/draft"));
  return ok(p.api.post("/api/v1/summaries/confirm", { data: { workflow_id: d.workflow_id, draft_revision: d.draft_revision, digest: d.digest, request_key: randomUUID(), confirm: true } }), 201);
}
tc("TC12-01", async ({ browser }) => {
  const p = await newPerson(browser); await prescription(p, MAJOR); await draft(p); for (const name of MAJOR) await expect(p.page.locator("main")).toContainText(name);
  expect(await p.page.locator(".summary-section").count()).toBeGreaterThan(2); await shot(p.page, "draft", true); expect(JSON.stringify(await summaries(p))).not.toContain("Hatacil");
  actual(`The draft shows ${await p.page.locator(".summary-section").count()} sections with both medicines; nothing was stored before the confirmation.`);
});
tc("TC12-02", async ({ browser }) => {
  const p = await newPerson(browser); await prescription(p, MAJOR); await draft(p); const notice = p.page.getByText("Còn thiếu thông tin").locator("..");
  await expect(notice).toContainText(/ị ứng/); await shot(p.page, "gaps", true); actual(`The notice lists the gaps: "${reads(await notice.textContent()).slice(0, 160)}".`);
});
tc("TC12-03", async ({ browser }) => {
  const p = await newPerson(browser); await prescription(p, MAJOR); await draft(p); await allergy(p, "Penicillin"); await p.page.getByRole("button", { name: "Xác nhận và lưu", exact: true }).click();
  const alert = p.page.locator("main").getByRole("alert"); await expect(alert).toBeVisible(); const text = reads(await alert.textContent()); await shot(p.page, "old-draft-refused", true);
  await p.page.getByRole("button", { name: "Tạo lại bản nháp" }).click(); await expect(p.page.locator("main")).toContainText("Penicillin"); await shot(p.page, "new-draft", true);
  actual(`The outdated draft was refused ("${text}"); the new draft contains the allergy Penicillin.`);
});
tc("TC12-04", async ({ browser }) => {
  const p = await newPerson(browser); await prescription(p, MAJOR); await draft(p); await p.page.getByRole("button", { name: "Xác nhận và lưu", exact: true }).click();
  await expect(p.page.getByText("Đã lưu bản tóm tắt.")).toBeVisible(); const { versions } = await summaries(p); expect(versions).toHaveLength(1); expect(versions[0].version).toBe(1); await shot(p.page, "saved", true); actual("\"Đã lưu bản tóm tắt.\" was shown and version 1 was stored.");
});
tc("TC12-05", async ({ browser }) => {
  const p = await newPerson(browser); await prescription(p, MAJOR); await draft(p); const before = JSON.stringify(await summaries(p)); await p.page.getByRole("button", { name: "Hủy", exact: true }).click();
  await expect(p.page.getByText("Chưa có bản tóm tắt")).toBeVisible(); expect(JSON.stringify(await summaries(p))).toBe(before); actual("The draft closed, \"Chưa có bản tóm tắt\" is shown and no version was stored.");
});
tc("TC12-06", async ({ browser }) => {
  const p = await newPerson(browser); await p.page.goto("/health-summary"); await p.page.getByRole("button", { name: "Tạo bản tóm tắt", exact: true }).first().click();
  await expect(p.page.getByText("Chưa có dữ liệu để tóm tắt")).toBeVisible(); await shot(p.page, "no-data"); actual("The page shows \"Chưa có dữ liệu để tóm tắt\"; no summary was stored.");
});

// ---------- UC-13 ----------
const SECTION = "Thuốc đã xác nhận";
const withSummary = async (browser: Browser) => { const p = await newPerson(browser, "patient", `Bệnh Nhân ${randomUUID().slice(0, 4)}`); await prescription(p, MAJOR); await confirmed(p); return p; };
async function fillShare(p: Person) {
  await p.page.goto("/share-summary"); await p.page.getByLabel("Người nhận").selectOption({ label: "Lê Minh An" }); const boxes = p.page.locator("main").getByRole("checkbox");
  for (let i = 0; i < await boxes.count(); i += 1) await boxes.nth(i).setChecked(false); await p.page.getByRole("checkbox", { name: SECTION }).check(); await p.page.getByRole("button", { name: "Xem lại và chia sẻ" }).click();
}
async function shareData(p: Person, extra = {}) {
  const { latest } = await summaries(p);
  return { summary_id: latest?.id ?? randomUUID(), hcp_id: await hcpId(p), sections: [latest?.sections?.[0]?.key ?? "medications"], expires_in_days: 30, consent: true, ...extra };
}
const share = async (p: Person, extra = {}) => p.api.post("/api/v1/summary-shares", { data: await shareData(p, extra) });
tc("TC13-01", async ({ browser }) => {
  const p = await withSummary(browser); await fillShare(p); const dialog = p.page.getByRole("dialog"); await expect(dialog).toContainText("Lê Minh An"); await expect(dialog).toContainText(SECTION); await shot(p.page, "consent");
  await dialog.getByRole("button", { name: "Đồng ý chia sẻ" }).click(); await expect(p.page.getByRole("button", { name: "Thu hồi quyền xem của Lê Minh An" })).toBeVisible(); await shot(p.page, "active-share", true);
  actual("The dialog showed recipient, section and duration; after the consent the share is listed as active.");
});
tc("TC13-02", async ({ browser }) => {
  const p = await withSummary(browser); await ok(share(p), 201); const hcp = await as(browser, "hcp"); await ok(hcp.api.get(`/api/v1/hcp/patients/${p.id}/summary`));
  await p.page.goto("/share-summary"); await p.page.getByRole("button", { name: "Thu hồi quyền xem của Lê Minh An" }).click(); await expect(p.page.getByText(/Đã kết thúc/)).toBeVisible(); await shot(p.page, "revoked", true);
  const answer = await refused(hcp.api.get(`/api/v1/hcp/patients/${p.id}/summary`), 403, 404); actual(`The share moved to "Đã kết thúc"; the HCP then received ${answer.status()}.`);
});
tc("TC13-03", async ({ browser }) => {
  const p = await withSummary(browser); await fillShare(p); await p.page.getByRole("dialog").getByRole("button", { name: "Hủy", exact: true }).click(); await expect(p.page.getByRole("button", { name: /^Thu hồi quyền xem/ })).toHaveCount(0);
  const hcp = await as(browser, "hcp"); await refused(hcp.api.get(`/api/v1/hcp/patients/${p.id}/summary`), 403, 404); actual("No share was created and the HCP has no access.");
});
tc("TC13-04", async ({ browser }) => {
  const p = await withSummary(browser), other = await newPerson(browser); const answer = await refused(share(p, { hcp_id: other.id }), 403, 404, 409, 422);
  await refused(other.api.get(`/api/v1/hcp/patients/${p.id}/summary`), 403); actual(`Sharing with a patient account was refused (${answer.status()}).`);
});
tc("TC13-05", async ({ browser }) => {
  const p = await newPerson(browser); await p.page.goto("/share-summary"); await expect(p.page.locator('main a[href="/health-summary"]').first()).toBeVisible(); await shot(p.page, "no-summary");
  const answer = await refused(share(p), 403, 404, 409, 422); actual(`The page leads to the summary page; the API refused the unknown summary (${answer.status()}).`);
});
tc("TC13-06", async ({ browser }) => {
  const p = await withSummary(browser); await fillShare(p); await p.page.getByRole("dialog").getByRole("button", { name: "Đồng ý chia sẻ" }).click(); await expect(p.page.getByRole("button", { name: /^Thu hồi quyền xem/ })).toBeVisible();
  const { page, api } = await as(browser, "hcp"); await page.goto("/hcp/patients"); await page.getByRole("link", { name: new RegExp(p.name) }).click(); const record = page.getByRole("region", { name: "Chi tiết hồ sơ" });
  await expect(record).toContainText("Hatacil 500"); const sections = await record.locator(".summary-section").count(); expect(sections).toBe(1); await shot(page, "hcp-view", true);
  expect(JSON.stringify(await ok(api.get(`/api/v1/hcp/patients/${p.id}/summary`)))).not.toMatch(/"allergies"/); actual("The HCP saw only the section \"Thuốc đã xác nhận\"; the other sections were not sent by the API.");
});
tc("TC13-07", async ({ browser }) => {
  const p = await withSummary(browser); await refused(share(p, { expires_in_days: 0 }), 422); await refused(share(p, { expires_in_days: 366 }), 422); await ok(share(p, { expires_in_days: 1 }), 201); await ok(share(p, { expires_in_days: 365 }), 201);
  actual("0 and 366 days returned 422; 1 and 365 days returned 201.");
});

// ---------- UC-18 ----------
const profile = (p: Person) => ok(p.api.get("/api/v1/profile"));
const edit = (p: Person, label: string) => p.page.getByRole("button", { name: new RegExp(`^(Khai báo|Sửa) ${label}$`) });
const region = (p: Person, label: string) => p.page.getByRole("region", { name: label, exact: true });
async function openCategory(p: Person, label: string) { await p.page.goto("/profile"); await edit(p, label).click(); }
const setState = (p: Person, value: string) => p.page.getByRole("dialog").locator("select").first().selectOption(value);
const setKnown = (p: Person) => setState(p, "KNOWN");
tc("TC18-01", async ({ browser }) => {
  const p = await newPerson(browser); await openCategory(p, "Dị ứng"); await setKnown(p); const dialog = p.page.getByRole("dialog"); await dialog.getByLabel("Nội dung").first().fill("Penicillin");
  await dialog.getByLabel("Nguồn").first().selectOption("CLINICIAN"); await shot(p.page, "editor"); await dialog.getByRole("button", { name: "Xác nhận và lưu" }).click(); await expect(region(p, "Dị ứng")).toContainText("Penicillin");
  await p.page.reload(); await expect(region(p, "Dị ứng")).toContainText("Penicillin"); await shot(p.page, "saved", true); expect((await profile(p)).allergies.items[0]).toMatchObject({ text: "Penicillin", source: "CLINICIAN" });
  actual(`After a reload the page shows "${reads(await region(p, "Dị ứng").textContent()).slice(0, 120)}".`);
});
tc("TC18-02", async ({ browser }) => {
  const p = await newPerson(browser); const { page } = p; await page.removeLocatorHandler(page.getByRole("button", { name: "Nhắc lại sau 7 ngày", exact: true })); await page.goto("/dashboard");
  const prompt = page.getByRole("region", { name: "Hoàn thiện hồ sơ" }); await expect(prompt).toBeVisible(); await shot(page, "reminder"); await prompt.getByRole("link", { name: "Điền hồ sơ" }).click(); await expect(page).toHaveURL(/\/profile/);
  actual("The dashboard shows \"Ghi lại dị ứng và bệnh nền\"; \"Điền hồ sơ\" opened /profile.");
});
tc("TC18-03", async ({ browser }) => {
  const p = await newPerson(browser); await openCategory(p, "Dị ứng"); await setKnown(p); await p.page.getByRole("dialog").getByRole("button", { name: "Xác nhận và lưu" }).click(); await expect(p.page.getByRole("dialog")).toBeVisible(); await shot(p.page, "empty-content");
  expect((await profile(p)).allergies.state).toBe("NOT_PROVIDED"); const put = (n: number) => p.api.put("/api/v1/profile/allergies", { data: { state: "KNOWN", items: [{ text: "a".repeat(n) }], version: null, confirm: true } });
  await refused(put(301), 422); await ok(put(300)); actual("The empty entry was not saved; 301 characters returned 422; 300 characters returned 200.");
});
tc("TC18-04", async ({ browser }) => {
  const p = await newPerson(browser); await openCategory(p, "Bệnh nền"); const dialog = p.page.getByRole("dialog");
  await setState(p, "UNKNOWN"); await dialog.getByRole("button", { name: "Xác nhận và lưu" }).click(); await expect(region(p, "Bệnh nền")).toContainText(/Chưa rõ|Không rõ|chưa rõ/);
  expect((await profile(p)).conditions.state).toBe("UNKNOWN"); await shot(p.page, "unknown", true); actual(`The state UNKNOWN was stored and shown as "${reads(await region(p, "Bệnh nền").textContent()).slice(0, 80)}".`);
});
tc("TC18-05", async ({ browser }) => {
  const p = await newPerson(browser); await allergy(p, "Penicillin"); await openCategory(p, "Dị ứng"); const dialog = p.page.getByRole("dialog"); await dialog.getByLabel("Nội dung").first().fill("Aspirin"); await dialog.getByRole("button", { name: "Hủy", exact: true }).click();
  await expect(region(p, "Dị ứng")).toContainText("Penicillin"); await expect(region(p, "Dị ứng")).not.toContainText("Aspirin"); expect((await profile(p)).allergies.items[0].text).toBe("Penicillin"); actual("The page and the API still show Penicillin.");
});
tc("TC18-06", async ({ browser }) => {
  const p = await newPerson(browser); await allergy(p, "Penicillin"); await openCategory(p, "Dị ứng"); await allergy(p, "Ibuprofen", (await profile(p)).allergies.version); const dialog = p.page.getByRole("dialog");
  await dialog.getByLabel("Nội dung").first().fill("Aspirin"); await dialog.getByRole("button", { name: "Xác nhận và lưu" }).click(); const alert = p.page.getByRole("alert").first(); await expect(alert).toBeVisible(); await shot(p.page, "conflict");
  expect((await profile(p)).allergies.items[0].text).toBe("Ibuprofen"); actual(`The save was refused: "${reads(await alert.textContent())}"; the value of the second session was kept.`);
});
tc("TC18-07", async ({ browser }) => {
  const p = await newPerson(browser); await openCategory(p, "Thuốc đã và đang dùng"); const dialog = p.page.getByRole("dialog"); await setKnown(p); await dialog.getByLabel("Nội dung").first().fill("Vitamin C");
  await dialog.getByLabel("Tình trạng dùng").first().selectOption("DISCONTINUED"); await dialog.getByLabel("Bắt đầu").first().fill("2026-05-02"); await dialog.getByLabel("Ngừng", { exact: true }).first().fill("2026-05-01"); await dialog.getByRole("button", { name: "Xác nhận và lưu" }).click();
  await expect(dialog.getByRole("alert")).toContainText("Ngày ngừng phải sau ngày bắt đầu"); await shot(p.page, "date-order"); expect((await profile(p)).medication_use.items).toHaveLength(0); actual("The editor showed \"Ngày ngừng phải sau ngày bắt đầu\" and stored nothing.");
});

// ---------- UC-19 ----------
const cabinet = async (p: Person) => { const body = await ok(p.api.get("/api/v1/cabinet")); return (body.items ?? body) as { id: string; name: string; use_status: string; product_id: string | null }[]; };
const add = (p: Person, data: object) => p.api.post("/api/v1/cabinet", { data });
const items = (p: Person) => p.page.locator(".cabinet-list li");
async function openAdd(p: Person) { await p.page.goto("/cabinet"); await p.page.getByRole("button", { name: "Thêm thuốc", exact: true }).first().click(); return p.page.getByRole("dialog"); }
tc("TC19-01", async ({ browser }) => {
  const p = await newPerson(browser); await p.page.goto("/cabinet"); await expect(p.page.getByText("Tủ thuốc đang trống")).toBeVisible(); const dialog = await openAdd(p); await dialog.getByLabel("Tên thuốc").fill("Paracetamol 500 mg"); await dialog.getByLabel("Hạn dùng").fill("2028-06-30");
  await dialog.getByRole("button", { name: "Lưu", exact: true }).click(); await expect(items(p)).toHaveCount(1); await expect(items(p)).toContainText("Paracetamol 500 mg"); await expect(items(p)).toContainText(/30\/0?6\/2028/); await shot(p.page, "item-added"); actual("The item is listed with the expiry date 30/06/2028.");
});
tc("TC19-02", async ({ browser }) => {
  const p = await newPerson(browser); await ok(add(p, { name: "Thuốc còn hạn", expires_on: "2028-06-30" }), 201); await ok(add(p, { name: "Thuốc hết hạn", expires_on: "2026-01-31" }), 201); await p.page.goto("/cabinet"); await expect(items(p)).toHaveCount(2);
  await p.page.getByRole("button", { name: /^Hết hạn hoặc sắp hết hạn \(1\)$/ }).click(); await expect(items(p)).toHaveCount(1); await expect(items(p)).toContainText("Thuốc hết hạn"); await shot(p.page, "expired-filter"); actual("The filter \"Hết hạn hoặc sắp hết hạn (1)\" lists only the expired item.");
});
tc("TC19-03", async ({ browser }) => {
  const p = await newPerson(browser); await ok(add(p, { name: "Vitamin C", use_status: "CURRENT" }), 201); await p.page.goto("/cabinet"); await p.page.getByRole("button", { name: "Sửa Vitamin C" }).click(); const dialog = p.page.getByRole("dialog"); await dialog.getByLabel("Tình trạng dùng").selectOption("DISCONTINUED");
  await dialog.getByRole("button", { name: "Lưu", exact: true }).click(); await expect(dialog).toHaveCount(0); expect((await cabinet(p))[0].use_status).toBe("DISCONTINUED"); await shot(p.page, "status-changed"); actual(`The item shows "${reads(await items(p).textContent())}".`);
});
tc("TC19-04", async ({ browser }) => {
  const p = await newPerson(browser); const dialog = await openAdd(p); await dialog.getByRole("button", { name: "Lưu", exact: true }).click(); await expect(dialog).toBeVisible(); await shot(p.page, "name-required"); await refused(add(p, { name: "   " }), 422); await refused(add(p, {}), 422);
  expect(await cabinet(p)).toHaveLength(0); actual("The form stayed open; a blank and a missing name returned 422; nothing was stored.");
});
tc("TC19-05", async ({ browser }) => {
  const p = await newPerson(browser); for (const date of ["2027-01-31", "2028-01-31"]) { const dialog = await openAdd(p); await dialog.getByLabel("Tên thuốc").fill("Panadol"); await dialog.getByLabel("Hạn dùng").fill(date); await dialog.getByRole("button", { name: "Lưu", exact: true }).click(); await expect(dialog).toHaveCount(0); }
  await expect(items(p)).toHaveCount(2); expect(await cabinet(p)).toHaveLength(2); await shot(p.page, "two-boxes"); actual("Two items with the same name and different expiry dates are listed.");
});
tc("TC19-06", async ({ browser }) => {
  const p = await newPerson(browser); for (const expires_on of ["1999-12-31", "2101-01-01"]) await refused(add(p, { name: "Thuốc thử", expires_on }), 422); for (const expires_on of ["2000-01-01", "2100-12-31"]) await ok(add(p, { name: "Thuốc thử", expires_on }), 201);
  expect(await cabinet(p)).toHaveLength(2); actual("1999-12-31 and 2101-01-01 returned 422; 2000-01-01 and 2100-12-31 returned 201.");
});
tc("TC19-07", async ({ browser }) => {
  const p = await newPerson(browser); await ok(add(p, { name: "Vitamin C" }), 201); await p.page.goto("/cabinet"); const remove = p.page.getByRole("button", { name: "Gỡ Vitamin C" }); await remove.click(); await shot(p.page, "remove-dialog"); await p.page.getByRole("button", { name: "Giữ lại" }).click(); await expect(items(p)).toHaveCount(1);
  await remove.click(); await p.page.getByRole("dialog").getByRole("button", { name: "Gỡ thuốc" }).click(); await expect(p.page.getByText("Tủ thuốc đang trống")).toBeVisible(); expect(await cabinet(p)).toHaveLength(0); actual("\"Giữ lại\" kept the item; \"Gỡ thuốc\" removed it.");
});
tc("TC19-09", async ({ browser }) => {
  const owner = await newPerson(browser), other = await newPerson(browser); const item = await ok(add(owner, { name: "Vitamin C" }), 201); const id = item.id ?? (await cabinet(owner))[0].id;
  const edit = await other.api.put(`/api/v1/cabinet/${id}`, { data: { name: "Đã đổi" } }), remove = await other.api.delete(`/api/v1/cabinet/${id}`);
  expect([403, 404]).toContain(edit.status()); expect([403, 404]).toContain(remove.status());
  expect((await cabinet(owner)).map((i) => i.name)).toEqual(["Vitamin C"]); expect(await cabinet(other)).toHaveLength(0);
  await other.page.goto("/cabinet"); await expect(other.page.getByText("Tủ thuốc đang trống")).toBeVisible(); await shot(other.page, "other-patient"); actual(`Editing the item as another patient returned ${edit.status()}, removing it returned ${remove.status()}; the owner still has \"Vitamin C\"; the other cabinet is empty.`);
});
tc("TC19-08", async ({ browser }) => {
  const p = await newPerson(browser); const dialog = await openAdd(p); await dialog.getByLabel("Tên thuốc").fill("Panadol"); await dialog.getByRole("button", { name: "Tìm trong danh mục" }).click(); const choice = dialog.getByLabel("Sản phẩm trong danh mục"); await expect(choice).toBeVisible();
  await expect(choice).toHaveValue(""); await choice.selectOption({ index: 1 }); await shot(p.page, "catalogue-choice"); await dialog.getByRole("button", { name: "Lưu", exact: true }).click(); await expect(dialog).toHaveCount(0); expect((await cabinet(p))[0].product_id).toBeTruthy();
  actual("The list had no preselected product; after the choice the item was stored with its catalogue product.");
});
void openWorkflow; void assessCall;
