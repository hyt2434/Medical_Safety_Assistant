import { readFileSync, mkdirSync } from "node:fs";
import { join } from "node:path";
import { randomUUID } from "node:crypto";
import type { APIRequestContext, APIResponse, Browser, BrowserContext, Page } from "@playwright/test";
import { test, expect } from "../tests/coverage";
import { ACCOUNTS, dismissProfilePrompt, idle, type Role } from "./helpers";

// PA5 system tests on the RUNNING stack (web client, API, PostgreSQL, OCR, speech and language models).
// Names, steps and use-case/feature tags come from pa5.cases.txt, the same file the workbook is built from.
export { test, expect, idle, ACCOUNTS };
export const BASE = process.env.LIVE_URL || "http://127.0.0.1:5173";
const SHOTS = join(import.meta.dirname, "../../../artifacts/pa5/shots");
export const ADHERENCE_FILE = join(import.meta.dirname, "../../../artifacts/pa5/adherence-patient.json");
const CASES = new Map(readFileSync(join(import.meta.dirname, "pa5.cases.txt"), "utf8").split(/\r?\n/)
  .filter((line) => /^TC\d\d-\d\d\|/.test(line)).map((line) => { const f = line.split("|"); return [f[0], f] as const; }));

type Fixtures = { page: Page; browser: Browser; context: BrowserContext };
/** One catalogue test case. Its Playwright title carries the case ID, use case and features. */
export function tc(id: string, body: (fixtures: Fixtures) => Promise<void>, timeout = 0) {
  const row = CASES.get(id);
  if (!row) throw new Error(`${id} is not in pa5.cases.txt`);
  const tags = [`@UC-${id.slice(2, 4)}`, ...row[2].split(",").map((f) => `@${f}`)];
  test(`${id} ${row[6]}`, { tag: tags }, async ({ page, browser, context }) => {
    if (timeout) test.setTimeout(timeout);
    try { await body({ page, browser, context }); } finally {
      // The accounts of one case use their own contexts; the evidence of a failure is taken before they close.
      if (test.info().errors.length === 0) for (const other of browser.contexts()) if (other !== context) await other.close().catch(() => undefined);
    }
  });
}

/** What the test observed: becomes "Actual Result" in the workbook. */
export const actual = (text: string) => { test.info().annotations.push({ type: "actual", description: text }); };

export async function shot(page: Page, name: string, fullPage = false) {
  mkdirSync(SHOTS, { recursive: true });
  const file = `${test.info().title.split(" ")[0]}-${name}.png`;
  // Evidence shows the final page: wait for loading texts and fonts, and hide the off-screen skip link that full-page captures move into view.
  await expect(page.getByText(/^(Đang (tải|tìm|xử lý|mở)|Đang tải .*)…?(\.\.\.)?$/).filter({ visible: true })).toHaveCount(0, { timeout: 8000 }).catch(() => {});
  await page.evaluate(() => document.fonts.ready.then(() => undefined));
  await page.screenshot({ path: join(SHOTS, file), fullPage, animations: "disabled", style: ".skip-link{display:none}" });
  test.info().annotations.push({ type: "shot", description: file });
}

const VIEW = { baseURL: BASE, viewport: { width: 1366, height: 900 }, locale: "vi-VN", timezoneId: "Asia/Ho_Chi_Minh",
  extraHTTPHeaders: { Origin: BASE } };

export type Person = { context: BrowserContext; page: Page; api: APIRequestContext; id: string; email: string; password: string; name: string };

export async function signIn(browser: Browser, email: string, password: string): Promise<Person> {
  const context = await browser.newContext(VIEW);
  const response = await context.request.post("/api/auth/login", { data: { email, password } });
  expect(response.status(), `sign in ${email}`).toBe(200);
  const { account } = await response.json();
  const page = await context.newPage();
  await dismissProfilePrompt(page);
  return { context, page, api: context.request, id: account.id, email, password, name: account.fullName };
}
export const as = (browser: Browser, role: Role) => signIn(browser, ...(ACCOUNTS[role] as unknown as [string, string]));

/** Creates a synthetic account through the administrator API. */
export async function createAccount(browser: Browser, roleCode = "patient", fullName = "Người Dùng Thử") {
  const admin = await as(browser, "admin");
  const email = `pa5.${roleCode}.${randomUUID().slice(0, 8)}@example.com`;
  const created = await ok(admin.api.post("/api/admin/accounts", { data: { email, fullName, roleCode } }), 201);
  await admin.context.close();
  return { id: created.id as string, email, password: created.temporaryPassword as string, name: fullName };
}
export async function newPerson(browser: Browser, roleCode = "patient", fullName?: string) {
  const account = await createAccount(browser, roleCode, fullName);
  return signIn(browser, account.email, account.password);
}

export async function ok(call: Promise<APIResponse>, status = 200) {
  const response = await call;
  expect(response.status(), `${response.url()} ${await response.text()}`).toBe(status);
  return status === 204 ? null : response.json();
}
export async function refused(call: Promise<APIResponse>, ...statuses: number[]) {
  const response = await call;
  expect(statuses, `${response.url()} -> ${response.status()} ${(await response.text()).slice(0, 300)}`).toContain(response.status());
  return response;
}

export async function loginForm(page: Page, email: string, password: string) {
  await page.goto("/login");
  await page.getByLabel("Email", { exact: true }).fill(email);
  await page.getByLabel("Mật khẩu", { exact: true }).fill(password);
  const answer = page.waitForResponse((r) => r.url().endsWith("/api/auth/login"));
  await page.getByRole("button", { name: "Đăng nhập", exact: true }).click();
  return (await answer).status();
}

// ---------- medicines, assessments and schedules prepared through the API ----------
export const STRENGTH: Record<string, string> = { "Fremedol 500": "500mg", LOPECOL: "500mg", "Agigout 100": "100mg",
  "Hatacil 500": "500mg", "DOMESIM 20 mg": "20mg", Vascam: "5mg", "Ibu Hera 400": "400mg" };
export const MAJOR = ["Hatacil 500", "DOMESIM 20 mg"];
export const TIMING = "uống lúc 08:00 và 20:00";
/* eslint-disable @typescript-eslint/no-explicit-any */
type Json = any;

export async function startWorkflow(p: Person): Promise<Json> { return ok(p.api.post("/api/v1/intake/workflows")); }
export async function addMedicine(p: Person, wf: Json, name: string, timing = TIMING, dose = "1 viên"): Promise<Json> {
  const rows = (await ok(p.api.get("/api/reference/medications", { params: { q: name } }))).medications;
  const product = rows.find((row: Json) => row.brand_name === name);
  // A name outside the catalogue cannot be typed into the manual form; the patient tells it to the assistant.
  if (!product) return say(p, wf, `Tôi đang uống ${name} 500mg, dạng viên nén, mỗi lần 1 viên, uống lúc 08:00 và 20:00`);
  const known = { source_medication_id: product.source_medication_id, dataset_build: product.dataset_build };
  const strength = STRENGTH[name] ?? "500mg";
  return ok(p.api.post("/api/v1/intake/manual", { data: { workflow_id: wf.workflow_id, revision: wf.revision, ...known,
    medication: { name_raw: name, strength_raw: strength, dosage_form_raw: product.dosage_form || "viên nén", dose_raw: dose,
      administrations: [{ timing_raw: timing, dose_raw: dose, timing_slots_raw: [] }], evidence_text: `${name}, ${strength}, ${dose}, ${timing}` } } }));
}
export const say = (p: Person, wf: Json, text: string): Promise<Json> => ok(p.api.post("/api/v1/intake/messages",
  { data: { workflow_id: wf.workflow_id, revision: wf.revision, text }, timeout: 170000 }));
export async function confirmList(p: Person, wf: Json): Promise<Json> {
  return ok(p.api.post("/api/v1/intake/confirm", { data: { workflow_id: wf.workflow_id, revision: wf.revision, request_key: randomUUID(), explicit_confirmation: true } }));
}
export const assessCall = (p: Person, wf: Json) => p.api.post("/api/v1/intake/actions", { data: { workflow_id: wf.workflow_id, revision: wf.revision,
  request_key: randomUUID(), action: "ASSESS", explicit_request: true } });
/** Draft -> optional confirmation -> optional safety check. */
export async function prescription(p: Person, names: string[], { confirm = true, assess = true, timing = TIMING, dose = "1 viên" } = {}): Promise<Json> {
  let wf = await startWorkflow(p);
  for (const name of names) wf = await addMedicine(p, wf, name, timing, dose);
  if (confirm) wf = await confirmList(p, wf);
  if (confirm && assess) wf = await ok(assessCall(p, wf));
  return wf;
}
/** Opens a page of the medicine flow on the workflow that was prepared through the API. */
export async function openWorkflow(p: Person, wf: Json, path: string) {
  await p.page.goto("/account");
  await p.page.evaluate(([key, id]) => sessionStorage.setItem(key, id), [`msa-intake-workflow:${p.id}`, wf.workflow_id]);
  await p.page.goto(path);
  await idle(p.page);
}
export const entryId = (wf: Json, name: string) => wf.entries.find((e: Json) => e.medication.name_raw === name).entry_version_id as string;
export const scheduleCall = (p: Person, entry: string, times: string[], extra = {}) => p.api.post("/api/v1/reminders/schedules",
  { data: { entry_version_id: entry, times, dose_raw: "1 viên", timezone: "Asia/Ho_Chi_Minh", confirm: true, ...extra } });
export async function hcpId(p: Person, name = "Lê Minh An") {
  const rows = await ok(p.api.get("/api/v1/hcp/providers"));
  return rows.find((row: Json) => row.full_name === name).id as string;
}
export async function sendSchedule(p: Person, schedule: Json, extra = {}): Promise<Json> {
  return ok(p.api.post("/api/v1/hcp/cases", { data: { kind: "SCHEDULE", schedule_id: schedule.id, hcp_id: await hcpId(p), consent: true, ...extra } }), 201);
}
/** A schedule that the HCP approved and the patient activated (reminder on). */
export async function approvedSchedule(browser: Browser, p: Person, names: string[], times: string[], timing: string): Promise<Json> {
  const wf = await prescription(p, names, { timing });
  const schedule = await ok(scheduleCall(p, entryId(wf, names[0]), times), 201);
  const sent = await sendSchedule(p, schedule);
  const hcp = await as(browser, "hcp");
  await ok(hcp.api.post(`/api/v1/hcp/cases/${sent.id}/review`, { data: { decision: "APPROVED", notes: "Đồng ý lịch dùng thuốc." } }), 201);
  await hcp.context.close();
  const rows = (await ok(p.api.get("/api/v1/reminders/schedules"))).flatMap((row: Json) => [row, row.pending_proposal ?? []].flat());
  await ok(p.api.post(`/api/v1/reminders/schedules/${rows.find((row: Json) => row.review_decision === "APPROVED" && row.verification_status === "UNVERIFIED").id}/activate`));
  return { wf, case: sent, schedule: (await ok(p.api.get("/api/v1/reminders/schedules")))[0] };
}
/** Local HH:MM at least `offset` full minutes ahead and the moment it is due. */
export function nextMinute(offset = 1) {
  const due = new Date(Date.now() + (offset + 1) * 60000); due.setSeconds(0, 0);
  return { time: due.toLocaleTimeString("en-GB", { timeZone: "Asia/Ho_Chi_Minh", hour: "2-digit", minute: "2-digit" }), due };
}
export const until = (due: Date, extra = 3000) => new Promise<void>((done) => setTimeout(done, Math.max(0, due.getTime() + extra - Date.now())));
export const reads = (value: string | null) => (value ?? "").replace(/\s+/g, " ").trim();
