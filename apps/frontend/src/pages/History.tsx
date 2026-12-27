import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { useSearchParams } from "react-router-dom";
import { Badge, Card, EmptyState, Field, Modal, Notice, PageHeading, TextLink } from "../components";
import { historyApi } from "../api";
import type { AssessmentHistory, HistoryItem, HistoryPage, MedicationVersions } from "../api";
import { formatDate } from "../state";

type Tone = "neutral" | "success" | "warning" | "danger" | "info";
const kinds = [["", "Tất cả"], ["MEDICATION", "Thuốc"], ["ASSESSMENT", "Kết quả kiểm tra"], ["REVIEW", "Phản hồi của bác sĩ"]];
const kindLabels = { MEDICATION: "Xác nhận thuốc", ASSESSMENT: "Kiểm tra an toàn", REVIEW: "Phản hồi của bác sĩ" };
const severities: Record<string, { label: string; tone: Tone }> = {
  CONTRAINDICATED: { label: "Chống chỉ định", tone: "danger" }, MAJOR: { label: "Nghiêm trọng", tone: "danger" },
  MODERATE: { label: "Trung bình", tone: "warning" }, MINOR: { label: "Nhẹ", tone: "info" },
  UNKNOWN: { label: "Chưa rõ mức độ", tone: "warning" },
};
const decisions: Record<string, { label: string; tone: Tone }> = {
  APPROVED: { label: "Đồng ý", tone: "success" }, CHANGES_REQUESTED: { label: "Cần chỉnh sửa", tone: "warning" },
  REJECTED: { label: "Không đồng ý", tone: "danger" }, UNASSESSED: { label: "Chưa đánh giá được", tone: "neutral" },
};
const findingTypes: Record<string, string> = {
  DDI: "Tương tác thuốc", DUPLICATE_INGREDIENT: "Trùng hoạt chất", UNRESOLVED: "Chưa nhận diện được thuốc",
  SOURCE_CONFLICT: "Các nguồn dữ liệu không thống nhất", COVERAGE_LIMITATION: "Chưa đủ dữ liệu để kiểm tra", SYSTEM_ISSUE: "Lỗi khi kiểm tra",
};
const checkNames: Record<string, string> = { ddi: "Tương tác thuốc", duplicate_ingredient: "Trùng hoạt chất" };
const coverage: Record<string, string> = {
  ASSESSED: "Đã kiểm tra", PARTIAL: "Mới kiểm tra được một phần", NOT_APPLICABLE: "Không áp dụng", PENDING: "Chưa kiểm tra",
};
const message = (error: unknown) => (error instanceof Error ? error.message : "Không thể tải lịch sử");
export const listedNames = (names: string[]) => names.map((name) => name || "Thuốc chưa rõ tên").join(", ") || "Không có thuốc";

export function historySummary(item: HistoryItem): { label: string; tone: Tone } {
  if (item.kind === "MEDICATION") return { label: "Đã xác nhận", tone: "success" };
  if (item.kind === "REVIEW") return decisions[item.status];
  if (item.status === "RUNNING") return { label: "Chưa hoàn tất", tone: "neutral" };
  if (item.severity) return { label: `${item.finding_count} cảnh báo, ${(item.finding_count ?? 0) > 1 ? "cao nhất: " : ""}${severities[item.severity].label.toLocaleLowerCase("vi")}`, tone: severities[item.severity].tone };
  if (item.status === "FAILED") return { label: "Lỗi khi kiểm tra", tone: "warning" };
  // No finding says nothing when the medicines were not fully checked.
  return item.coverage === "ASSESSED" || item.coverage === "NOT_APPLICABLE"
    ? { label: "Chưa thấy cảnh báo", tone: "neutral" } : { label: "Chưa kiểm tra đủ", tone: "warning" };
}

const Outdated = () => <Notice tone="warning">Kết quả này không còn khớp với danh sách thuốc hiện tại.</Notice>;

function AssessmentDetail({ data }: { data: AssessmentHistory }) {
  const notes = Object.values(data.checks).flatMap((check) => check.limitations);
  return (
    <>
      {data.outdated && <Outdated />}
      <p>{formatDate(data.at)}</p>
      <p>Thuốc: {listedNames(data.names)}</p>
      <h3>Cảnh báo</h3>
      {data.findings.length ? (
        <ul className="history-findings">
          {data.findings.map((finding) => (
            <li key={finding.id}>
              <Badge tone={severities[finding.severity].tone}>{severities[finding.severity].label}</Badge>
              <strong>{findingTypes[finding.finding_type]}</strong>
              {finding.names.length > 0 && <span>{listedNames(finding.names)}</span>}
            </li>
          ))}
        </ul>
      ) : <p>Chưa thấy cảnh báo. Điều này không có nghĩa là an toàn.</p>}
      <h3>Phạm vi kiểm tra</h3>
      <dl className="detail-list">
        {Object.entries(data.checks).map(([key, check]) => (
          <div key={key}>
            <dt>{checkNames[key] ?? key}</dt>
            <dd>{check.execution === "FAILED" ? "Lỗi khi kiểm tra" : coverage[check.coverage] ?? "Chưa đánh giá đầy đủ"}</dd>
          </div>
        ))}
      </dl>
      <h3>Phản hồi của bác sĩ</h3>
      {data.reviews.length ? data.reviews.map((review) => (
        <div key={review.id}>
          <p>{review.decision ? `${decisions[review.decision].label}, ${formatDate(review.reviewed_at!)}`
            : review.status === "CANCELLED" ? "Yêu cầu đã rút" : "Đang chờ phản hồi"}</p>
          {review.notes && <p>{review.notes}</p>}
        </div>
      )) : <p>Chưa gửi bác sĩ xem.</p>}
      {(notes.length > 0 || data.findings.length > 0) && (
        <details>
          <summary>Ghi chú gốc từ nguồn dữ liệu</summary>
          <ul>{[...data.findings.map((finding) => finding.explanation), ...notes].map((note, index) => <li key={index}>{note}</li>)}</ul>
        </details>
      )}
    </>
  );
}

function MedicationDetail({ data }: { data: MedicationVersions }) {
  return (
    <ol className="history-versions">
      {data.versions.map((version) => (
        <li key={version.id}>
          <strong>{[version.name || "Thuốc chưa rõ tên", version.strength].filter(Boolean).join(" ")}</strong>
          {version.dose && <p>Liều: {version.dose}</p>}
          {version.instructions && <p>Cách dùng: {version.instructions}</p>}
          <small>{version.outdated ? "Bản cũ" : "Bản hiện tại"}, xác nhận {formatDate(version.confirmed_at)}</small>
        </li>
      ))}
    </ol>
  );
}

type Target = { kind: "MEDICATION" | "ASSESSMENT"; id: string };
function Detail({ target, onClose }: { target: Target; onClose: () => void }) {
  const [medication, setMedication] = useState<MedicationVersions | null>(null);
  const [assessment, setAssessment] = useState<AssessmentHistory | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    const failed = () => active && setError("Không mở được mục này. Mục có thể không còn hoặc bạn không có quyền xem.");
    if (target.kind === "MEDICATION") historyApi.medication(target.id).then((value) => active && setMedication(value), failed);
    else historyApi.assessment(target.id).then((value) => active && setAssessment(value), failed);
    return () => { active = false; };
  }, [target]);
  return (
    <Modal title={target.kind === "MEDICATION" ? "Các lần xác nhận thuốc" : "Kết quả kiểm tra"} onClose={onClose}>
      {error ? <p role="alert">{error}</p> : !medication && !assessment && <p role="status">Đang tải…</p>}
      {medication && <MedicationDetail data={medication} />}
      {assessment && <AssessmentDetail data={assessment} />}
    </Modal>
  );
}

const none = { q: "", start: "", end: "" };
export function MedicationHistory() {
  const [kind, setKind] = useState("");
  const [form, setForm] = useState(none);
  const [filters, setFilters] = useState(none);
  const [page, setPage] = useState(1);
  const [data, setData] = useState<HistoryPage | null>(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  // The dashboard links straight to one result; the server still checks who may open it.
  const [params, setParams] = useSearchParams();
  const linked = params.get("assessment");
  const [target, setTarget] = useState<Target | null>(linked ? { kind: "ASSESSMENT", id: linked } : null);
  function close() {
    setTarget(null);
    if (linked) setParams({}, { replace: true });
  }
  useEffect(() => {
    let active = true;
    setError("");
    setData(null);
    historyApi.list({ kind, ...filters, page: String(page) })
      .then((value) => active && setData(value), (reason) => active && setError(message(reason)));
    return () => { active = false; };
  }, [kind, filters, page, attempt]);
  const filtered = Boolean(kind || filters.q || filters.start || filters.end);
  const pages = data ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1;
  function apply(event: FormEvent) {
    event.preventDefault();
    setPage(1);
    setFilters(form);
  }
  function clear() {
    setKind("");
    setForm(none);
    setFilters(none);
    setPage(1);
  }
  return (
    <>
      <PageHeading title="Lịch sử thuốc và kết quả" />
      <Card>
        <div className="tabs" role="group" aria-label="Loại lịch sử">
          {kinds.map(([value, label]) => (
            <button key={value} aria-pressed={kind === value} className={kind === value ? "active" : ""}
              onClick={() => { setKind(value); setPage(1); }}>{label}</button>
          ))}
        </div>
        <form className="history-filter" onSubmit={apply}>
          <Field label="Tên thuốc">
            <input maxLength={120} value={form.q} onChange={(e) => setForm({ ...form, q: e.target.value })} />
          </Field>
          <Field label="Từ ngày">
            <input type="date" min="2000-01-01" max={form.end || "2100-12-31"} value={form.start} onChange={(e) => setForm({ ...form, start: e.target.value })} />
          </Field>
          <Field label="Đến ngày">
            <input type="date" min={form.start || "2000-01-01"} max="2100-12-31" value={form.end} onChange={(e) => setForm({ ...form, end: e.target.value })} />
          </Field>
          <button className="button secondary">Lọc</button>
        </form>
        {error && (
          <Notice tone="warning">
            {error} <button className="text-button" onClick={() => setAttempt(attempt + 1)}>Thử lại</button>
          </Notice>
        )}
        {!data && !error && <p role="status">Đang tải lịch sử…</p>}
        {data && !data.items.length && (filtered
          ? <EmptyState title="Không có mục phù hợp" description="Thử đổi tên thuốc hoặc khoảng ngày."
              action={<button className="button secondary" onClick={clear}>Bỏ lọc</button>} />
          : <EmptyState title="Chưa có lịch sử" description="Thuốc đã xác nhận và kết quả kiểm tra sẽ hiện ở đây."
              action={<TextLink to="/intake">Nhập toa thuốc</TextLink>} />)}
        {data && data.items.length > 0 && (
          <>
            <ul className="history-list">
              {data.items.map((item) => {
                const { label, tone } = historySummary(item);
                const open: Target | null = item.kind === "MEDICATION" ? { kind: item.kind, id: item.id }
                  : item.assessment_id ? { kind: "ASSESSMENT", id: item.assessment_id } : null;
                return (
                  <li key={item.kind + item.id}>
                    <div>
                      <small>{kindLabels[item.kind]}, {formatDate(item.at)}</small>
                      <h2>{listedNames(item.names)}</h2>
                      {item.notes && <p>{item.notes}</p>}
                      {item.outdated && <small>{item.kind === "MEDICATION" ? "Đã có bản mới hơn" : "Không còn khớp danh sách thuốc hiện tại"}</small>}
                    </div>
                    <Badge tone={tone}>{label}</Badge>
                    {open && <button className="button secondary" aria-label={`Xem ${kindLabels[item.kind].toLocaleLowerCase("vi")}: ${listedNames(item.names)}`}
                      onClick={() => setTarget(open)}>Xem</button>}
                  </li>
                );
              })}
            </ul>
            {pages > 1 && (
              <nav className="history-pages" aria-label="Phân trang">
                <button className="button secondary" disabled={page === 1} onClick={() => setPage(page - 1)}>Trang trước</button>
                <span>Trang {page}/{pages}</span>
                <button className="button secondary" disabled={page >= pages} onClick={() => setPage(page + 1)}>Trang sau</button>
              </nav>
            )}
          </>
        )}
      </Card>
      {target && <Detail target={target} onClose={close} />}
    </>
  );
}
