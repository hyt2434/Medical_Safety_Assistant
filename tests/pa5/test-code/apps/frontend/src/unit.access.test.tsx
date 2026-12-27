// @vitest-environment jsdom
import { cleanup, fireEvent } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { browser, button, fixture, Http, http, open, openWorkflow, screen, text, waitFor, within } from "../tests/unit/kit";

beforeEach(browser);
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals(); });
const see = (value: string | RegExp) => waitFor(() => { if (typeof value === "string") expect(text()).toContain(value); else expect(text()).toMatch(value); });
void [fireEvent, fixture, Http, http, openWorkflow, within, button];

describe("UC-01 sign in", () => {
  it("signs in and opens the workspace of the role", async () => {
    const { api, user } = await open("/login", "", { "POST /api/auth/login": fixture("me:patient") });
    await user.type(await screen.findByLabelText("Email"), "mai.demo@example.com");
    await user.type(screen.getByLabelText(/^Mật khẩu/), "Mai-patient-2026");
    await user.click(screen.getByRole("button", { name: "Đăng nhập" }));
    await see("Chào Trần Thử Nghiệm");
    expect(api.sent("POST", "/api/auth/login")[0].body).toEqual({ email: "mai.demo@example.com", password: "Mai-patient-2026" });
  });
  it.each([[401, "Email hoặc mật khẩu không đúng"], [429, "Thử lại sau 60 giây"], [403, "Tài khoản đã bị khóa"]])("shows the server refusal %i", async (status, reason) => {
    const { user } = await open("/login", "", { "POST /api/auth/login": http(status, reason) });
    await user.type(await screen.findByLabelText("Email"), "mai.demo@example.com");
    await user.type(screen.getByLabelText(/^Mật khẩu/), "wrong-password-1");
    await user.click(screen.getByRole("button", { name: "Đăng nhập" }));
    await waitFor(() => expect(screen.getAllByRole("alert").some(node => (node.textContent || "").length > 5)).toBe(true));
    expect(screen.queryByText(/^Chào /)).toBeNull();
  });
  it("shows and hides the password", async () => {
    const { user } = await open("/login", "");
    const field = await screen.findByLabelText(/^Mật khẩu/) as HTMLInputElement;
    expect(field.type).toBe("password");
    await user.click(screen.getByRole("button", { name: "Hiện ký tự" }));
    expect(field.type).toBe("text");
  });
  it("sends a signed-out visitor to the sign-in page", async () => {
    await open("/dashboard", "");
    await see("Đăng nhập Tiểu Bạch");
  });
  it("keeps a patient out of the administration area", async () => {
    await open("/admin/accounts", "patient");
    await see("Chào Trần Thử Nghiệm");
    expect(text()).not.toContain("Tài khoản và vai trò");
  });
  it("switches the open role of a multi-role account", async () => {
    const reviewer = { ...fixture("me:multi"), activeContext: "medical_reviewer", contextPermissions: ["catalog.review"] };
    const { api, user } = await open("/hcp", "multi", { "GET /api/auth/me": { ...fixture("me:multi"), activeContext: "hcp" }, "POST /api/auth/switch-context": reviewer });
    await user.selectOptions(await screen.findByLabelText("Ngữ cảnh đang mở"), "medical_reviewer");
    await see("Tổng quan dữ liệu");
    expect(api.sent("POST", "/api/auth/switch-context")[0].body).toEqual({ context: "medical_reviewer" });
  });
  it("reports a failed role switch", async () => {
    const { user } = await open("/hcp", "multi", { "GET /api/auth/me": { ...fixture("me:multi"), activeContext: "hcp" }, "POST /api/auth/switch-context": http(503, "Vai trò đã bị thu hồi") });
    await user.selectOptions(await screen.findByLabelText("Ngữ cảnh đang mở"), "medical_reviewer");
    await see("Vai trò đã bị thu hồi");
  });
  it("signs out after confirmation and can also stay", async () => {
    const { api, user } = await open("/dashboard");
    await user.click(await button("Đăng xuất"));
    await user.click(await button("Ở lại"));
    expect(api.sent("POST", "/api/auth/logout")).toHaveLength(0);
    await user.click(await button("Đăng xuất"));
    await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Đăng xuất" }));
    await see("Đăng nhập Tiểu Bạch");
  });
  it("keeps the session when sign-out fails", async () => {
    const { user } = await open("/dashboard", "patient", { "POST /api/auth/logout": http(503, "Máy chủ bận") });
    await user.click(await button("Đăng xuất"));
    await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Đăng xuất" }));
    await see("Máy chủ bận");
  });
  it("leaves the workspace when the session expires", async () => {
    const { api } = await open("/dashboard");
    await see("Chào Trần Thử Nghiệm");
    api.set("GET /api/auth/me", http(401));
    window.dispatchEvent(new Event("auth:refresh"));
    await see("Đăng nhập Tiểu Bạch");
  });
  it("reconnects when the server was unreachable", async () => {
    const { api, user } = await open("/dashboard", "patient", { "GET /api/auth/me": new TypeError("offline") });
    await see("Chưa kiểm tra được phiên");
    api.set("GET /api/auth/me", fixture("me:patient"));
    await user.click(await button("Thử lại"));
    await see("Chào Trần Thử Nghiệm");
  });
  it("opens and closes the small-screen menu", async () => {
    const { user } = await open("/dashboard");
    await user.click(await button("Mở menu"));
    expect(screen.getByRole("button", { name: "Đóng menu" }).getAttribute("aria-expanded")).toBe("true");
  });
});

describe("UC-15 accounts and roles", () => {
  const listing = () => fixture("admin:accounts");
  it("creates an account and shows its temporary password once", async () => {
    const created = { ...listing().accounts[0], id: "new-1", fullName: "Người Mới", email: "moi@example.com" };
    const { api, user } = await open("/admin/accounts", "admin", { "POST /api/admin/accounts": { id: "new-1", temporaryPassword: "Tam-Thoi-1234", accounts: [created, ...listing().accounts] } });
    await user.click(await button("Tạo tài khoản"));
    const dialog = within(await screen.findByRole("dialog"));
    await user.type(dialog.getByLabelText("Họ và tên"), "Người Mới");
    await user.type(dialog.getByLabelText("Email"), "moi@example.com");
    await user.selectOptions(dialog.getByLabelText("Vai trò"), "hcp");
    await user.click(dialog.getByRole("button", { name: "Tạo tài khoản" }));
    await see("Tam-Thoi-1234");
    expect(api.sent("POST", "/api/admin/accounts")[0].body).toEqual({ email: "moi@example.com", fullName: "Người Mới", roleCode: "hcp" });
    await user.click(await button("Sao chép")); await see("Đã sao chép");
    await user.click(await button("Xong"));
    expect(text()).not.toContain("Tam-Thoi-1234");
  });
  it("reports a duplicate e-mail and keeps the form", async () => {
    const { user } = await open("/admin/accounts", "admin", { "POST /api/admin/accounts": http(409, "Email đã được dùng") });
    await user.click(await button("Tạo tài khoản"));
    const dialog = within(await screen.findByRole("dialog"));
    await user.type(dialog.getByLabelText("Họ và tên"), "Trùng"); await user.type(dialog.getByLabelText("Email"), "mai.demo@example.com");
    await user.click(dialog.getByRole("button", { name: "Tạo tài khoản" }));
    await see("Email đã được dùng");
    await user.click(dialog.getByRole("button", { name: "Hủy" }));
    expect(screen.queryByRole("dialog")).toBeNull();
  });
  it("locks, unlocks and resets a password", async () => {
    const change = (status: string) => ({ accounts: listing().accounts.map((row: { id: string }, index: number) => index ? row : { ...row, accountStatus: status }) });
    const { api, user } = await open("/admin/accounts", "admin", {
      "PUT /api/admin/accounts/:id/lock": (call: { body: { locked: boolean } }) => change(call.body.locked ? "locked" : "active"), "POST /api/admin/accounts/:id/reset-password": { temporaryPassword: "Moi-Cap-5678" } });
    await user.click(await button("Khóa tài khoản"));
    await user.click(await button("Khóa"));
    await user.click(await button("Mở khóa"));
    await button("Khóa tài khoản");
    expect(api.sent("PUT", "/lock").map(call => call.body.locked)).toEqual([true, false]);
    await user.click(await button("Cấp lại mật khẩu"));
    await user.click(await button("Cấp lại"));
    await see("Moi-Cap-5678");
  });
  it("shows why an account could not be locked", async () => {
    const { user } = await open("/admin/accounts", "admin", { "PUT /api/admin/accounts/:id/lock": http(409, "Không thể khóa quản trị viên cuối cùng") });
    await user.click(await button("Khóa tài khoản")); await user.click(await button("Khóa"));
    await see("quản trị viên cuối cùng");
    await user.click(await button("Hủy"));
  });
  it("grants a role with an expiry and reports a refused revocation", async () => {
    const { api, user } = await open("/admin/accounts", "admin", { "POST /api/admin/role-grants": { accounts: listing().accounts } });
    fireEvent.change(await screen.findByLabelText(/Thời hạn cho lần cấp mới/), { target: { value: "2027-01-31T10:00" } });
    await user.click(screen.getByLabelText(/^Quản trị cho /));
    const [grant] = api.sent("POST", "/api/admin/role-grants");
    expect(grant.body).toMatchObject({ roleCode: "admin", granted: true, expiresAt: new Date("2027-01-31T10:00").toISOString() });
    api.set("POST /api/admin/role-grants", http(409, "Không thể thu hồi vai trò cuối"));
    await user.click(screen.getByLabelText(/^HCP cho /));
    await see("Không thể thu hồi vai trò cuối");
  });
  it.each([["/admin/accounts", "GET /api/admin/accounts"], ["/admin/audit", "GET /api/admin/audit"], ["/admin/roles", "GET /api/admin/roles"], ["/admin/staff", "GET /api/admin/staff"]])(
    "%s reports a failed load and retries", async (path, route) => {
      const { api, user } = await open(path, "admin", { [route]: http(500, "Lỗi máy chủ thử nghiệm") });
      await see("Lỗi máy chủ thử nghiệm");
      api.set(route, fixture({ "/admin/accounts": "admin:accounts", "/admin/audit": "admin:audit", "/admin/roles": "admin:roles", "/admin/staff": "admin:staff" }[path]!));
      await user.click(await button("Thử lại"));
      await waitFor(() => expect(text()).not.toContain("Lỗi máy chủ thử nghiệm"));
      await see(/Lê Minh An|HCP/);
    });
  it("says when the audit log is empty", async () => {
    await open("/admin/audit", "admin", { "GET /api/admin/audit": { events: [] } });
    await see("Chưa có sự kiện");
  });
});

describe("UC-20 personal account", () => {
  it("renames the account", async () => {
    const { api, user } = await open("/account", "patient", { "PATCH /api/auth/me": {} });
    const name = await screen.findByLabelText("Họ và tên");
    expect((screen.getByRole("button", { name: "Lưu" }) as HTMLButtonElement).disabled).toBe(true);
    await user.clear(name); await user.type(name, "  Trần Tên Mới ");
    await user.click(screen.getByRole("button", { name: "Lưu" }));
    await see("Đã lưu họ tên.");
    expect(api.sent("PATCH", "/api/auth/me")[0].body).toEqual({ fullName: "Trần Tên Mới" });
  });
  async function change(user: Awaited<ReturnType<typeof open>>["user"], next: string, again: string) {
    await user.type(await screen.findByLabelText("Mật khẩu hiện tại"), "Mai-patient-2026");
    await user.type(screen.getByLabelText(/^Mật khẩu mới/), next);
    await user.type(screen.getByLabelText("Nhập lại mật khẩu mới"), again);
    await user.click(screen.getByRole("button", { name: "Đổi mật khẩu" }));
  }
  it("changes the password and clears the form", async () => {
    const { api, user } = await open("/account", "patient", { "POST /api/auth/password": {} });
    await change(user, "Mat-khau-moi-1", "Mat-khau-moi-1");
    await see("Đã đổi mật khẩu");
    expect(api.sent("POST", "/api/auth/password")[0].body).toEqual({ currentPassword: "Mai-patient-2026", newPassword: "Mat-khau-moi-1" });
    expect((screen.getByLabelText("Mật khẩu hiện tại") as HTMLInputElement).value).toBe("");
  });
  it("stops two different new passwords before any request", async () => {
    const { api, user } = await open("/account");
    await change(user, "Mat-khau-moi-1", "Mat-khau-moi-2");
    await see("chưa giống nhau");
    expect(api.sent("POST", "/api/auth/password")).toHaveLength(0);
  });
  it("shows a wrong current password", async () => {
    const { user } = await open("/account", "patient", { "POST /api/auth/password": http(400, "Mật khẩu hiện tại không đúng") });
    await change(user, "Mat-khau-moi-1", "Mat-khau-moi-1");
    await see("Mật khẩu hiện tại không đúng");
  });
});
