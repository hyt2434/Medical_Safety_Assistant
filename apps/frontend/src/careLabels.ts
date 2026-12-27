/** Vietnamese names of the codes that the API returns for checks, reviews, schedules and doses. */
export type Tone = "neutral" | "success" | "warning" | "danger" | "info";
export type Label = { label: string; tone: Tone };
export const severities: Record<string, Label> = {
  CONTRAINDICATED: { label: "Chống chỉ định", tone: "danger" }, MAJOR: { label: "Nghiêm trọng", tone: "danger" },
  MODERATE: { label: "Trung bình", tone: "warning" }, MINOR: { label: "Nhẹ", tone: "info" },
  UNKNOWN: { label: "Chưa rõ mức độ", tone: "warning" },
};
export const decisions: Record<string, Label> = {
  APPROVED: { label: "Đồng ý", tone: "success" }, CHANGES_REQUESTED: { label: "Cần chỉnh sửa", tone: "warning" },
  REJECTED: { label: "Không đồng ý", tone: "danger" }, UNASSESSED: { label: "Chưa đánh giá được", tone: "neutral" },
};
export const findingTypes: Record<string, string> = {
  DDI: "Tương tác thuốc", DUPLICATE_INGREDIENT: "Trùng hoạt chất", UNRESOLVED: "Chưa nhận diện được thuốc",
  SOURCE_CONFLICT: "Các nguồn dữ liệu không thống nhất", COVERAGE_LIMITATION: "Chưa đủ dữ liệu để kiểm tra", SYSTEM_ISSUE: "Lỗi khi kiểm tra",
};
export const checkNames: Record<string, string> = { ddi: "Tương tác thuốc", duplicate_ingredient: "Trùng hoạt chất" };
export const coverage: Record<string, string> = {
  ASSESSED: "Đã kiểm tra", PARTIAL: "Mới kiểm tra được một phần", NOT_APPLICABLE: "Không áp dụng", PENDING: "Chưa kiểm tra",
};
export const caseTypes: Record<string, string> = { SCHEDULE: "Rà soát lịch dùng thuốc", SAFETY: "Đánh giá an toàn" };
export const caseStatuses: Record<string, Label> = {
  PENDING_CONSENT: { label: "Chờ đồng ý chia sẻ", tone: "neutral" }, OPEN: { label: "Chờ chuyên gia", tone: "warning" },
  IN_REVIEW: { label: "Đang rà soát", tone: "info" }, CLOSED: { label: "Đã xong", tone: "success" }, CANCELLED: { label: "Đã rút", tone: "neutral" },
};
export const verifications: Record<string, Label> = {
  UNVERIFIED: { label: "Chưa xác nhận", tone: "warning" }, PATIENT_CONFIRMED: { label: "Bạn đã xác nhận", tone: "info" },
  HCP_VERIFIED: { label: "Chuyên gia đã duyệt", tone: "success" },
};
export const doseStatuses: Record<string, Label> = {
  PENDING: { label: "Chưa ghi nhận", tone: "neutral" }, TAKEN: { label: "Đã uống", tone: "success" },
  SKIPPED: { label: "Bỏ qua", tone: "warning" }, MISSED: { label: "Đã quên", tone: "danger" },
};
