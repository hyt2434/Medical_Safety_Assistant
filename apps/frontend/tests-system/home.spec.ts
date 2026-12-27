import { test, expect, call, confirmedMedicines, DOMESIM, HATACIL, patient, schedule, staff, waitingCase } from "./helpers";

// The first page after sign-in shows the records of the account, never sample data.
const sample = /Clopidogrel|Getzome|Amlodipine|mẫu|minh họa|mô phỏng/;

test("a new patient sees an empty overview and medicine list", { tag: ["@UC-07", "@UC-10", "@real-api"] }, async ({ browser }) => {
  const { page } = await patient(browser);
  await page.goto("/dashboard");
  const main = page.getByRole("main");
  await expect(main).toContainText("Hôm nay chưa có lịch dùng thuốc.");
  await expect(main).toContainText("Chưa có thuốc nào được xác nhận.");
  await expect(main).not.toContainText(sample);
  await page.getByRole("link", { name: "Xem danh sách thuốc" }).click();
  await expect(page.getByText("Chưa có thuốc", { exact: true })).toBeVisible();
  await expect(main).not.toContainText(sample);
});

test("the overview and medicine list show confirmed medicines and today's schedule", { tag: ["@UC-07", "@F-07.0", "@UC-10", "@real-api"] }, async ({ browser }) => {
  const { page } = await patient(browser);
  const entries = await confirmedMedicines(page, [HATACIL, DOMESIM], { times: ["23:59"] });
  const entry = entries.find((row) => row.name === HATACIL.name)!;
  await schedule(page, entry.id, ["23:59"]);
  await page.goto("/dashboard");
  const main = page.getByRole("main");
  await expect(main).toContainText("2 thuốc");
  await expect(main).toContainText("23:59, Hatacil 500");
  await expect(main).toContainText("0/1 liều");
  await expect(main).not.toContainText(sample);
  await page.goto("/medications");
  const card = page.locator(".card").filter({ has: page.getByRole("heading", { name: /Hatacil 500/ }) });
  await expect(card).toContainText("Giờ dùng: 23:59");
  await expect(card).toContainText("Chưa ghi nhận");
  await expect(page.locator(".card").filter({ has: page.getByRole("heading", { name: /DOMESIM/ }) })).toContainText("Tạo lịch nhắc");
});

test("a clinician's overview lists the waiting cases and drops an answered one", { tag: ["@UC-05", "@F-05.0", "@real-api"] }, async ({ browser }) => {
  const { request } = await waitingCase(browser);
  const page = await staff(browser, "hcp");
  await page.goto("/hcp");
  const row = page.locator(`a[href="/hcp/case/${request.id}"]`);
  await expect(row).toContainText("Chờ chuyên gia");
  await expect(page.getByRole("main")).not.toContainText(sample);
  await call(page, "POST", `/api/v1/hcp/cases/${request.id}/review`, { decision: "REJECTED", notes: "Synthetic" }, 201);
  await page.reload();
  await expect(page.getByRole("heading", { name: "Ca cần xử lý" })).toBeVisible();
  await expect(row).toHaveCount(0);
});
