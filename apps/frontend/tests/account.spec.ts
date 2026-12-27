import { test, expect } from "./coverage";
import type { Browser, Page } from "@playwright/test";

/** These tests use the real account API of the test server, with accounts they create themselves. */
const PASSWORD = "Synthetic-2027";
let counter = 0;

async function open(browser: Browser, email: string, password: string, width = 1280) {
  const page = await (await browser.newContext({ viewport: { width, height: 900 } })).newPage();
  await page.addLocatorHandler(page.getByRole("button", { name: "Nhắc lại sau 7 ngày", exact: true }), (button) => button.click());
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Mật khẩu").fill(password);
  await page.getByRole("button", { name: "Đăng nhập", exact: true }).click();
  await expect(page).not.toHaveURL("/login");
  return page;
}
const openAdmin = (browser: Browser, width?: number) => open(browser, "ha.demo@example.com", "Ha-admin-2026", width);

/** The administrator creates an account in the page; returns its email and temporary password. */
async function create(admin: Page, role = "Người dùng") {
  const name = `Synthetic ${Date.now()}${counter++}`, email = `${name.replace(" ", ".").toLowerCase()}@example.com`;
  await admin.goto("/admin/accounts");
  await admin.getByRole("button", { name: "Tạo tài khoản" }).click();
  const dialog = admin.getByRole("dialog");
  await dialog.getByLabel("Họ và tên").fill(name);
  await dialog.getByLabel("Email").fill(email);
  await dialog.getByLabel("Vai trò").selectOption({ label: role });
  await dialog.getByRole("button", { name: "Tạo tài khoản" }).click();
  await expect(dialog).toContainText("chỉ hiện một lần");
  const password = await dialog.locator("code").innerText();
  await dialog.getByRole("button", { name: "Xong" }).click();
  return { name, email, password };
}
async function changePassword(page: Page, current: string, next: string, again = next) {
  await page.getByLabel("Mật khẩu hiện tại").fill(current);
  await page.getByLabel(/^Mật khẩu mới/).fill(next);
  await page.getByLabel("Nhập lại mật khẩu mới").fill(again);
  await page.getByRole("button", { name: "Đổi mật khẩu" }).click();
}

test("a new account signs in, changes its name and replaces the temporary password", { tag: ["@UC-15", "@F-15.0", "@F-15.1", "@UC-20", "@F-20.0", "@F-20.1", "@F-20.2", "@F-20.3", "@real-api"] }, async ({ browser }) => {
  const account = await create(await openAdmin(browser));
  const page = await open(browser, account.email, account.password);
  await page.getByRole("link", { name: `Tài khoản của ${account.name}` }).click();
  await expect(page).toHaveURL("/account");
  await expect(page.getByRole("button", { name: "Lưu" })).toBeDisabled();
  await page.getByLabel("Họ và tên").fill("Trần Thử Nghiệm");
  await page.getByRole("button", { name: "Lưu" }).click();
  await expect(page.getByRole("banner")).toContainText("Trần Thử Nghiệm");
  await changePassword(page, account.password, PASSWORD);
  await expect(page.getByRole("status")).toContainText("Đã đổi mật khẩu");
  await page.reload();
  await expect(page.getByLabel("Họ và tên")).toHaveValue("Trần Thử Nghiệm");
  await open(browser, account.email, PASSWORD);
});

test("a refused password change keeps the old password and the session", { tag: ["@UC-20", "@F-20.4", "@real-api"] }, async ({ browser }) => {
  const account = await create(await openAdmin(browser));
  const page = await open(browser, account.email, account.password);
  await page.goto("/account");
  await changePassword(page, account.password, PASSWORD, "Synthetic-2028");
  await expect(page.getByRole("alert")).toContainText("chưa giống nhau");
  await changePassword(page, "wrong-password", PASSWORD);
  await expect(page.getByRole("alert")).toContainText("Mật khẩu hiện tại không đúng");
  await changePassword(page, account.password, "only-letters-here");
  await expect(page.getByRole("alert")).toContainText("cả chữ và số");
  await page.reload();
  await expect(page).toHaveURL("/account");
  await open(browser, account.email, account.password);
});

test("locking signs the person out until the administrator unlocks", { tag: ["@UC-15", "@F-15.3", "@UC-01", "@F-01.2", "@real-api"] }, async ({ browser }) => {
  const admin = await openAdmin(browser);
  const account = await create(admin);
  const page = await open(browser, account.email, account.password);
  await admin.getByRole("button", { name: "Khóa tài khoản" }).click();
  await admin.getByRole("dialog").getByRole("button", { name: "Khóa", exact: true }).click();
  await expect(admin.getByRole("row", { name: new RegExp(account.name) })).toContainText("Đã khóa");
  await page.reload();
  await expect(page).toHaveURL("/login");
  const response = await page.request.post("/api/auth/login", { data: { email: account.email, password: account.password } });
  expect(response.status()).toBe(403);
  await admin.getByRole("button", { name: "Mở khóa" }).click();
  await expect(admin.getByRole("row", { name: new RegExp(account.name) })).toContainText("Đang hoạt động");
  await open(browser, account.email, account.password);
});

test("administrator resets a forgotten password", { tag: ["@UC-15", "@F-15.4", "@real-api"] }, async ({ browser }) => {
  const admin = await openAdmin(browser);
  const account = await create(admin, "Hỗ trợ kỹ thuật");
  await admin.getByRole("button", { name: "Cấp lại mật khẩu" }).click();
  await admin.getByRole("dialog").getByRole("button", { name: "Cấp lại" }).click();
  await expect(admin.getByRole("dialog")).toContainText("chỉ hiện một lần");
  const password = await admin.getByRole("dialog").locator("code").innerText();
  expect(password).not.toBe(account.password);
  expect((await admin.request.post("/api/auth/login", { data: { email: account.email, password: account.password } })).status()).toBe(401);
  const page = await open(browser, account.email, password);
  await page.getByRole("link", { name: "Nhân sự", exact: true }).click();
  await expect(page.getByRole("row", { name: new RegExp(account.name) })).toContainText("Hỗ trợ kỹ thuật");
  await expect(page.getByRole("table")).not.toContainText("mai.demo@example.com");
});

test("a duplicate email is refused and nobody locks their own account", { tag: ["@UC-15", "@F-15.5", "@real-api"] }, async ({ browser }) => {
  const admin = await openAdmin(browser);
  await admin.goto("/admin/accounts");
  await admin.getByRole("button", { name: "Tạo tài khoản" }).click();
  const dialog = admin.getByRole("dialog");
  await dialog.getByLabel("Họ và tên").fill("Synthetic");
  await dialog.getByLabel("Email").fill("MAI.demo@example.com");
  await dialog.getByRole("button", { name: "Tạo tài khoản" }).click();
  await expect(dialog.getByRole("alert")).toContainText("Email này đã có tài khoản");
  await dialog.getByRole("button", { name: "Hủy" }).click();
  await admin.getByRole("button", { name: "Nguyễn Thu Hà" }).click();
  await expect(admin.getByRole("heading", { name: "Nguyễn Thu Hà" })).toBeVisible();
  await expect(admin.getByRole("button", { name: "Khóa tài khoản" })).toHaveCount(0);
});

for (const width of [375, 1440])
  test(`account pages fit a ${width}px screen`, { tag: ["@UC-15", "@UC-20", "@real-api"] }, async ({ browser }) => {
    test.setTimeout(90_000);
    const check = async (page: Page, name: string) => {
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), name).toBe(true);
      if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/account-${name}-${width}.png`, fullPage: true });
    };
    const page = await open(browser, "mai.demo@example.com", "Mai-patient-2026", width);
    if (width < 640) {
      await page.getByRole("button", { name: "Mở menu" }).click();
      await page.getByRole("link", { name: "Tài khoản của tôi" }).click();
    } else await page.goto("/account");
    await expect(page.getByLabel("Họ và tên")).toBeVisible();
    await check(page, "own");
    const admin = await openAdmin(browser, width);
    await admin.goto("/admin/accounts");
    await admin.getByRole("button", { name: "Trần Thị Mai" }).click();
    await expect(admin.getByRole("button", { name: "Khóa tài khoản" })).toBeVisible();
    await check(admin, "admin");
    await admin.getByRole("button", { name: "Tạo tài khoản" }).click();
    await check(admin, "create");
    await admin.goto("/admin/staff");
    await expect(admin.getByRole("table")).toBeVisible();
    await check(admin, "staff");
  });
