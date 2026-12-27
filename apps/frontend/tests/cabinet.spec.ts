import { test, expect } from "./coverage";
import type { Page } from "@playwright/test";
import type { CabinetBody, CabinetItem } from "../src/api";
import { login } from "./intake-fixture";
import { profileFixture } from "./profile-fixture";

const item = (id: string, name: string, changes: Partial<CabinetItem> = {}): CabinetItem => ({
  id, name, expires_on: null, use_status: "CURRENT", product_id: null, product_name: null, manufacturer: null,
  expiry_status: "UNKNOWN", ...changes });
const expired = item("a", "Amoxicillin 500 mg", { expires_on: "2026-01-31", expiry_status: "EXPIRED" });
const valid = item("b", "Paracetamol 500 mg", { expires_on: "2028-06-30", expiry_status: "VALID" });

/** In-memory cabinet API. The expiry status is the server's; new items are returned as valid. */
async function open(page: Page, items: CabinetItem[] = []) {
  const bodies: CabinetBody[] = [];
  const store = { items, bodies, failing: false };
  await profileFixture(page);
  await page.route(/\/api\/v1\/cabinet(\/.*)?$/, (route) => {
    const request = route.request();
    const id = new URL(request.url()).pathname.split("/")[4];
    if (store.failing) return route.fulfill({ status: 503, json: { error: { code: "UNAVAILABLE", message: "Core database is unavailable" } } });
    if (request.method() === "GET") return route.fulfill({ json: { items: store.items } });
    if (request.method() === "DELETE") {
      store.items = store.items.filter((row) => row.id !== id);
      return route.fulfill({ status: 204 });
    }
    const body = request.postDataJSON() as CabinetBody;
    bodies.push(body);
    const saved = item(id ?? `new-${bodies.length}`, body.name, { ...body, expiry_status: body.expires_on ? "VALID" : "UNKNOWN" });
    store.items = id ? store.items.map((row) => (row.id === id ? saved : row)) : [...store.items, saved];
    return route.fulfill({ status: id ? 200 : 201, json: saved });
  });
  await login(page);
  await page.goto("/cabinet");
  return store;
}

test("patient adds the first medicine from an empty cabinet", { tag: ["@UC-19", "@F-19.0"] }, async ({ page }) => {
  const { bodies } = await open(page);
  await expect(page.getByRole("heading", { name: "Tủ thuốc đang trống" })).toBeVisible();
  await page.getByRole("button", { name: "Thêm thuốc" }).click();
  await page.getByLabel("Tên thuốc").fill("Paracetamol 500 mg");
  await page.getByLabel("Hạn dùng", { exact: true }).fill("2028-06-30");
  await page.getByRole("button", { name: "Lưu", exact: true }).click();
  const row = page.getByRole("listitem").filter({ hasText: "Paracetamol 500 mg" });
  await expect(row).toContainText("Còn hạn");
  await expect(row).toContainText("Hạn dùng 30/06/2028");
  expect(bodies).toEqual([{ name: "Paracetamol 500 mg", expires_on: "2028-06-30", use_status: "CURRENT", product_id: null }]);
});

for (const [state, items] of [["an empty", []], ["a filled", [valid]]] as const)
  test(`${state} cabinet says its medicines are not checked for interactions`, { tag: ["@UC-19", "@F-19.0"] }, async ({ page }) => {
    await open(page, [...items]);
    const notice = page.locator(".notice--info");
    await expect(notice).toContainText("Thuốc trong tủ chưa được kiểm tra tương tác");
    await expect(notice).toContainText("không tự động được đưa vào bước kiểm tra tương tác, kể cả thuốc đang dùng");
    await notice.getByRole("link", { name: "Nhập thuốc để kiểm tra" }).click();
    await expect(page).toHaveURL("/intake?mode=manual");
  });

test("patient updates the expiry date and usage status", { tag: ["@UC-19", "@F-19.0"] }, async ({ page }) => {
  const { bodies } = await open(page, [valid]);
  await page.getByRole("button", { name: "Sửa Paracetamol 500 mg" }).click();
  await expect(page.getByLabel("Hạn dùng", { exact: true })).toHaveValue("2028-06-30");
  await page.getByLabel("Hạn dùng", { exact: true }).fill("");
  await page.getByLabel("Tình trạng dùng").selectOption("DISCONTINUED");
  await page.getByRole("button", { name: "Lưu", exact: true }).click();
  const row = page.getByRole("listitem").filter({ hasText: "Paracetamol 500 mg" });
  await expect(row).toContainText("Không dùng nữa");
  await expect(row).toContainText("Chưa có hạn dùng");
  expect(bodies[0]).toMatchObject({ expires_on: null, use_status: "DISCONTINUED" });
});

test("expired medicines can be listed on their own", { tag: ["@UC-19", "@F-19.0"] }, async ({ page }) => {
  await open(page, [expired, valid]);
  await page.getByRole("button", { name: "Hết hạn hoặc sắp hết hạn (1)" }).click();
  await expect(page.locator(".cabinet-list li")).toHaveCount(1);
  await expect(page.locator(".cabinet-list li")).toContainText("Amoxicillin 500 mg");
  await page.getByRole("button", { name: "Tất cả (2)" }).click();
  await expect(page.locator(".cabinet-list li")).toHaveCount(2);
});

test("removing asks first and keeping changes nothing", { tag: ["@UC-19", "@F-19.0"] }, async ({ page }) => {
  await open(page, [expired, valid]);
  await page.getByRole("button", { name: "Gỡ Amoxicillin 500 mg" }).click();
  await page.getByRole("button", { name: "Giữ lại" }).click();
  await expect(page.locator(".cabinet-list li")).toHaveCount(2);
  await page.getByRole("button", { name: "Gỡ Amoxicillin 500 mg" }).click();
  await page.getByRole("button", { name: "Gỡ thuốc" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Đã gỡ Amoxicillin 500 mg." })).toBeVisible();
  await expect(page.locator(".cabinet-list li")).toHaveCount(1);
});

test("a catalog product is linked only by choosing it, and renaming clears the link", { tag: ["@UC-19", "@F-19.0"] }, async ({ page }) => {
  await page.route("**/api/reference/medications?*", (route) => route.fulfill({ json: { dataset_build: "test",
    medications: [{ id: "product-1", brand_name: "Panadol", dosage_form: "Viên nén", manufacturer: "GSK" }] } }));
  const { bodies } = await open(page, [valid]);
  await page.getByRole("button", { name: "Thêm thuốc" }).click();
  const product = page.getByLabel("Sản phẩm trong danh mục");
  for (const choose of [true, false]) {
    await page.getByLabel("Tên thuốc").fill(choose ? "Panadol" : "Panadol khác");
    await expect(product).toHaveCount(0);
    await page.getByRole("button", { name: "Tìm trong danh mục" }).click();
    await expect(product).toHaveValue("");
    if (choose) await product.selectOption("product-1");
  }
  await page.getByRole("button", { name: "Lưu", exact: true }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  expect(bodies[0].product_id).toBeNull();
  await page.getByRole("button", { name: "Sửa Paracetamol 500 mg" }).click();
  await page.getByRole("button", { name: "Tìm trong danh mục" }).click();
  await product.selectOption("product-1");
  await page.getByRole("button", { name: "Lưu", exact: true }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  expect(bodies[1].product_id).toBe("product-1");
});

test("errors keep the entered data and the list can be loaded again", { tag: ["@UC-19"] }, async ({ page }) => {
  const store = await open(page, [valid]);
  await page.getByRole("button", { name: "Thêm thuốc" }).click();
  await page.getByLabel("Tên thuốc").fill("Vitamin C");
  store.failing = true;
  await page.getByRole("button", { name: "Lưu", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("Core database is unavailable");
  await expect(page.getByLabel("Tên thuốc")).toHaveValue("Vitamin C");
  await page.reload();
  await expect(page.locator(".notice--warning")).toContainText("Core database is unavailable");
  store.failing = false;
  await page.getByRole("button", { name: "Thử lại" }).click();
  await expect(page.locator(".cabinet-list li")).toHaveCount(1);
});

for (const width of [375, 1440])
  test(`cabinet and editor fit a ${width}px screen`, { tag: ["@UC-19"] }, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await open(page, [expired, item("c", "Thuốc có tên rất dài ".repeat(6), { product_id: "p", product_name: "Panadol Extra", manufacturer: "GSK" }), valid]);
    await expect(page.locator(".cabinet-list li")).toHaveCount(3);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/cabinet-${width}.png`, fullPage: true });
    await page.getByRole("button", { name: "Thêm thuốc" }).click();
    expect(await page.getByRole("dialog").evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(true);
    if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/cabinet-editor-${width}.png` });
  });
