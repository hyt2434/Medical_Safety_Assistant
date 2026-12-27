import type { Browser, Page } from "@playwright/test";
import { test, expect, call, newAccount, signIn, staff, unique } from "./helpers";

// UC-01 Sign In
async function submitLogin(page: Page, email: string, password: string) {
  await page.goto("/login");
  await page.getByLabel("Email", { exact: true }).fill(email);
  await page.getByLabel("Mật khẩu", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Đăng nhập", exact: true }).click();
}
for (const [role, email, password, home] of [
  ["patient", "mai.demo@example.com", "Mai-patient-2026", "/dashboard"], ["clinician", "an.demo@example.com", "An-hcp-2026", "/hcp"],
  ["data reviewer", "huy.demo@example.com", "Huy-review-2026", "/reviewer"], ["support", "khoa.demo@example.com", "Khoa-support-2026", "/staff"],
  ["administrator", "ha.demo@example.com", "Ha-admin-2026", "/admin"]])
  test(`${role} signs in and lands in the workspace of the role`, { tag: ["@UC-01", "@F-01.0", "@real-api"] }, async ({ page }) => {
    await submitLogin(page, email, password);
    await expect(page).toHaveURL(home);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  });

test("a wrong password is refused without a session", { tag: ["@UC-01", "@F-01.1", "@real-api"] }, async ({ page }) => {
  await submitLogin(page, "mai.demo@example.com", "wrong-password");
  await expect(page.getByRole("alert")).toContainText("không đúng");
  await call(page, "GET", "/api/auth/me", undefined, 401);
});

test("a locked account is refused with its reason", { tag: ["@UC-01", "@F-01.2", "@real-api"] }, async ({ page }) => {
  await submitLogin(page, "locked.demo@example.com", "Locked-patient-2026");
  await expect(page.getByRole("alert")).toContainText("khóa");
  await call(page, "GET", "/api/auth/me", undefined, 401);
});

test("a page of another role is closed in the browser and in the API", { tag: ["@UC-01", "@F-01.3", "@real-api"] }, async ({ browser }) => {
  const page = await signIn(browser, await newAccount(browser));
  await page.goto("/admin/accounts");
  await expect(page).toHaveURL("/dashboard");
  await call(page, "GET", "/api/admin/accounts", undefined, 403);
  await call(page, "GET", "/api/v1/hcp/cases", undefined, 403);
});

// UC-15 Manage User Accounts and Roles
async function openAccounts(browser: Browser) {
  const admin = await staff(browser, "admin");
  await admin.goto("/admin/accounts");
  return admin;
}
const accountRow = (page: Page, name: string) => page.getByRole("row", { name: new RegExp(name) });

test("administrator creates an account that can sign in", { tag: ["@UC-15", "@F-15.0", "@F-15.1", "@real-api"] }, async ({ browser, page }) => {
  const admin = await openAccounts(browser), name = unique("Synthetic"), email = `${name.replace(" ", ".")}@example.com`;
  await admin.getByRole("button", { name: "Tạo tài khoản" }).click();
  const dialog = admin.getByRole("dialog");
  await dialog.getByLabel("Họ và tên").fill(name);
  await dialog.getByLabel("Email").fill(email);
  await dialog.getByLabel("Vai trò").selectOption({ label: "Hỗ trợ kỹ thuật" });
  await dialog.getByRole("button", { name: "Tạo tài khoản" }).click();
  const password = await dialog.locator("code").innerText();
  await dialog.getByRole("button", { name: "Xong" }).click();
  await submitLogin(page, email, password);
  await expect(page).toHaveURL("/staff");
});

test("closing the form creates no account", { tag: ["@UC-15", "@F-15.6", "@real-api"] }, async ({ browser }) => {
  const admin = await openAccounts(browser), name = unique("Synthetic");
  await admin.getByRole("button", { name: "Tạo tài khoản" }).click();
  await admin.getByRole("dialog").getByLabel("Họ và tên").fill(name);
  await admin.getByRole("dialog").getByLabel("Email").fill("cancelled@example.com");
  await admin.getByRole("dialog").getByRole("button", { name: "Hủy", exact: true }).click();
  await expect(admin.getByRole("dialog")).toHaveCount(0);
  const accounts = await call(admin, "GET", "/api/admin/accounts");
  expect(JSON.stringify(accounts)).not.toContain("cancelled@example.com");
});

test("a role is granted and revoked", { tag: ["@UC-15", "@F-15.2", "@real-api"] }, async ({ browser }) => {
  const account = await newAccount(browser, "technical_support"), admin = await openAccounts(browser);
  await admin.getByRole("button", { name: account.name }).click();
  await admin.getByLabel(`HCP cho ${account.name}`).click();
  await expect(admin.getByLabel(`HCP cho ${account.name}`)).toBeChecked();
  const page = await signIn(browser, account);
  expect((await call(page, "GET", "/api/auth/me")).roles).toEqual(expect.arrayContaining(["hcp", "technical_support"]));
  await admin.getByLabel(`HCP cho ${account.name}`).click();
  await expect(admin.getByLabel(`HCP cho ${account.name}`)).not.toBeChecked();
  await call(page, "POST", "/api/auth/switch-context", { context: "hcp" }, 403);
});

test("locking ends the session until the account is unlocked", { tag: ["@UC-15", "@F-15.3", "@UC-01", "@F-01.2", "@real-api"] }, async ({ browser }) => {
  const account = await newAccount(browser), page = await signIn(browser, account), admin = await openAccounts(browser);
  await accountRow(admin, account.name).getByRole("button").first().click();
  await admin.getByRole("button", { name: "Khóa tài khoản" }).click();
  await admin.getByRole("dialog").getByRole("button", { name: "Khóa", exact: true }).click();
  await expect(accountRow(admin, account.name)).toContainText("Đã khóa");
  await page.goto("/dashboard");
  await expect(page).toHaveURL("/login");
  await admin.getByRole("button", { name: "Mở khóa" }).click();
  await expect(accountRow(admin, account.name)).toContainText("Đang hoạt động");
  await signIn(browser, account);
});

test("a duplicate email and the administrator's own lock are refused", { tag: ["@UC-15", "@F-15.5", "@real-api"] }, async ({ browser }) => {
  const account = await newAccount(browser), admin = await openAccounts(browser);
  await admin.getByRole("button", { name: "Tạo tài khoản" }).click();
  const dialog = admin.getByRole("dialog");
  await dialog.getByLabel("Họ và tên").fill("Synthetic copy");
  await dialog.getByLabel("Email").fill(account.email);
  await dialog.getByRole("button", { name: "Tạo tài khoản" }).click();
  await expect(dialog.getByRole("alert")).toBeVisible();
  const me = await call(admin, "GET", "/api/auth/me");
  expect((await admin.request.put(`/api/admin/accounts/${me.account.id}/lock`, { data: { locked: true } })).ok()).toBe(false);
  await call(admin, "GET", "/api/auth/me");
});

test("a forgotten password is replaced", { tag: ["@UC-15", "@F-15.4", "@real-api"] }, async ({ browser, page }) => {
  const account = await newAccount(browser), admin = await openAccounts(browser);
  await accountRow(admin, account.name).getByRole("button").first().click();
  await admin.getByRole("button", { name: "Cấp lại mật khẩu" }).click();
  await admin.getByRole("dialog").getByRole("button", { name: "Cấp lại" }).click();
  const password = await admin.getByRole("dialog").locator("code").innerText();
  await submitLogin(page, account.email, account.password);
  await expect(page.getByRole("alert")).toContainText("không đúng");
  await submitLogin(page, account.email, password);
  await expect(page).toHaveURL("/dashboard");
});

// UC-20 Manage Personal Account
async function changePassword(page: Page, current: string, next: string, again = next) {
  await page.getByLabel("Mật khẩu hiện tại").fill(current);
  await page.getByLabel(/^Mật khẩu mới/).fill(next);
  await page.getByLabel("Nhập lại mật khẩu mới").fill(again);
  await page.getByRole("button", { name: "Đổi mật khẩu" }).click();
}
async function openAccount(browser: Browser) {
  const account = await newAccount(browser), page = await signIn(browser, account);
  await page.goto("/account");
  await expect(page.getByLabel("Họ và tên")).toHaveValue(account.name);
  return { account, page };
}

test("the personal account shows the signed-in person", { tag: ["@UC-20", "@F-20.0", "@F-20.1", "@real-api"] }, async ({ browser }) => {
  const { account, page } = await openAccount(browser);
  await expect(page.getByRole("main")).toContainText(account.email);
  await expect(page.getByRole("button", { name: "Lưu", exact: true })).toBeDisabled();
});

test("a new name is kept after reloading", { tag: ["@UC-20", "@F-20.2", "@real-api"] }, async ({ browser }) => {
  const { page } = await openAccount(browser);
  await page.getByLabel("Họ và tên").fill("Trần Thử Nghiệm");
  await page.getByRole("button", { name: "Lưu", exact: true }).click();
  await expect(page.getByRole("banner")).toContainText("Trần Thử Nghiệm");
  await page.reload();
  await expect(page.getByLabel("Họ và tên")).toHaveValue("Trần Thử Nghiệm");
});

test("a changed password replaces the old one", { tag: ["@UC-20", "@F-20.3", "@real-api"] }, async ({ browser, page: other }) => {
  const { account, page } = await openAccount(browser);
  await changePassword(page, account.password, "Synthetic-2027");
  await expect(page.getByRole("status")).toContainText("Đã đổi mật khẩu");
  await submitLogin(other, account.email, account.password);
  await expect(other.getByRole("alert")).toContainText("không đúng");
  await signIn(browser, { ...account, password: "Synthetic-2027" });
});

test("invalid passwords are explained and change nothing", { tag: ["@UC-20", "@F-20.4", "@real-api"] }, async ({ browser }) => {
  const { account, page } = await openAccount(browser);
  for (const [current, next, again, reason] of [[account.password, "Synthetic-2027", "Synthetic-2028", "chưa giống nhau"],
    ["wrong-password", "Synthetic-2027", "Synthetic-2027", "Mật khẩu hiện tại không đúng"], [account.password, "only-letters-here", "only-letters-here", "cả chữ và số"]]) {
    await changePassword(page, current, next, again);
    await expect(page.getByRole("alert")).toContainText(reason);
  }
  await signIn(browser, account);
});

test("leaving the page without saving keeps the old name", { tag: ["@UC-20", "@F-20.5", "@real-api"] }, async ({ browser }) => {
  const { account, page } = await openAccount(browser);
  await page.getByLabel("Họ và tên").fill("Tên chưa lưu");
  await page.getByRole("navigation", { name: "Điều hướng chính" }).getByRole("link", { name: "Tổng quan" }).click();
  await expect(page).toHaveURL("/dashboard");
  await page.goto("/account");
  await expect(page.getByLabel("Họ và tên")).toHaveValue(account.name);
});
