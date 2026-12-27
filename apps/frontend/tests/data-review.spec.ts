import { test, expect } from "./coverage";
import type { Page } from "@playwright/test";
import type { ReferenceDecision, ReviewDecision, ReviewRecordDetail, ReviewSubject } from "../src/api";

const BUILD = "a".repeat(64);
const subject = (type: ReviewSubject["type"], id: string): ReviewSubject =>
  ({ type, id, decision: null, decision_id: null, source: { locator: `${type.toLowerCase()}.csv#${id}`, sha256: "b".repeat(64) } });
const medicine = (n: number, unmapped = false): ReviewRecordDetail => ({
  dataset_build: BUILD, brand_name: `Thuốc thử ${n}`, dosage_form: "Viên nén", manufacturer: "Nhà máy tổng hợp", registration: `VD-${n}`,
  subject: subject("MEDICATION", `PC_${n}`), history: [],
  components: [
    { name: "Paracetamol", text: "Paracetamol 500mg", subject: subject("COMPONENT", `CC_${n}a`),
      mapping: { target_id: "DDInter14", target_name: "Acetaminophen", subject: subject("DDINTER_MAPPING", `DD_${n}`) } },
    ...(unmapped ? [{ name: "Hoạt chất lạ", text: "Hoạt chất lạ 5mg", subject: subject("COMPONENT", `CC_${n}b`), mapping: null }] : []),
  ],
});

/** In-memory review API for the signed-in reviewer. */
async function open(page: Page, path: string, count = 3) {
  const server = { records: Array.from({ length: count }, (_, n) => medicine(n + 1, n === 1)), failing: false, stale: false,
    sent: [] as Record<string, unknown>[], decisions: [] as ReferenceDecision[] };
  const subjectsOf = (row: ReviewRecordDetail) => [row.subject, ...row.components.flatMap((item) => [item.subject, ...(item.mapping ? [item.mapping.subject] : [])])];
  await page.route("**/api/v1/reference-review/**", (route) => {
    const request = route.request(), url = new URL(request.url()), [, , , , area, id, action] = url.pathname.split("/");
    if (server.failing) return route.fulfill({ status: 503, json: { error: { code: "UNAVAILABLE", message: "Dữ liệu tạm thời chưa sẵn sàng" } } });
    const with_ = (decision: ReviewDecision) => server.records.filter((row) => row.subject.decision === decision).length;
    if (area === "summary") return route.fulfill({ json: { total: count, accepted: with_("ACCEPT"), needs_correction: with_("PROPOSE_CORRECTION"),
      rejected: with_("REJECT"), unreviewed: server.records.filter((row) => !row.subject.decision).length } });
    if (area === "history") return route.fulfill({ json: { total: server.decisions.length, page: 1, page_size: 30, decisions: server.decisions } });
    if (!id) {
      const { q, status, unmapped, page: number } = Object.fromEntries(url.searchParams);
      const rows = server.records.filter((row) => row.brand_name.toLowerCase().includes((q ?? "").toLowerCase())
        && (!status || (status === "UNREVIEWED" ? !row.subject.decision : row.subject.decision === status))
        && (unmapped !== "true" || row.components.some((item) => !item.mapping)));
      return route.fulfill({ json: { total: rows.length, page: Number(number), page_size: 30, records: rows.slice((Number(number) - 1) * 30, Number(number) * 30).map((row) => ({
        id: row.subject.id, brand_name: row.brand_name, ingredients: row.components.map((item) => item.name).join(", "),
        decision: row.subject.decision, unmapped: row.components.some((item) => !item.mapping) })) } });
    }
    const record = server.records.find((row) => row.subject.id === id);
    if (!record) return route.fulfill({ status: 404, json: { error: { code: "NOT_FOUND", message: "Không tìm thấy bản ghi" } } });
    if (action) {
      const body = request.postDataJSON(), target = subjectsOf(record).find((row) => row.id === body.subject_id)!;
      server.sent.push(body);
      if (server.stale) {
        server.stale = false;
        Object.assign(record.subject, { decision: "REJECT", decision_id: "other" });
        return route.fulfill({ status: 409, json: { error: { code: "CONFLICT", message: "reload" } } });
      }
      const decision: ReferenceDecision = { id: `d${server.sent.length}`, subject_type: body.subject_type, source_record_id: body.subject_id, decision: body.decision,
        reason: body.reason, decided_at: "2026-12-27T03:00:00Z", reviewer: "Lê Quang Huy", current_build: true, brand_name: record.brand_name, medication_id: id };
      Object.assign(target, { decision: decision.decision, decision_id: decision.id });
      record.history = [decision, ...record.history];
      server.decisions.unshift(decision);
    }
    return route.fulfill({ status: action ? 201 : 200, json: record });
  });
  expect((await page.request.post("/api/auth/login", { data: { email: "huy.demo@example.com", password: "Huy-review-2026" } })).status()).toBe(200);
  await page.goto(path);
  return server;
}

test("reviewer accepts a medicine and finds the decision in history", { tag: ["@UC-14", "@F-14.0"] }, async ({ page }) => {
  const server = await open(page, "/reviewer");
  await expect(page.getByRole("link", { name: /3\s*Chưa rà soát/ })).toBeVisible();
  await page.getByRole("link", { name: "Rà soát thuốc" }).click();
  await page.getByRole("link", { name: /Thuốc thử 1/ }).click();
  await expect(page.getByRole("main")).toContainText("Trên nhãn: Paracetamol 500mg");
  await expect(page.getByRole("main")).toContainText("DDInter: Acetaminophen (DDInter14)");
  await page.getByLabel("Đúng nguồn").check();
  await page.getByLabel("Lý do").fill("  Khớp số đăng ký  ");
  await page.getByRole("button", { name: "Lưu quyết định" }).click();
  await expect(page.getByRole("status")).toHaveText("Đã lưu quyết định.");
  expect(server.sent).toEqual([{ subject_type: "MEDICATION", subject_id: "PC_1", decision: "ACCEPT", reason: "Khớp số đăng ký", dataset_build: BUILD, seen_decision_id: null }]);
  await expect(page.getByRole("heading", { level: 1 }).locator("xpath=../..")).toContainText("Đúng nguồn");
  await page.getByRole("link", { name: "Lịch sử duyệt" }).first().click();
  await expect(page.getByRole("listitem").filter({ hasText: "Thuốc thử 1" })).toContainText("Khớp số đăng ký");
});

test("a wrong mapping is rejected on its own and a reason is required", { tag: ["@UC-14", "@F-14.1"] }, async ({ page }) => {
  const server = await open(page, "/reviewer/records/PC_1");
  await page.getByLabel("Phần được rà soát").selectOption({ label: "Mã DDInter của Paracetamol" });
  await page.getByLabel("Không dùng").check();
  await page.getByLabel("Lý do").fill("   ");
  await page.getByRole("button", { name: "Lưu quyết định" }).click();
  expect(server.sent).toEqual([]);
  await page.getByLabel("Lý do").fill("Sai hoạt chất");
  await page.getByRole("button", { name: "Lưu quyết định" }).click();
  await expect(page.getByRole("status")).toHaveText("Đã lưu quyết định.");
  expect(server.sent[0]).toMatchObject({ subject_type: "DDINTER_MAPPING", subject_id: "DD_1", decision: "REJECT" });
  await expect(page.getByRole("listitem").filter({ hasText: "Trên nhãn" })).toContainText("Không dùng");
});

test("filters find medicines by name, status and missing mapping, page by page", { tag: ["@UC-14", "@F-14.0"] }, async ({ page }) => {
  await open(page, "/reviewer/queue", 35);
  await expect(page.getByRole("heading", { name: "35 thuốc" })).toBeVisible();
  await page.getByRole("button", { name: "Trang sau" }).click();
  await expect(page.getByRole("link", { name: /Thuốc thử 31/ })).toBeVisible();
  await page.getByLabel("Có hoạt chất thiếu mã DDInter").click();
  await expect(page.getByRole("heading", { name: "1 thuốc" })).toBeVisible();
  await expect(page.getByRole("link", { name: /Thuốc thử 2/ })).toContainText("Thiếu mã DDInter");
  await page.getByLabel("Có hoạt chất thiếu mã DDInter").click();
  await page.getByLabel("Tìm tên thuốc").fill("thử 35");
  await expect(page.getByRole("link", { name: /Thuốc thử 35/ })).toBeVisible();
  await page.reload();
  await expect(page.getByLabel("Tìm tên thuốc")).toHaveValue("thử 35");
  await page.getByLabel("Trạng thái").selectOption("Đúng nguồn");
  await expect(page.getByText("Không có thuốc phù hợp")).toBeVisible();
});

test("a record that changed meanwhile must be reloaded before deciding", { tag: ["@UC-14", "@F-14.2"] }, async ({ page }) => {
  const server = await open(page, "/reviewer/records/PC_1");
  server.stale = true;
  await page.getByLabel("Đúng nguồn").check();
  await page.getByLabel("Lý do").fill("Khớp nguồn");
  await page.getByRole("button", { name: "Lưu quyết định" }).click();
  await expect(page.getByText("quyết định chưa được lưu")).toBeVisible();
  await page.getByRole("button", { name: "Tải bản mới" }).click();
  await expect(page.getByRole("heading", { level: 1 }).locator("xpath=../..")).toContainText("Không dùng");
  await expect(page.getByLabel("Lý do")).toHaveValue("Khớp nguồn");
  await page.getByRole("button", { name: "Lưu quyết định" }).click();
  await expect(page.getByRole("status")).toHaveText("Đã lưu quyết định.");
  expect(server.sent[1].seen_decision_id).toBe("other");
});

test("loading failures can be retried and an unknown record is reported", { tag: ["@UC-14"] }, async ({ page }) => {
  const server = await open(page, "/dashboard");
  server.failing = true;
  await page.goto("/reviewer/queue");
  await expect(page.getByText("Dữ liệu tạm thời chưa sẵn sàng")).toBeVisible();
  server.failing = false;
  await page.getByRole("button", { name: "Thử lại" }).click();
  await expect(page.getByRole("link", { name: /Thuốc thử 1/ })).toBeVisible();
  await page.goto("/reviewer/records/PC_99");
  await expect(page.getByText("Không tìm thấy bản ghi")).toBeVisible();
  await page.goto("/reviewer/history");
  await expect(page.getByText("Chưa có quyết định nào")).toBeVisible();
});

test("only a data reviewer opens the review pages", { tag: ["@UC-14"] }, async ({ page }) => {
  await open(page, "/reviewer");
  for (const [name, password, home] of [["an", "An-hcp-2026", "/hcp"], ["mai", "Mai-patient-2026", "/dashboard"]]) {
    await page.request.post("/api/auth/logout");
    await page.request.post("/api/auth/login", { data: { email: `${name}.demo@example.com`, password } });
    await page.goto("/reviewer/records/PC_1");
    await expect(page).toHaveURL(home);
  }
});

test("review pages fit on a phone and a desktop", { tag: ["@UC-14"] }, async ({ page }) => {
  test.setTimeout(90_000);
  const server = await open(page, "/reviewer");
  server.records[1].brand_name = "Essium 40 mg Powder For Solution For I.V. Injection/Infusion";
  server.records[1].subject.source.locator = "medications.csv#PC_001b429ce8d5d80f299f4d5e";
  Object.assign(server.records[0].subject, { decision: "PROPOSE_CORRECTION", decision_id: "d0" });
  server.decisions = server.records[1].history = [{ id: "d0", subject_type: "MEDICATION", source_record_id: "PC_1", decision: "PROPOSE_CORRECTION", reason: "Thiếu hàm lượng trên nhãn",
    decided_at: "2026-12-27T03:00:00Z", reviewer: "Lê Quang Huy", current_build: true, brand_name: "Thuốc thử 1", medication_id: "PC_1" }];
  for (const width of [375, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    for (const [shot, path] of [["home", "/reviewer"], ["queue", "/reviewer/queue?status=ALL"], ["record", "/reviewer/records/PC_2"], ["history", "/reviewer/history"]]) {
      await page.goto(path);
      await expect(page.getByRole("main")).toContainText(shot === "queue" || shot === "record" ? "Essium" : "Thiếu hàm lượng");
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `${path} at ${width}`).toBe(true);
      if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/review-${shot}-${width}.png`, fullPage: true });
    }
  }
});
