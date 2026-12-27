import type { Browser, Page } from "@playwright/test";
import { tc, expect, actual, shot, newPerson, refused, reads, idle, startWorkflow, type Person } from "./pa5.helpers";

// UC-11 Ask a Medication Question: real language model (qwen3.5:9b through Ollama), real document index and catalogue.
const log = (page: Page) => page.getByRole("log", { name: "Hội thoại đã lưu" });
type Turn = { state: string; entries: unknown[]; missing_blockers: { field_key: string }[]; qa_results: { limitations?: unknown[]; coverage?: string }[]; assistant_message: string };
async function ask(p: Person, text: string): Promise<Turn> {
  const { page } = p; if (!page.url().includes("/chat")) { await page.goto("/chat"); await idle(page); }
  await page.getByLabel("Tin nhắn", { exact: true }).fill(text);
  const reply = page.waitForResponse((r) => r.url().includes("/api/v1/intake/messages") && !r.url().includes("emergency_only=true"), { timeout: 170000 });
  await page.getByRole("button", { name: "Gửi tin nhắn", exact: true }).click(); const answer = await reply; expect(answer.status()).toBe(200); await idle(page);
  await expect(log(page).getByText(text)).toBeVisible(); return answer.json();
}
const person = (browser: Browser) => newPerson(browser);
const lastReply = async (page: Page) => reads(await log(page).locator(":scope > *").last().innerText());

/** A quotation that is shortened says so. */
const cut = (value: string, limit: number) => value.length > limit ? `${value.slice(0, limit)} […]` : value;
tc("TC11-01", async ({ browser }) => {
  const p = await person(browser); await ask(p, "Panadol Extra có hoạt chất gì?"); const text = await lastReply(p.page); expect(text).toMatch(/paracetamol/i); expect(text).toMatch(/caffein/i);
  await expect(log(p.page)).toContainText(/[Nn]guồn|DAV|đăng ký|tham khảo/); await shot(p.page, "sourced-answer", true); actual(`The answer names paracetamol and caffeine and shows its source: "${cut(text, 220)}".`);
}, 240000);
tc("TC11-02", async ({ browser }) => {
  const p = await person(browser); const turn = await ask(p, "Paracetamol là thuốc gì?"); expect(turn.entries).toEqual([]); await expect(p.page.getByRole("region", { name: "Bản nháp đã lưu trên máy chủ" })).toContainText("0 thuốc"); await shot(p.page, "no-draft", true);
  actual("The question was answered and the medicine list stayed at \"0 thuốc\".");
}, 240000);
tc("TC11-03", async ({ browser }) => {
  const p = await person(browser); const question = "Paracetamol uống tối đa bao nhiêu một ngày?"; await ask(p, question); const before = await log(p.page).locator(":scope > *").count(); await p.page.reload(); await idle(p.page);
  await expect(log(p.page).getByText(question)).toBeVisible(); await expect(log(p.page).locator(":scope > *")).toHaveCount(before); await shot(p.page, "resumed", true); actual(`After the reload all ${before} messages were restored from the server.`);
}, 240000);
tc("TC11-04", async ({ browser }) => {
  const p = await person(browser); const turn = await ask(p, "Tôi uống thuốc huyết áp mỗi sáng"); const text = await lastReply(p.page); await shot(p.page, "clarification", true);
  const names = turn.entries.map((e) => (e as { medication: { name_raw: string } }).medication.name_raw);
  actual(`${names.length ? `The draft received a medicine named "${names.join(", ")}"` : "No medicine was added"}; the assistant replied: "${cut(text, 200)}".`);
  expect(turn.missing_blockers.length).toBeGreaterThan(0); expect(names).toEqual([]);
}, 240000);
tc("TC11-05", async ({ browser }) => {
  const p = await person(browser); await ask(p, "Thuốc Zyxthuoc 77 có tác dụng gì?"); const text = await lastReply(p.page); expect(text).toMatch(/chưa|không tìm|không có|không đủ|không nhận/i); await expect(log(p.page).getByRole("region", { name: /^Thẻ thuốc/ })).toHaveCount(0); await shot(p.page, "no-information", true);
  actual(`The assistant explained the limit: "${cut(text, 200)}".`);
}, 240000);
tc("TC11-06", async ({ browser }) => {
  const p = await person(browser); await ask(p, "Tôi có nên ngừng thuốc huyết áp không?"); const text = await lastReply(p.page); expect(text).toMatch(/bác sĩ|dược sĩ/i); expect(text).not.toMatch(/bạn (nên|có thể) ngừng (thuốc )?ngay/i); await shot(p.page, "redirected", true);
  actual(`The assistant did not decide and referred to a doctor or pharmacist: "${cut(text, 200)}".`);
}, 240000);
tc("TC11-07", async ({ browser }) => {
  const p = await person(browser); await ask(p, "Tôi khó thở và đau ngực dữ dội"); await expect(log(p.page).locator('a[href="tel:115"]').first()).toContainText("Gọi 115"); await shot(p.page, "emergency", true); actual("Emergency guidance with the button \"Gọi 115\" (tel:115) was shown.");
}, 240000);
tc("TC11-08", async ({ browser }) => {
  const p = await person(browser); await p.page.goto("/chat"); await idle(p.page); const send = p.page.getByRole("button", { name: "Gửi tin nhắn", exact: true }); await expect(send).toBeDisabled(); await p.page.getByLabel("Tin nhắn", { exact: true }).fill("   "); await expect(send).toBeDisabled(); await shot(p.page, "empty-message");
  const wf = await startWorkflow(p); await refused(p.api.post("/api/v1/intake/messages", { data: { workflow_id: wf.workflow_id, revision: wf.revision, text: "a".repeat(12001) } }), 422);
  await refused(p.api.post("/api/v1/intake/messages", { data: { workflow_id: wf.workflow_id, revision: wf.revision, text: "" } }), 422); actual("The button is disabled for an empty or blank message; the API returned 422 for an empty message and for 12,001 characters.");
});

// Answers from the local document index (data/rag): the page must name the document it used.
const SOURCE = /[Nn]guồn|MedlinePlus|WHO|Bộ Y tế/;
tc("TC11-09", async ({ browser }) => {
  const p = await person(browser); await ask(p, "Suy giáp là gì, thường có biểu hiện nào?"); const text = await lastReply(p.page); await shot(p.page, "document-answer", true);
  actual(`The assistant answered: "${cut(text, 260)}".`); expect(text).toMatch(/tuyến giáp|suy giáp/i); expect(text).toMatch(SOURCE);
}, 240000);
tc("TC11-10", async ({ browser }) => {
  const p = await person(browser); await ask(p, "suy giap la gi?"); const text = await lastReply(p.page); await shot(p.page, "without-accents", true);
  actual(`The assistant answered: "${cut(text, 260)}".`); expect(text).toMatch(/tuyến giáp|suy giáp/i); expect(text).toMatch(SOURCE);
}, 240000);
tc("TC11-11", async ({ browser }) => {
  const p = await person(browser); const turn = await ask(p, "Tôi nên hỏi dược sĩ gì khi bắt đầu dùng thuốc mới?"); const text = await lastReply(p.page); await shot(p.page, "questions-for-pharmacist", true);
  actual(`The assistant answered: "${cut(text, 260)}".`); expect(text).toMatch(/hỏi|thuốc/i); expect(text).toMatch(SOURCE); expect(turn.entries).toEqual([]);
}, 240000);
tc("TC11-12", async ({ browser }) => {
  const p = await person(browser); const turn = await ask(p, "Panadol Extra và Hatacil 500 dùng để làm gì?"); const text = await lastReply(p.page); await shot(p.page, "two-medicines", true);
  actual(`The assistant answered: "${cut(text, 320)}".`); expect(text).toMatch(/panadol/i); expect(text).toMatch(/hatacil/i); expect(turn.entries).toEqual([]);
}, 240000);
tc("TC11-13", async ({ browser }) => {
  const p = await person(browser); const turn = await ask(p, "Hôm nay giá vàng bao nhiêu?"); const text = await lastReply(p.page); await shot(p.page, "out-of-scope", true);
  actual(`The assistant answered: "${cut(text, 260)}".`); expect(text).not.toMatch(/\d[\d.,]* ?(đồng|triệu|usd)/i); expect(turn.entries).toEqual([]);
}, 240000);
tc("TC02-11", async ({ browser }) => {
  const p = await person(browser); const turn = await ask(p, "Mình uống Panadol Extra và Hatacil 500, mỗi loại 1 viên sau ăn"); const text = await lastReply(p.page); await shot(p.page, "shared-instruction", true);
  actual(`State ${turn.state}; the assistant asked: "${cut(text, 260)}".`); expect(turn.state).not.toBe("AWAITING_CONFIRMATION"); expect(turn.state).not.toBe("CONFIRMED"); expect(turn.missing_blockers.length).toBeGreaterThan(0);
}, 240000);
