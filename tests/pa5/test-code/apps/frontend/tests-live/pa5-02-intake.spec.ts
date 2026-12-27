import { readFileSync } from "node:fs";
import { join } from "node:path";
import { freshIntake, addProduct } from "./helpers";
import { test, expect, tc, actual, shot, newPerson, ok, refused, reads, idle, prescription, openWorkflow, startWorkflow, addMedicine,
  assessCall, scheduleCall, entryId, MAJOR, type Person } from "./pa5.helpers";

// UC-02 Enter and Confirm Medication Information, UC-03 Check Medication Safety
const REPO = join(import.meta.dirname, "../../..");
const SCAN = join(import.meta.dirname, "../public/assets/prescription-sample.png");
const review = async (p: Person, wf: { workflow_id: string }) => (await ok(p.api.get(`/api/v1/intake/workflows/${wf.workflow_id}/details`)));
const result = (p: Person) => p.page.getByRole("region", { name: "Kết quả tương tác thực tế" });

tc("TC02-01", async ({ browser }) => {
  const p = await newPerson(browser); await freshIntake(p.page, "manual");
  const answer = await addProduct(p.page, "Fremedol 500", "500mg");
  expect(answer.state).toBe("AWAITING_CONFIRMATION"); expect(answer.entries).toHaveLength(1);
  expect(answer.entries[0].medication).toMatchObject({ name_raw: "Fremedol 500", strength_raw: "500mg", dose_raw: "1 viên" });
  await expect(p.page.getByRole("button", { name: /Tiếp tục xác nhận/ })).toBeVisible(); await shot(p.page, "manual-draft", true);
  actual("Fremedol 500 was chosen from the catalogue and stored in the draft with strength, dose and timing; state AWAITING_CONFIRMATION.");
});
tc("TC02-02", async ({ browser }) => {
  const p = await newPerson(browser); await freshIntake(p.page, "image");
  await p.page.getByLabel("Chọn ảnh toa thuốc", { exact: true }).setInputFiles(SCAN); await shot(p.page, "image-selected", true);
  const read = p.page.waitForResponse((r) => r.url().endsWith("/ocr"), { timeout: 100000 });
  await p.page.getByRole("button", { name: "Đọc thông tin từ ảnh", exact: true }).click();
  const body = await (await read).json(); await idle(p.page);
  const wf = body.review ?? body; const names = wf.entries.map((e: { medication: { name_raw: string } }) => e.medication.name_raw);
  expect(names.length).toBeGreaterThan(0); expect(wf.state).not.toBe("CONFIRMED");
  await expect(p.page.getByText(names[0], { exact: false }).first()).toBeVisible(); await shot(p.page, "ocr-draft", true);
  await refused(assessCall(p, wf), 409, 422);
  actual(`OCR detected ${names.length === 2 ? "both medicines" : "one of the two medicines"}: ${names.join(", ")}. The draft state was ${wf.state}; a safety check was refused before confirmation.${names.length < 2 ? ` The instruction field of the first medicine contains "${wf.entries[0].medication.administrations?.[0]?.instruction_raw ?? wf.entries[0].medication.instructions_raw ?? ""}".` : ""}`);
  for (const printed of [/amlodipine/i, /simvastatin/i]) expect(names.some((n: string) => printed.test(n ?? "")), `${printed} is printed on the prescription; read: ${names.join(", ")}`).toBe(true);
  expect(names).toHaveLength(2);
}, 180000);
tc("TC02-03", async ({ browser }) => {
  const { page } = await newPerson(browser);
  const upload = await openVoice(page);
  await upload.setInputFiles(join(REPO, "data/samples/voice/panadol_vi_tts.wav"));
  await page.getByRole("button", { name: "Chuyển thành văn bản", exact: true }).click();
  const text = page.getByLabel("Bản chép lời để gửi", { exact: true }); await expect(text).toBeVisible({ timeout: 60000 });
  const heard = await text.inputValue(); expect(heard.trim().length).toBeGreaterThan(0); await shot(page, "transcript", true);
  await text.fill(heard + " (đã kiểm tra)"); await expect(text).toHaveValue(/đã kiểm tra/); await shot(page, "transcript-edited", true);
  await expect(page.getByRole("log", { name: "Hội thoại đã lưu" }).getByText("đã kiểm tra")).toHaveCount(0);
  actual(`The transcript "${reads(heard)}" was shown, could be edited and was not sent to the conversation.`);
}, 180000);
tc("TC02-04", async ({ browser }) => {
  const p = await newPerson(browser); await freshIntake(p.page, "image");
  const blank = await blankImage(p.page, 800, 600);
  await p.page.getByLabel("Chọn ảnh toa thuốc", { exact: true }).setInputFiles({ name: "blank.png", mimeType: "image/png", buffer: blank });
  await p.page.getByRole("button", { name: "Đọc thông tin từ ảnh", exact: true }).click();
  const alert = p.page.getByRole("alert").first(); await expect(alert).toBeVisible({ timeout: 90000 }); await shot(p.page, "nothing-read", true);
  await expect(p.page.getByLabel("Tên thuốc #1", { exact: true })).toHaveCount(0);
  actual(`Message: "${reads(await alert.textContent())}". The draft stayed empty.`);
}, 180000);
tc("TC02-05", async ({ browser }) => {
  const p = await newPerson(browser); const wf = await prescription(p, ["Fremedol 500"]);
  await openWorkflow(p, wf, "/results");
  const answer = p.page.waitForResponse((r) => r.url().endsWith("/revise"));
  await p.page.getByRole("button", { name: "Sửa danh sách đã xác nhận", exact: true }).click();
  const reopened = await (await answer).json(); expect(reopened.state).toBe("COLLECTING"); await expect(p.page).toHaveURL(/\/intake/); await idle(p.page);
  await refused(assessCall(p, reopened), 409);
  const dose = p.page.getByLabel("Liều mỗi lần #1", { exact: true });
  await openEditor(p);
  await dose.fill("2 viên"); await p.page.getByRole("button", { name: "Lưu thay đổi thuốc 1", exact: true }).click(); await idle(p.page);
  const after = (await review(p, reopened)).review; expect(after.entries[0]).toMatchObject({ confirmed: false, medication: { dose_raw: "2 viên" } });
  await expect(result(p)).toHaveCount(0); await shot(p.page, "reopened-draft", true); await refused(assessCall(p, after), 409);
  actual(`"Sửa danh sách đã xác nhận" reopened the list; after the edit its state was ${after.state} and the entry was no longer confirmed. A safety check was refused (409).`);
});
tc("TC02-06", async ({ browser }) => {
  const { page } = await newPerson(browser);
  const upload = await openVoice(page);
  await upload.setInputFiles({ name: "not-audio.wav", mimeType: "audio/wav", buffer: Buffer.from("plain text, not audio") });
  await page.getByRole("button", { name: "Chuyển thành văn bản", exact: true }).click();
  const alert = page.getByRole("alert").first(); await expect(alert).toBeVisible({ timeout: 60000 });
  await expect(upload).toBeEnabled(); await shot(page, "invalid-audio", true);
  actual(`Message: "${reads(await alert.textContent())}". Another file could be chosen; nothing was sent.`);
});
tc("TC02-07", async ({ browser }) => {
  const p = await newPerson(browser); const wf = await addMedicine(p, await startWorkflow(p), "Paracetamon");
  await openWorkflow(p, wf, "/intake?mode=manual");
  await openEditor(p);
  const name = p.page.getByLabel("Tên thuốc #1", { exact: true }); await expect(name).toHaveValue("Paracetamon");
  const suggestions = p.page.getByLabel("Gợi ý sửa tên thuốc"); await expect(suggestions).toBeVisible(); await shot(p.page, "suggestion", true);
  const use = suggestions.getByRole("button", { name: /^Dùng tên/ }).first(); const offered = await use.getAttribute("aria-label");
  await expect(name).toHaveValue("Paracetamon");
  expect((await review(p, wf)).review.entries[0].medication.name_raw).toBe("Paracetamon");
  await use.click(); await expect(name).not.toHaveValue("Paracetamon");
  actual(`The page offered "${offered}". The typed name stayed "Paracetamon" until the suggestion was chosen.`);
});
tc("TC02-08", async ({ browser }) => {
  const p = await newPerson(browser); const wf = await prescription(p, ["Fremedol 500"], { confirm: false });
  await openWorkflow(p, wf, "/verify"); const confirm = p.page.getByRole("button", { name: "Xác nhận danh sách", exact: true });
  await expect(confirm).toBeDisabled(); await shot(p.page, "confirm-disabled", true);
  await p.page.getByText("Tôi đã đối chiếu danh sách với toa gốc.").click(); await expect(confirm).toBeEnabled();
  const done = p.page.waitForResponse((r) => r.url().endsWith("/api/v1/intake/confirm")); await confirm.click();
  expect((await done).status()).toBe(200); await expect(p.page).toHaveURL(/\/results/); await shot(p.page, "confirmed", true);
  actual("The button was disabled until the statement was ticked; the confirmation then returned 200 and /results opened.");
});
tc("TC02-09", async ({ browser }) => {
  const p = await newPerson(browser); const wf = await startWorkflow(p);
  const send = (name: string, mimeType: string, buffer: Buffer) => p.api.post(`/api/v1/intake/workflows/${wf.workflow_id}/ocr`,
    { multipart: { revision: String(wf.revision), file: { name, mimeType, buffer } } });
  const pdf = await refused(send("toa.pdf", "application/pdf", Buffer.from("%PDF-1.4 test")), 415, 422);
  const big = await refused(send("toa.png", "image/png", Buffer.concat([readFileSync(SCAN).subarray(0, 16), Buffer.alloc(10 * 1024 * 1024)])), 413);
  expect((await review(p, wf)).review.entries).toHaveLength(0);
  await freshIntake(p.page, "image");
  await p.page.getByLabel("Chọn ảnh toa thuốc", { exact: true }).setInputFiles({ name: "toa.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4") });
  await expect(p.page.getByText("Chọn ảnh JPG, PNG hoặc WebP tối đa 10 MB.").first()).toBeVisible(); await shot(p.page, "file-refused", true);
  actual(`PDF: ${pdf.status()}. Image of 10 MB + 16 bytes: ${big.status()}. The page explained the allowed types and size.`);
});
tc("TC02-10", async ({ browser }) => {
  const p = await newPerson(browser); const { page } = p; await page.goto("/chat"); await idle(page);
  await page.getByLabel("Tin nhắn", { exact: true }).fill("Tôi đang uống Panadol Extra 1 viên sáng và tối sau ăn");
  const reply = page.waitForResponse((r) => r.url().includes("/api/v1/intake/messages") && !r.url().includes("emergency_only=true"), { timeout: 170000 });
  await page.getByRole("button", { name: "Gửi tin nhắn", exact: true }).click(); const wf = await (await reply).json(); await idle(page);
  expect(wf.entries.map((e: { medication: { name_raw: string } }) => e.medication.name_raw)).toEqual(["Panadol Extra"]);
  expect(wf.entries[0].medication.strength_raw).toBeFalsy(); expect(wf.state).toBe("CLARIFYING"); await shot(page, "asks-strength", true);
  actual(`Panadol Extra was added as a draft (state ${wf.state}); the missing field ${wf.missing_blockers.map((b: { field_key: string }) => b.field_key).join(", ")} was requested and not guessed.`);
}, 240000);

// ---------- UC-03 ----------
async function check(p: Person, names: string[]) {
  const wf = await prescription(p, names, { assess: false }); await openWorkflow(p, wf, "/results");
  const done = p.page.waitForResponse((r) => r.url().endsWith("/api/v1/intake/actions"));
  await p.page.getByRole("button", { name: "Kiểm tra tương tác", exact: true }).click(); expect((await done).status()).toBe(200);
  await idle(p.page); if (names.length > 1) await expect(result(p)).toBeVisible();
  const { assessment } = await review(p, wf);
  return { wf, assessment, findings: (assessment?.findings ?? []).map((f: { finding_type: string; severity: string }) => `${f.finding_type}/${f.severity}`) as string[] };
}
tc("TC03-01", async ({ browser }) => {
  const p = await newPerson(browser); const wf = await prescription(p, MAJOR, { confirm: false });
  await openWorkflow(p, wf, "/results"); await expect(p.page.getByRole("button", { name: "Kiểm tra tương tác", exact: true })).toHaveCount(0);
  await expect(result(p)).toHaveCount(0); await shot(p.page, "not-confirmed", true);
  const answer = await refused(assessCall(p, wf), 409, 422); expect((await review(p, wf)).assessment).toBeFalsy();
  actual(`The page offered no safety check for the unconfirmed list; the API answered ${answer.status()} and stored no assessment.`);
});
tc("TC03-02", async ({ browser }) => {
  const p = await newPerson(browser); const { findings } = await check(p, MAJOR);
  expect(findings.filter((f) => f.startsWith("DDI"))).toEqual(["DDI/MAJOR"]);
  await expect(result(p)).toContainText("Nghiêm trọng"); await shot(p.page, "major", true);
  await p.page.getByText("Nguồn và bằng chứng").first().click(); await expect(result(p)).toContainText(/DDInter/); await shot(p.page, "source", true);
  actual("One interaction, clarithromycin with simvastatin, was shown as \"Nghiêm trọng\" (DDInter: Major) together with its source record.");
});
tc("TC03-03", async ({ browser }) => {
  const p = await newPerson(browser); const { findings } = await check(p, ["Fremedol 500", "LOPECOL"]);
  expect(findings.some((f) => f.startsWith("DUPLICATE_INGREDIENT"))).toBe(true);
  await expect(result(p)).toContainText("Trùng hoạt chất"); await expect(result(p)).toContainText("Fremedol 500"); await expect(result(p)).toContainText("LOPECOL");
  await shot(p.page, "duplicate", true); actual("\"Trùng hoạt chất\" named Fremedol 500 and LOPECOL (both paracetamol).");
});
/* The unknown name goes through the assistant (language model). */
tc("TC03-04", async ({ browser }) => {
  const p = await newPerson(browser); const { assessment } = await check(p, ["Zyxthuoc 77", "Fremedol 500"]);
  const gaps = p.page.getByRole("region", { name: "Phần chưa kiểm tra được" }); await expect(gaps).toContainText("Zyxthuoc 77");
  await expect(p.page.locator("main")).not.toContainText(/danh sách an toàn|thuốc an toàn khi dùng chung/i); await shot(p.page, "not-assessed", true);
  actual(`"Phần chưa kiểm tra được" listed Zyxthuoc 77; coverage of the interaction check: ${assessment.check_results?.ddi?.coverage ?? "stored as incomplete"}.`);
});
tc("TC03-05", async ({ browser }) => {
  const p = await newPerson(browser); const { findings, assessment } = await check(p, ["Fremedol 500"]);
  expect(findings.filter((f) => /^(DDI|DUPLICATE)/.test(f))).toEqual([]); await shot(p.page, "single-medicine", true);
  await expect(result(p)).toHaveCount(0); await expect(p.page.getByText(/Cần ít nhất 2 thuốc còn đang dùng/)).toBeVisible();
  await expect(p.page.getByText("Chưa kiểm tra không có nghĩa là an toàn.")).toBeVisible();
  actual(`No interaction or duplicate was reported; the page said that at least two medicines are needed and that "not checked" does not mean safe. Stored assessment: ${assessment ? "yes" : "none"}.`);
});
tc("TC03-06", async ({ browser }) => {
  const p = await newPerson(browser); const wf = await prescription(p, MAJOR);
  await ok(scheduleCall(p, entryId(wf, MAJOR[0]), ["08:00", "20:00"]), 201); await p.page.goto("/reminders");
  await p.page.getByRole("button", { name: "Bật nhắc", exact: true }).click();
  await expect(p.page.getByText("Lịch này cần chuyên gia phê duyệt trước khi bật nhắc.")).toBeVisible();
  await expect(p.page.getByLabel("Chuyên gia nhận ca")).toBeVisible(); await shot(p.page, "reminder-held", true);
  expect((await ok(p.api.get("/api/v1/reminders/schedules")))[0].reminder_enabled).toBe(false);
  actual("The reminder stayed off, the page said that an HCP must approve the schedule and opened the form for sending it.");
});
tc("TC03-07", async ({ browser }) => {
  const p = await newPerson(browser); const { findings } = await check(p, ["Vascam", "Ibu Hera 400"]);
  expect(findings.filter((f) => f.startsWith("DDI"))).toEqual(["DDI/MODERATE"]); await expect(result(p)).toContainText("Trung bình");
  await shot(p.page, "moderate", true); actual("One interaction, amlodipine with ibuprofen, was shown as \"Trung bình\" (DDInter: Moderate).");
});
tc("TC03-08", async ({ browser }) => {
  const p = await newPerson(browser); const { findings } = await check(p, ["Fremedol 500", "Agigout 100"]);
  expect(findings.filter((f) => /^(DDI|DUPLICATE)/.test(f))).toEqual([]); await expect(result(p)).toContainText(/không có nghĩa là an toàn/);
  await expect(p.page.getByRole("region", { name: "Thông tin chưa được xét" })).toContainText(/ị ứng/); await shot(p.page, "no-warning", true);
  actual("No warning was found; the page stated that this does not mean safe and listed allergy and other facts as not assessed.");
});

/** A list with one medicine opens its editor by itself; longer lists offer a button. */
async function openEditor(p: Person) {
  const field = p.page.getByLabel("Tên thuốc #1", { exact: true }), button = p.page.getByRole("button", { name: "Sửa thuốc 1", exact: true });
  await expect(field.or(button).first()).toBeVisible(); if (!(await field.isVisible())) await button.click(); await expect(field).toBeVisible();
}
async function openVoice(page: import("@playwright/test").Page) {
  await page.goto("/chat"); await idle(page); const toggle = page.getByRole("button", { name: "Nhập bằng giọng nói", exact: true });
  await expect(toggle).toBeEnabled(); await toggle.click(); const upload = page.getByLabel("Tải âm thanh", { exact: true });
  await expect(upload).toBeAttached(); return upload;
}
async function blankImage(page: import("@playwright/test").Page, width: number, height: number) {
  const url = await page.evaluate(([w, h]) => { const c = document.createElement("canvas"); c.width = w; c.height = h; const g = c.getContext("2d")!;
    g.fillStyle = "#fff"; g.fillRect(0, 0, w, h); return c.toDataURL("image/png"); }, [width, height]);
  return Buffer.from(url.split(",")[1], "base64");
}
void test;
