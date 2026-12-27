import type { Browser, Page } from "@playwright/test";
import { test as base, expect } from "../tests/coverage";

// Scenarios on the real API and PostgreSQL. Nothing is mocked; every patient is a new synthetic account.
export { expect };
let opened: Page[] = [];
/** Closes the sessions of a scenario when it ends; pages left open keep refreshing and slow down the next ones. */
export const test = base.extend<{ sessions: void }>({
  sessions: [async ({ browser: _ }, use) => {
    await use();
    for (const page of opened.splice(0)) await page.context().close();
  }, { auto: true }],
});
/** Keep a session for the following scenarios of a serial group. */
export const keepOpen = (page: Page) => { opened = opened.filter((item) => item !== page); };

const STAFF = {
  hcp: ["an.demo@example.com", "An-hcp-2026"], multi: ["multi.demo@example.com", "Multi-role-2026"],
  reviewer: ["huy.demo@example.com", "Huy-review-2026"], support: ["khoa.demo@example.com", "Khoa-support-2026"],
  admin: ["ha.demo@example.com", "Ha-admin-2026"],
} as const;
export type Account = { id: string; name: string; email: string; password: string };
let counter = 0;
/** Unique within the run, so a scenario never finds the records of another one. */
export const unique = (label: string) => `${label} ${Date.now().toString(36)}${counter++}`;

async function session(browser: Browser, email: string, password: string) {
  const page = await (await browser.newContext()).newPage();
  opened.push(page);
  await page.addLocatorHandler(page.getByRole("button", { name: "Nhắc lại sau 7 ngày", exact: true }), (button) => button.click());
  const response = await page.request.post("/api/auth/login", { data: { email, password } });
  expect(response.status(), `sign in ${email}`).toBe(200);
  return page;
}
export const staff = (browser: Browser, role: keyof typeof STAFF) => session(browser, ...STAFF[role]);
export const signIn = (browser: Browser, account: Account) => session(browser, account.email, account.password);

/** Call the API with the session of the page; fails on any status other than the expected one. */
export async function call<T = any>(page: Page, method: string, path: string, data?: unknown, status = 200): Promise<T> {
  const response = await page.request.fetch(path, { method, data });
  expect(response.status(), `${method} ${path}: ${await response.text()}`).toBe(status);
  return status === 204 ? undefined as T : response.json();
}

export async function newAccount(browser: Browser, roleCode = "patient"): Promise<Account> {
  const admin = await staff(browser, "admin");
  const name = unique("Synthetic"), email = `${name.replace(" ", ".").toLowerCase()}@example.com`;
  const created = await call(admin, "POST", "/api/admin/accounts", { email, fullName: name, roleCode }, 201);
  await admin.context().close();
  return { id: created.id, name, email, password: created.temporaryPassword };
}
export async function patient(browser: Browser) {
  const account = await newAccount(browser);
  const page = await signIn(browser, account);
  // The profile reminder opens once the profile has loaded, and would take the text a scenario is filling in.
  await page.addInitScript((id) => localStorage.setItem(`profile-reminder:${id}`, String(Date.now() + 86_400_000)), account.id);
  return { account, page };
}

// The synthetic interaction data holds one severe pair: Hatacil 500 (clarithromycin) and DOMESIM 20 mg (simvastatin).
export const HATACIL = { name: "Hatacil 500", strength: "500mg" }, DOMESIM = { name: "DOMESIM 20 mg", strength: "20mg" };
type Medicine = typeof HATACIL;

/** Confirm medicines through the intake API and, unless told otherwise, run the safety check (it needs two medicines). */
export async function confirmedMedicines(page: Page, medicines: Medicine[], { times = ["08:00"], assess = true } = {}) {
  let review = await call(page, "POST", "/api/v1/intake/workflows", {});
  for (const { name, strength } of medicines) {
    const catalog = await call(page, "GET", `/api/reference/medications?q=${encodeURIComponent(name)}`);
    const product = catalog.medications.find((row: { brand_name: string }) => row.brand_name === name);
    review = await call(page, "POST", "/api/v1/intake/manual", {
      workflow_id: review.workflow_id, revision: review.revision, dataset_build: catalog.dataset_build, source_medication_id: product.source_medication_id,
      medication: { name_raw: name, strength_raw: strength, dosage_form_raw: product.dosage_form, dose_raw: "1 viên", evidence_text: name,
        administrations: times.map((timing_raw) => ({ timing_raw, dose_raw: "1 viên" })) } });
  }
  const request = () => ({ workflow_id: review.workflow_id, revision: review.revision, request_key: crypto.randomUUID() });
  review = await call(page, "POST", "/api/v1/intake/confirm", { ...request(), explicit_confirmation: true });
  if (assess) await call(page, "POST", "/api/v1/intake/actions", { ...request(), action: "ASSESS", explicit_request: true });
  return call<{ id: string; name: string }[]>(page, "GET", "/api/v1/reminders/entries");
}

export const schedule = (page: Page, entry: string, times = ["08:00"]) => call(page, "POST", "/api/v1/reminders/schedules",
  { entry_version_id: entry, times, dose_raw: "1 viên", timezone: "Asia/Ho_Chi_Minh", confirm: true }, 201);

export async function providerId(page: Page, name = "Lê Minh An") {
  const rows = await call<{ id: string; full_name: string }[]>(page, "GET", "/api/v1/hcp/providers");
  return rows.find((row) => row.full_name === name)!.id;
}
/** A patient with two checked medicines, a schedule for Hatacil 500 and an open review request for it to Lê Minh An. */
export async function waitingCase(browser: Browser, times = ["08:00"]) {
  const { account, page } = await patient(browser);
  const entry = (await confirmedMedicines(page, [HATACIL, DOMESIM])).find((row) => row.name === HATACIL.name)!;
  const saved = await schedule(page, entry.id);
  const request = await call(page, "POST", "/api/v1/hcp/cases", { kind: "SCHEDULE", schedule_id: saved.id, times, dose_raw: "1 viên",
    hcp_id: await providerId(page), consent: true }, 201);
  return { account, page, entry, schedule: saved, request };
}
/** The clock time in Vietnam, `minutes` from now, as HH:MM. */
export const clock = (minutes: number) => new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: "Asia/Ho_Chi_Minh" })
  .format(Date.now() + minutes * 60_000);
