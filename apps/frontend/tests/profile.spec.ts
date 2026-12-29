import { test, expect } from "./coverage";
import { fixture, login } from "./intake-fixture";
import { profileFixture, record } from "./profile-fixture";

test("patient declares an allergy with its source and sees it after reloading", { tag: ["@UC-18", "@F-18.0", "@F-18.1", "@F-18.3"] }, async ({ page }) => {
  const { saves } = await profileFixture(page);
  await login(page);
  await page.goto("/profile");
  const allergies = page.getByRole("region", { name: "Dị ứng", exact: true });
  await expect(allergies).toContainText("Chưa khai báo");
  await page.getByRole("button", { name: /^(Khai báo|Sửa) Dị ứng$/ }).click();
  await page.getByLabel("Nội dung").fill("Penicillin");
  await page.getByLabel("Nguồn").selectOption("CLINICIAN");
  await page.getByLabel("Tôi chưa chắc chắn").check();
  await page.getByRole("button", { name: "Xác nhận và lưu" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Đã lưu dị ứng." })).toBeVisible();
  expect(saves).toEqual([{ category: "allergies", body: { state: "KNOWN", version: null, confirm: true,
    items: [{ text: "Penicillin", source: "CLINICIAN", uncertain: true }] } }]);
  await page.reload();
  await expect(allergies).toContainText("Penicillin");
  await expect(allergies).toContainText("Bác sĩ cho biết, chưa chắc chắn");
  await expect(allergies).toContainText("Cập nhật 20/12/2026");
});

test("none and unknown are different answers and cancelling changes nothing", { tag: ["@UC-18", "@F-18.0", "@F-18.4"] }, async ({ page }) => {
  const { saves } = await profileFixture(page);
  await login(page);
  await page.goto("/profile");
  const conditions = page.getByRole("region", { name: "Bệnh nền", exact: true });
  await page.getByRole("button", { name: /^(Khai báo|Sửa) Bệnh nền$/ }).click();
  await page.getByRole("combobox", { name: "Tình trạng", exact: true }).selectOption("NONE_REPORTED");
  await page.getByRole("button", { name: "Hủy", exact: true }).click();
  await expect(conditions).toContainText("Chưa khai báo");
  expect(saves).toHaveLength(0);
  for (const [state, shown] of [["NONE_REPORTED", "Không có"], ["UNKNOWN", "Chưa rõ"]]) {
    await page.getByRole("button", { name: /^(Khai báo|Sửa) Bệnh nền$/ }).click();
    await page.getByRole("combobox", { name: "Tình trạng", exact: true }).selectOption(state);
    await page.getByRole("button", { name: "Xác nhận và lưu" }).click();
    await expect(conditions).toContainText(shown);
  }
  expect(saves.map(({ body }) => [body.state, body.items, body.version])).toEqual([
    ["NONE_REPORTED", [], null], ["UNKNOWN", [], "version-1"]]);
});

test("medicine history separates current and stopped medicines and checks the dates", { tag: ["@UC-18", "@F-18.2"] }, async ({ page }) => {
  const { saves } = await profileFixture(page);
  await login(page);
  await page.goto("/profile");
  await page.getByRole("button", { name: /^(Khai báo|Sửa) Thuốc đã và đang dùng$/ }).click();
  await page.getByLabel("Nội dung").fill("Aspirin 81 mg");
  await expect(page.getByLabel("Ngừng", { exact: true })).toHaveCount(0);
  await page.getByLabel("Tình trạng dùng").selectOption("DISCONTINUED");
  await page.getByLabel("Bắt đầu").fill("2026-05-02");
  await page.getByLabel("Ngừng", { exact: true }).fill("2026-05-01");
  await page.getByRole("button", { name: "Xác nhận và lưu" }).click();
  await expect(page.getByRole("alert")).toContainText("Ngày ngừng phải sau ngày bắt đầu");
  expect(saves).toHaveLength(0);
  await page.getByLabel("Ngừng", { exact: true }).fill("2026-06-01");
  await page.getByRole("button", { name: "Thêm mục" }).click();
  await page.getByLabel("Nội dung").nth(1).fill("Amlodipine 5 mg");
  await page.getByRole("button", { name: "Xác nhận và lưu" }).click();
  const history = page.getByRole("region", { name: "Thuốc đã và đang dùng", exact: true });
  await expect(history).toContainText("Đã ngừng, từ 2/5/2026 đến 1/6/2026");
  await expect(history).toContainText("Đang dùng");
});

test("a change made elsewhere is not overwritten", { tag: ["@UC-18", "@F-18.5"] }, async ({ page }) => {
  const item = { text: "Tăng huyết áp", source: "SELF" as const, uncertain: false };
  const { profile } = await profileFixture(page, { conditions: record("KNOWN", [item], "first") });
  await login(page);
  await page.goto("/profile");
  await page.getByRole("button", { name: /^(Khai báo|Sửa) Bệnh nền$/ }).click();
  profile.conditions = record("KNOWN", [{ ...item, text: "Đái tháo đường" }], "second");
  await page.getByLabel("Nội dung").fill("Hen suyễn");
  await page.getByRole("button", { name: "Xác nhận và lưu" }).click();
  await expect(page.getByRole("alert")).toContainText("vừa được sửa ở nơi khác");
  await page.reload();
  await expect(page.getByRole("region", { name: "Bệnh nền", exact: true })).toContainText("Đái tháo đường");
});

test("a failed load shows the error and can be retried", { tag: ["@UC-18"] }, async ({ page }) => {
  await login(page);
  let failing = true;
  await profileFixture(page);
  await page.route("**/api/v1/profile", (route) => failing
    ? route.fulfill({ status: 503, json: { error: { code: "UNAVAILABLE", message: "Core database is unavailable" } } })
    : route.fallback());
  await page.goto("/profile");
  await expect(page.locator(".notice--warning")).toContainText("Core database is unavailable");
  failing = false;
  await page.getByRole("button", { name: "Thử lại" }).click();
  await expect(page.getByRole("region", { name: "Dị ứng", exact: true })).toContainText("Chưa khai báo");
});

test("the reminder appears only while allergies or conditions are not declared", { tag: ["@UC-18"] }, async ({ page }) => {
  const { profile } = await profileFixture(page, { conditions: record("NONE_REPORTED", [], "first") });
  await page.request.post("/api/auth/login", { data: { email: "mai.demo@example.com", password: "Mai-patient-2026" } });
  await page.goto("/dashboard");
  const reminder = page.getByRole("region", { name: "Hoàn thiện hồ sơ" });
  // Never promise a better drug check: the check does not read the profile.
  await expect(reminder).toContainText("Hệ thống chưa dùng thông tin này khi kiểm tra tương tác thuốc");
  await expect(reminder).toBeVisible();
  await page.getByRole("link", { name: "Điền hồ sơ" }).click();
  await expect(page).toHaveURL("/profile");
  profile.allergies = record("UNKNOWN", [], "second");
  const answered = page.waitForResponse("**/api/v1/profile");
  await page.getByRole("navigation", { name: "Điều hướng chính" }).getByRole("link", { name: "Tổng quan" }).click();
  await answered;
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(reminder).toHaveCount(0);
});

test("a late profile answer never interrupts typing; the reminder waits on the dashboard", { tag: ["@UC-18"] }, async ({ page }) => {
  await fixture(page);
  await profileFixture(page);
  let release = () => {};
  const held = new Promise<void>((resolve) => { release = resolve; });
  let asked = 0;
  await page.route("**/api/v1/profile", async (route) => { asked += 1; await held; await route.fallback(); });
  await page.request.post("/api/auth/login", { data: { email: "mai.demo@example.com", password: "Mai-patient-2026" } });
  await page.goto("/intake?mode=manual");
  const search = page.getByLabel("Tìm thuốc trong danh mục", { exact: true });
  await expect(search).toBeEnabled(); // The form is locked until the saved list has loaded.
  await search.pressSequentially("Klar");
  await search.pressSequentially(" 500");
  await expect(search).toHaveValue("Klar 500");
  const reminder = page.getByRole("region", { name: "Hoàn thiện hồ sơ" });
  await expect(reminder).toHaveCount(0);
  expect(asked).toBe(0); // G9.2: only the dashboard asks for the profile.
  await page.getByRole("navigation", { name: "Điều hướng chính" }).getByRole("link", { name: "Tổng quan" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(reminder).toHaveCount(0);
  release();
  await expect(reminder).toBeVisible();
});

for (const width of [375, 1440])
  test(`profile and editor fit a ${width}px screen`, { tag: ["@UC-18"] }, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await profileFixture(page, { allergies: record("KNOWN",
      [{ text: "Penicillin".repeat(12), source: "DOCUMENT", uncertain: true }], "first") });
    await login(page);
    await page.goto("/profile");
    await expect(page.getByRole("region", { name: "Dị ứng", exact: true })).toContainText("Penicillin");
    const fits = () => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth);
    expect(await fits()).toBe(true);
    if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/profile-${width}.png`, fullPage: true });
    await page.getByRole("button", { name: /^(Khai báo|Sửa) Thuốc đã và đang dùng$/ }).click();
    const dialog = page.getByRole("dialog");
    expect(await dialog.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(true);
    if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/profile-editor-${width}.png` });
  });
