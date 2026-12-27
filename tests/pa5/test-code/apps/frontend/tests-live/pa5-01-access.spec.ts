import { test, expect, tc, actual, shot, as, signIn, newPerson, createAccount, loginForm, ok, refused, reads, ACCOUNTS } from "./pa5.helpers";

// UC-01 Sign In, UC-15 Manage User Accounts and Roles, UC-20 Manage Personal Account
test.use({ viewport: { width: 1366, height: 900 } });
const [email, password] = ACCOUNTS.patient;

tc("TC01-01", async ({ page }) => {
  await page.goto("/login"); await shot(page, "login-form");
  expect(await loginForm(page, email, password)).toBe(200);
  await expect(page).toHaveURL(/\/dashboard/);
  await expect(page.getByRole("heading").first()).toBeVisible();
  const cookie = (await page.context().cookies()).find((c) => c.name === "msa_session");
  expect(cookie?.httpOnly).toBe(true);
  await page.waitForLoadState("networkidle"); await shot(page, "patient-dashboard");
  actual("Login returned 200, an HttpOnly session cookie was set and /dashboard opened.");
});
tc("TC01-02", async ({ page }) => {
  expect(await loginForm(page, email, "wrong-password")).toBe(401);
  const alert = page.getByRole("alert"); await expect(alert).toBeVisible();
  await expect(page).toHaveURL(/\/login/);
  expect((await page.context().cookies()).some((c) => c.name === "msa_session")).toBe(false);
  await shot(page, "rejected");
  actual(`Login returned 401; message "${reads(await alert.textContent())}"; no cookie; page stayed on /login.`);
});
tc("TC01-03", async ({ page }) => {
  const status = await loginForm(page, "locked.demo@example.com", "Locked-patient-2026");
  expect([401, 403]).toContain(status);
  const alert = page.getByRole("alert"); await expect(alert).toBeVisible();
  expect((await page.context().cookies()).some((c) => c.name === "msa_session")).toBe(false);
  await shot(page, "locked-account");
  actual(`Login returned ${status}; message "${reads(await alert.textContent())}"; no session.`);
});
tc("TC01-04", async ({ page }) => {
  let sent = 0; page.on("request", (r) => { if (r.url().endsWith("/api/auth/login")) sent += 1; });
  await page.goto("/login");
  await page.getByRole("button", { name: "Đăng nhập", exact: true }).click();
  await expect(page).toHaveURL(/\/login/);
  expect(await page.getByLabel("Email", { exact: true }).evaluate((e: HTMLInputElement) => e.validity.valid)).toBe(false);
  expect(sent).toBe(0); await shot(page, "blank-form");
  actual("The browser marked the e-mail field as required; no login request was sent.");
});
tc("TC01-06", async ({ page }) => {
  expect(await loginForm(page, "multi.demo@example.com", "Multi-role-2026")).toBe(200);
  await expect(page.getByRole("heading", { name: "Chọn không gian làm việc" })).toBeVisible();
  await shot(page, "choose-workspace");
  await ok(page.request.post("/api/auth/switch-context", { data: { context: "hcp" } }));
  const hcp = await ok(page.request.get("/api/auth/me"));
  expect(hcp.activeContext).toBe("hcp"); expect(hcp.contextPermissions).toContain("clinical.case_review");
  expect(hcp.contextPermissions).not.toContain("catalog.edit");
  await page.goto("/hcp"); await expect(page).toHaveURL(/\/hcp/); await expect(page.getByRole("heading").first()).toBeVisible();
  await shot(page, "hcp-workspace");
  await refused(page.request.get("/api/v1/reference-review/summary"), 403);
  const code = (await ok(page.request.get("/api/auth/contexts"))).contexts.map((c: { code: string }) => c.code).find((c: string) => c !== "hcp");
  await ok(page.request.post("/api/auth/switch-context", { data: { context: code } }));
  await ok(page.request.get("/api/v1/reference-review/summary"));
  await refused(page.request.get("/api/v1/hcp/cases"), 403);
  actual(`The workspace choice was shown. In the HCP context reviewer data returned 403; after switching to ${code} it returned 200 and HCP cases returned 403.`);
});
tc("TC01-07", async ({ browser }) => {
  const account = await createAccount(browser, "patient", "Nhân Viên Thử");
  const admin = await as(browser, "admin");
  await ok(admin.api.post("/api/admin/role-grants", { data: { userId: account.id, roleCode: "hcp", granted: true } }));
  const person = await signIn(browser, account.email, account.password);
  await ok(person.api.post("/api/auth/switch-context", { data: { context: "hcp" } }));
  await person.page.goto("/hcp/queue");
  await expect(person.page.getByRole("heading", { name: "Hàng đợi chuyên gia" })).toBeVisible();
  await ok(admin.api.post("/api/admin/role-grants", { data: { userId: person.id, roleCode: "hcp", granted: false } }));
  const answer = await refused(person.api.get("/api/v1/hcp/cases"), 401, 403);
  await person.page.reload();
  await expect(person.page.getByRole("heading", { name: "Hàng đợi chuyên gia" })).toHaveCount(0);
  await shot(person.page, "role-revoked");
  actual(`After the revocation the open session received ${answer.status()} for HCP cases and the page was no longer shown.`);
});
tc("TC01-08", async ({ page }) => {
  for (const path of ["/dashboard", "/hcp/queue", "/admin", "/reviewer", "/staff"]) {
    await page.goto(path); await expect(page).toHaveURL(/\/login/);
    await expect(page.getByLabel("Email", { exact: true })).toBeVisible();
  }
  await refused(page.request.get("/api/v1/history"), 401);
  await shot(page, "redirected-to-login");
  actual("All five addresses redirected to /login; the API returned 401 without a session.");
});

// ---------- UC-15 ----------
tc("TC15-01", async ({ browser }) => {
  const account = await createAccount(browser, "patient", "Phạm Thử Quyền");
  const { page, api, context } = await as(browser, "admin");
  await page.goto("/admin/accounts");
  const role = await pickAccount(page, account, /chuyên gia|bác sĩ|hcp/i);
  await role.click(); await expect(role).toBeChecked();
  await expect.poll(async () => (await find(api, account.id)).roles).toContain("hcp");
  await shot(page, "role-granted");
  await page.goto("/admin/audit"); await expect(page.getByRole("heading", { name: /Nhật ký bảo mật/ }).first()).toBeVisible();
  const events = (await ok(api.get("/api/admin/audit"))).events;
  const event = events.find((e: { targetId: string; actionCode: string }) => JSON.stringify(e).includes(account.id) && /role/i.test(e.actionCode));
  expect(event).toBeTruthy();
  await shot(page, "audit-log");
  actual(`The account now has the roles patient and hcp; the audit log holds the event ${event.actionCode}.`); await context.close();
});
tc("TC15-02", async ({ browser }) => {
  const account = await createAccount(browser, "patient", "Phạm Thu Hồi");
  const { page, api } = await as(browser, "admin");
  await ok(api.post("/api/admin/role-grants", { data: { userId: account.id, roleCode: "hcp", granted: true } }));
  const person = await signIn(browser, account.email, account.password);
  await ok(person.api.post("/api/auth/switch-context", { data: { context: "hcp" } }));
  await ok(person.api.get("/api/v1/hcp/cases"));
  await page.goto("/admin/accounts");
  const role = await pickAccount(page, person, /chuyên gia|bác sĩ|hcp/i);
  await expect(role).toBeChecked(); await role.click();
  await expect.poll(async () => (await find(api, person.id)).roles).toEqual(["patient"]);
  const answer = await refused(person.api.get("/api/v1/hcp/cases"), 401, 403);
  await shot(page, "role-removed");
  actual(`The HCP role was removed; the open session received ${answer.status()} for HCP cases.`);
});
tc("TC15-03", async ({ browser }) => {
  const { page, api, id, name, email } = await as(browser, "admin");
  await page.goto("/admin/accounts");
  const role = await pickAccount(page, { name, email }, /quản trị/i);
  await expect(role).toBeChecked(); await expect(role).toBeDisabled();
  const answer = await refused(api.post("/api/admin/role-grants", { data: { userId: id, roleCode: "administrator", granted: false } }), 400, 403, 409, 422);
  expect((await find(api, id)).roles.length).toBeGreaterThan(0);
  await shot(page, "last-administrator");
  actual(`The own administrator role is disabled on the page; the API answered ${answer.status()} and the role was kept.`);
});
tc("TC15-04", async ({ browser }) => {
  const seen: string[] = [];
  for (const role of ["patient", "hcp", "support", "reviewer"] as const) {
    const person = await as(browser, role);
    for (const path of ["accounts", "roles", "audit"]) await refused(person.api.get(`/api/admin/${path}`), 403);
    await refused(person.api.post("/api/admin/accounts", { data: { email: "x@example.com", fullName: "X Y", roleCode: "patient" } }), 403);
    if (role === "patient") {
      await person.page.goto("/admin/accounts"); await expect(person.page.getByRole("button", { name: "Tạo tài khoản" })).toHaveCount(0);
      await shot(person.page, "patient-denied");
    }
    seen.push(role); await person.context.close();
  }
  actual(`Account list, roles, audit log and account creation returned 403 for ${seen.join(", ")}.`);
});
tc("TC15-05", async ({ browser }) => {
  const { page, api } = await as(browser, "admin");
  const events = (await ok(api.get("/api/admin/audit"))).events; expect(events.length).toBeGreaterThan(0);
  expect(events[0]).toMatchObject({ occurredAt: expect.any(String), actionCode: expect.any(String), actorName: expect.any(String) });
  await page.goto("/admin/audit"); await expect(page.locator("main")).toContainText(/\d{1,2}:\d{2}/);
  await shot(page, "audit-history");
  actual(`${events.length} events were listed with time, actor and action.`);
});
tc("TC15-07", async ({ browser }) => {
  const { page } = await as(browser, "admin"); await page.goto("/admin/accounts");
  await page.getByRole("button", { name: "Tạo tài khoản", exact: true }).first().click();
  const dialog = page.getByRole("dialog"), address = `pa5.new.${Date.now()}@example.com`;
  await dialog.getByLabel("Họ và tên").fill("Nguyễn Tài Khoản Mới"); await dialog.getByLabel("Email").fill(address);
  await dialog.getByRole("button", { name: /Tạo tài khoản|Lưu/ }).click();
  const code = dialog.locator("code"); await expect(code.first()).toBeVisible();
  const temporary = reads(await code.last().textContent());
  await code.last().evaluate((e) => { e.dataset.value = e.textContent!; e.textContent = "••••••••"; });
  await shot(page, "temporary-password");
  await dialog.getByRole("button", { name: "Xong", exact: true }).click();
  await expect(page.locator("code", { hasText: temporary })).toHaveCount(0);
  const person = await signIn(browser, address, temporary);
  await person.page.goto("/dashboard"); await expect(person.page).toHaveURL(/\/dashboard/);
  actual("The account was created, the temporary password was shown once (masked in the evidence) and the new user signed in.");
});
tc("TC15-08", async ({ browser }) => {
  const person = await newPerson(browser, "patient", "Võ Khóa Thử");
  const { page } = await as(browser, "admin"); await page.goto("/admin/accounts");
  await selectAccount(page, person);
  await page.getByRole("button", { name: "Khóa tài khoản", exact: true }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Khóa", exact: true }).click();
  await expect(page.getByRole("button", { name: "Mở khóa", exact: true })).toBeVisible(); await shot(page, "locked");
  await refused(person.api.get("/api/auth/me"), 401);
  await refused(person.api.post("/api/auth/login", { data: { email: person.email, password: person.password } }), 401, 403);
  await page.getByRole("button", { name: "Mở khóa", exact: true }).click();
  const confirm = page.getByRole("dialog").getByRole("button", { name: "Mở khóa", exact: true });
  if (await confirm.isVisible().catch(() => false)) await confirm.click();
  await expect(page.getByRole("button", { name: "Khóa tài khoản", exact: true })).toBeVisible();
  await ok(person.api.post("/api/auth/login", { data: { email: person.email, password: person.password } }));
  actual("Locking ended the session (401) and refused a new sign-in; after unlocking the sign-in returned 200.");
});

// ---------- UC-20 ----------
tc("TC20-01", async ({ browser }) => {
  const { page, name, email: address } = await as(browser, "patient"); await page.goto("/account");
  await expect(page.getByLabel("Họ và tên")).toHaveValue(name); await expect(page.locator("main")).toContainText(address);
  await shot(page, "account");
  actual(`The page showed the name ${name}, the e-mail address and the role.`);
});
tc("TC20-02", async ({ browser }) => {
  const own = await as(browser, "patient"), other = await as(browser, "hcp");
  await ok(own.api.get(`/api/auth/accounts/${own.id}`));
  const answer = await refused(own.api.get(`/api/auth/accounts/${other.id}`), 403, 404);
  actual(`Own account: 200. Account of another user: ${answer.status()}.`);
});
tc("TC20-03", async ({ browser }) => {
  const { page, api } = await newPerson(browser, "patient", "Tên Ban Đầu"); await page.goto("/account");
  await page.getByLabel("Họ và tên").fill("Trần Thử Nghiệm"); await page.getByRole("button", { name: "Lưu", exact: true }).click();
  await expect.poll(async () => (await ok(api.get("/api/auth/me"))).account.fullName).toBe("Trần Thử Nghiệm");
  await page.reload(); await expect(page.getByLabel("Họ và tên")).toHaveValue("Trần Thử Nghiệm");
  await expect(page.getByRole("link", { name: /Tài khoản của Trần Thử Nghiệm/ })).toBeVisible(); await shot(page, "name-updated");
  actual("The new name was stored and shown on the page and in the header after a reload.");
});
tc("TC20-04", async ({ browser }) => {
  const person = await newPerson(browser); const { page } = person; await page.goto("/account");
  await page.getByLabel("Mật khẩu hiện tại").fill("Sai-mat-khau-1"); await page.getByLabel(/^Mật khẩu mới/).fill("Mat-khau-moi-2026");
  await page.getByLabel("Nhập lại mật khẩu mới").fill("Mat-khau-moi-2026"); await page.getByRole("button", { name: "Đổi mật khẩu", exact: true }).click();
  await expect(page.getByText("Mật khẩu hiện tại không đúng")).toBeVisible(); await shot(page, "wrong-current-password");
  await signIn(browser, person.email, person.password);
  actual("The page showed \"Mật khẩu hiện tại không đúng\"; the old password still worked.");
});
tc("TC20-05", async ({ browser }) => {
  const { page, api } = await newPerson(browser); await page.goto("/dashboard"); await page.goto("/account");
  await page.getByRole("button", { name: "Đăng xuất", exact: true }).click(); await shot(page, "logout-dialog");
  await page.getByRole("dialog").getByRole("button", { name: "Đăng xuất", exact: true }).click();
  await expect(page.getByLabel("Email", { exact: true }).or(page.getByRole("link", { name: "Đăng nhập" }).first()).first()).toBeVisible();
  await refused(api.get("/api/auth/me"), 401);
  await page.goBack(); await expect(page.getByLabel("Họ và tên")).toHaveCount(0);
  await page.goto("/dashboard"); await expect(page).toHaveURL(/\/login/);
  actual("The session returned 401 after logout; Back and /dashboard did not show protected data.");
});
tc("TC20-06", async ({ browser }) => {
  const person = await newPerson(browser); const data = (n: string) => ({ data: { currentPassword: person.password, newPassword: n } });
  const short = await refused(person.api.post("/api/auth/password", data("Abcdefg12")), 400, 422);
  await ok(person.api.post("/api/auth/password", data("Abcdefgh12")));
  await refused(person.api.post("/api/auth/login", { data: { email: person.email, password: person.password } }), 401);
  await signIn(browser, person.email, "Abcdefgh12");
  actual(`9 characters: ${short.status()}. 10 characters: 200, and only the new password works.`);
});

/* eslint-disable @typescript-eslint/no-explicit-any */
async function find(api: any, id: string) { return (await ok(api.get("/api/admin/accounts"))).accounts.find((a: any) => a.id === id); }
async function selectAccount(page: any, who: { name: string; email: string }) {
  await page.getByRole("row").filter({ hasText: who.email }).getByRole("button").click();
  await expect(page.locator(".card").filter({ hasText: who.email }).last()).toBeVisible();
}
async function pickAccount(page: any, who: { name: string; email: string }, role: RegExp) {
  await expect(page.getByRole("button", { name: "Tạo tài khoản" }).first()).toBeVisible();
  await selectAccount(page, who);
  return page.getByRole("checkbox", { name: new RegExp(`(${role.source}).* cho ${who.name}`, "i") }).first();
}
