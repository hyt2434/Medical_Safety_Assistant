// @vitest-environment jsdom
import { cleanup } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { browser, open, screen, waitFor } from "../tests/unit/kit";

beforeEach(browser);
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

// Every route opens for the role that owns it, with its own heading and without an error message.
const pages: [string, string, string][] = [
  ["patient", "/dashboard", "Chào Trần Thử Nghiệm"], ["patient", "/intake", "Nhập toa thuốc"], ["patient", "/verify", "Xác nhận thông tin thuốc"], ["patient", "/results", "Kết quả kiểm tra"],
  ["patient", "/medications", "Thuốc của tôi"], ["patient", "/reminders", "Nhắc dùng thuốc"], ["patient", "/reminders/new", "Tạo lịch dùng thuốc"], ["patient", "/dose-history", "Lịch sử dùng thuốc"],
  ["patient", "/profile", "Hồ sơ cá nhân"], ["patient", "/caregivers", "Hồ sơ cá nhân"], ["patient", "/cabinet", "Tủ thuốc"], ["patient", "/medication-history", "Lịch sử thuốc và kết quả"], ["patient", "/health-summary", "Tóm tắt sức khỏe"],
  ["patient", "/share-summary", "Chia sẻ tóm tắt"], ["patient", "/review-tracking", "Theo dõi yêu cầu chuyên gia"], ["patient", "/chat", "Trò chuyện cùng Tiểu Bạch"],
  ["patient", "/account", "Tài khoản"], ["patient", "/support", "Hỗ trợ kỹ thuật"], ["patient", "/support/new", "Báo sự cố"], ["patient", "/support/x1", "Không mở được lịch"],
  ["hcp", "/hcp", "Tổng quan chuyên môn"], ["hcp", "/hcp/queue", "Hàng đợi chuyên gia"], ["hcp", "/hcp/patients", "Hồ sơ bệnh nhân"], ["hcp", "/hcp/case/c1", "Chi tiết ca chuyên gia"], ["hcp", "/hcp/database", "Cơ sở dữ liệu dược"],
  ["admin", "/admin", "Tổng quan quản trị"], ["admin", "/admin/staff", "Nhân sự"], ["admin", "/admin/accounts", "Tài khoản và vai trò"], ["admin", "/admin/audit", "Nhật ký bảo mật"], ["admin", "/admin/roles", "Vai trò & phạm vi truy cập"],
  ["admin", "/admin/tickets", "Phân công hỗ trợ"], ["admin", "/admin/operations", "Trung tâm vận hành"],
  ["support", "/staff", "Tổng quan hỗ trợ"], ["support", "/staff/tickets", "Yêu cầu được giao"], ["support", "/staff/tickets/t1", "Không mở được lịch"], ["support", "/staff/directory", "Nhân sự"],
  ["reviewer", "/reviewer", "Tổng quan dữ liệu"], ["reviewer", "/reviewer/queue", "Rà soát dữ liệu thuốc"], ["reviewer", "/reviewer/records/r1", "Panadol Extra"], ["reviewer", "/reviewer/history", "Lịch sử rà soát"],
  ["", "/login", "Đăng nhập Tiểu Bạch"], ["", "/hcp/login", "Đăng nhập Tiểu Bạch"], ["", "/policy", "Dữ liệu và quyền riêng tư"], ["", "/khong-co", "Có vẻ bạn đã rẽ nhầm đường."],
];
describe("every page opens for its role", () => {
  it.each(pages)("%s %s", async (role, path, heading) => {
    await open(path, role);
    await waitFor(() => expect(document.querySelector("h1")?.textContent).toBe(heading));
    expect(screen.queryAllByRole("alert").map(node => node.textContent)).toEqual([]);
  });
});
