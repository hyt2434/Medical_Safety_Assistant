import { useCallback, useEffect, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { ArrowRight } from "lucide-react";
import { Badge, Card, CardHeading, EmptyState, Field, Notice, PageHeading } from "../components";
import { Metric } from "../design";
import { ApiError, reviewApi } from "../api";
import type { ReferenceDecision, ReviewDecision, ReviewRecordDetail, ReviewSubject } from "../api";
import { formatDate } from "../state";
import { useLoad } from "../useLoad";
import "./role-dashboards.css";

const labels: Record<ReviewDecision, string> = {
  ACCEPT: "Đúng nguồn", PROPOSE_CORRECTION: "Cần sửa", NEEDS_REVIEW: "Cần xem thêm", REJECT: "Không dùng",
};
const tones = { ACCEPT: "success", PROPOSE_CORRECTION: "warning", NEEDS_REVIEW: "warning", REJECT: "danger" } as const;
const subjects = { COMPONENT: "Hoạt chất", DDINTER_MAPPING: "Mã DDInter" };
const choices = ["ACCEPT", "PROPOSE_CORRECTION", "REJECT"] as const;
const status = (decision: ReviewDecision | null) =>
  <Badge tone={decision ? tones[decision] : "neutral"}>{decision ? labels[decision] : "Chưa rà soát"}</Badge>;
const count = (value: number) => value.toLocaleString("vi-VN");

function Pages({ page, total, size, onChange }: { page: number; total: number; size: number; onChange: (page: number) => void }) {
  const pages = Math.ceil(total / size);
  if (pages < 2) return null;
  return (
    <nav className="history-pages" aria-label="Phân trang">
      <button className="button secondary" disabled={page <= 1} onClick={() => onChange(page - 1)}>Trang trước</button>
      <span>Trang {page}/{count(pages)}</span>
      <button className="button secondary" disabled={page >= pages} onClick={() => onChange(page + 1)}>Trang sau</button>
    </nav>
  );
}

export function ReviewerHome() {
  const { data, state } = useLoad(reviewApi.summary);
  return (
    <div className="role-overview">
      <PageHeading title="Tổng quan dữ liệu" action={<Link className="button" to="/reviewer/queue">Rà soát thuốc <ArrowRight size={18} /></Link>} />
      {state}
      {data && (
        <div className="overview-metrics">
          <Metric value={count(data.unreviewed)} label="Chưa rà soát" icon="clock" to="/reviewer/queue" />
          <Metric value={count(data.needs_correction)} label="Cần sửa" to="/reviewer/queue?status=PROPOSE_CORRECTION" />
          <Metric value={count(data.accepted)} label="Đúng nguồn" icon="check" to="/reviewer/queue?status=ACCEPT" />
        </div>
      )}
      <Card>
        <CardHeading title="Quyết định gần đây" />
        <RecentDecisions />
      </Card>
    </div>
  );
}

function RecentDecisions() {
  const { data, state } = useLoad(useCallback(() => reviewApi.history(1), []));
  if (!data) return state;
  return data.decisions.length ? <DecisionList decisions={data.decisions.slice(0, 5)} link /> : <p>Chưa có quyết định nào.</p>;
}

function DecisionList({ decisions, link }: { decisions: ReferenceDecision[]; link?: boolean }) {
  return (
    <ul className="review-decisions">
      {decisions.map((row) => (
        <li key={row.id}>
          <div>
            {link && (row.medication_id
              ? <Link className="text-link" to={`/reviewer/records/${row.medication_id}`}>{row.brand_name}</Link>
              : <strong>{row.source_record_id}</strong>)}
            <span>{row.subject_type !== "MEDICATION" && `${subjects[row.subject_type]}${row.ingredient ? ` ${row.ingredient}` : ""}: `}{row.reason}</span>
            <small>{row.reviewer ?? "Người rà soát"}, {formatDate(row.decided_at)}{!row.current_build && ", bản dữ liệu cũ"}</small>
          </div>
          {status(row.decision)}
        </li>
      ))}
    </ul>
  );
}

export function DataReview() {
  const [params, setParams] = useSearchParams();
  const q = params.get("q") ?? "", filter = params.get("status") ?? "UNREVIEWED";
  const unmapped = params.get("unmapped") === "true", page = Math.max(1, Number(params.get("page")) || 1);
  const [text, setText] = useState(q);
  const change = useCallback((next: Record<string, string>) => setParams((previous) => {
    const merged = new URLSearchParams(previous);
    if (!("page" in next)) merged.delete("page");
    for (const [key, value] of Object.entries(next)) if (value) merged.set(key, value); else merged.delete(key);
    return merged;
  }, { replace: true }), [setParams]);
  useEffect(() => {
    if (text.trim() === q) return;
    const timer = setTimeout(() => change({ q: text.trim() }), 300);
    return () => clearTimeout(timer);
  }, [text, q, change]);
  const { data, state } = useLoad(useCallback(
    () => reviewApi.records({ q, status: filter === "ALL" ? "" : filter, unmapped, page }), [q, filter, unmapped, page]));
  return (
    <>
      <PageHeading title="Rà soát dữ liệu thuốc" />
      <div className="review-filters">
        <Field label="Tìm tên thuốc"><input type="search" maxLength={120} value={text} onChange={(e) => setText(e.target.value)} /></Field>
        <Field label="Trạng thái">
          <select value={filter} onChange={(e) => change({ status: e.target.value })}>
            <option value="UNREVIEWED">Chưa rà soát</option>
            {choices.map((key) => <option key={key} value={key}>{labels[key]}</option>)}
            <option value="ALL">Tất cả</option>
          </select>
        </Field>
        <label className="check-label">
          <input type="checkbox" checked={unmapped} onChange={(e) => change({ unmapped: e.target.checked ? "true" : "" })} />
          Có hoạt chất thiếu mã DDInter
        </label>
      </div>
      {state}
      {data && (data.records.length ? (
        <Card>
          <CardHeading title={`${count(data.total)} thuốc`} />
          <div className="overview-list">
            {data.records.map((row) => (
              <Link className="overview-row" key={row.id} to={`/reviewer/records/${row.id}`}>
                <div><strong>{row.brand_name}</strong><span>{row.ingredients}</span></div>
                {row.unmapped ? <Badge tone="warning">Thiếu mã DDInter</Badge> : <span />}
                {status(row.decision)}
                <ArrowRight size={18} aria-hidden="true" />
              </Link>
            ))}
          </div>
          <Pages page={data.page} total={data.total} size={data.page_size} onChange={(next) => change({ page: String(next) })} />
        </Card>
      ) : <EmptyState title="Không có thuốc phù hợp" description="Thử đổi từ khóa hoặc trạng thái." />)}
    </>
  );
}

export function ReviewRecord() {
  const { id = "" } = useParams();
  const { data: record, setData, state, reload } = useLoad(useCallback(() => reviewApi.record(id), [id]));
  if (!record) return <><PageHeading title="Dữ liệu thuốc" />{state}</>;
  return (
    <>
      <PageHeading title={record.brand_name} action={status(record.subject.decision)} />
      <div className="review-record">
        <Card>
          <CardHeading title="Bản ghi" />
          <dl className="flow-details">
            <div><dt>Dạng bào chế</dt><dd>{record.dosage_form ?? "Không có"}</dd></div>
            <div><dt>Số đăng ký</dt><dd>{record.registration ?? "Không có"}</dd></div>
            <div><dt>Nhà sản xuất</dt><dd>{record.manufacturer ?? "Không có"}</dd></div>
          </dl>
          <h3 className="review-subheading">Hoạt chất</h3>
          <ul className="review-components">
            {record.components.map((item) => (
              <li key={item.subject.id}>
                <div>
                  <strong>{item.name}</strong>
                  <span>Trên nhãn: {item.text}</span>
                  <span>{item.mapping ? `DDInter: ${item.mapping.target_name ?? "không rõ tên"} (${item.mapping.target_id ?? "chưa có mã"})` : "Chưa có mã DDInter"}</span>
                </div>
                {item.subject.decision && <div><small>Hoạt chất</small>{status(item.subject.decision)}</div>}
                {item.mapping?.subject.decision && <div><small>Mã DDInter</small>{status(item.mapping.subject.decision)}</div>}
              </li>
            ))}
          </ul>
          <details>
            <summary>Nguồn dữ liệu</summary>
            <dl className="flow-details review-sources">
              <div><dt>Phiên bản</dt><dd>{record.dataset_build.slice(0, 12)}</dd></div>
              {listSubjects(record).map(({ subject, label }) => (
                <div key={subject.type + subject.id}><dt>{label}</dt><dd>{subject.source.locator}</dd></div>
              ))}
            </dl>
          </details>
        </Card>
        <DecisionForm key={record.dataset_build} record={record} onSaved={setData} onReload={reload} />
      </div>
      <Card>
        <CardHeading title="Lịch sử quyết định" />
        {record.history.length ? <DecisionList decisions={record.history} /> : <p>Chưa có quyết định nào.</p>}
      </Card>
    </>
  );
}

function listSubjects(record: ReviewRecordDetail): { label: string; subject: ReviewSubject }[] {
  return [{ label: "Cả bản ghi thuốc", subject: record.subject }, ...record.components.flatMap((item) => [
    { label: `Hoạt chất ${item.name}`, subject: item.subject },
    ...(item.mapping ? [{ label: `Mã DDInter của ${item.name}`, subject: item.mapping.subject }] : []),
  ])];
}

function DecisionForm({ record, onSaved, onReload }: { record: ReviewRecordDetail; onSaved: (record: ReviewRecordDetail) => void; onReload: () => void }) {
  const [index, setIndex] = useState(0);
  const [decision, setDecision] = useState<ReviewDecision | "">("");
  const [reason, setReason] = useState("");
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<"" | "stale" | "failed">("");
  const [busy, setBusy] = useState(false);
  const options = listSubjects(record);
  const { subject } = options[index] ?? options[0];
  return (
    <Card>
      <CardHeading title="Quyết định" />
      <form className="flow-form" onChange={() => setSaved(false)} onSubmit={async (e) => {
        e.preventDefault();
        if (!decision) return;
        setBusy(true);
        setError("");
        try {
          onSaved(await reviewApi.decide(record.subject.id, { subject_type: subject.type, subject_id: subject.id, decision,
            reason: reason.trim(), dataset_build: record.dataset_build, seen_decision_id: subject.decision_id }));
          setDecision("");
          setReason("");
          setSaved(true);
        } catch (failure) {
          setError(failure instanceof ApiError && failure.status === 409 ? "stale" : "failed");
        }
        setBusy(false);
      }}>
        <Field label="Phần được rà soát">
          <select value={index} onChange={(e) => setIndex(Number(e.target.value))}>
            {options.map((option, position) => <option key={option.subject.type + option.subject.id} value={position}>{option.label}</option>)}
          </select>
        </Field>
        <fieldset className="review-choices">
          <legend>Kết luận</legend>
          {choices.map((key) => (
            <label className="check-label" key={key}>
              <input type="radio" name="decision" required checked={decision === key} onChange={() => setDecision(key)} /> {labels[key]}
            </label>
          ))}
        </fieldset>
        <Field label="Lý do">
          <textarea required rows={4} maxLength={2000} value={reason}
            onChange={(e) => { e.target.setCustomValidity(e.target.value.trim() ? "" : "Hãy nhập lý do"); setReason(e.target.value); }} />
        </Field>
        <p className="review-note">Quyết định chỉ nói về chất lượng dữ liệu, không phải xác nhận lâm sàng.</p>
        {error === "stale" && (
          <Notice tone="warning">
            Bản ghi vừa thay đổi, quyết định chưa được lưu. <button type="button" className="text-button" onClick={() => { setError(""); onReload(); }}>Tải bản mới</button>
          </Notice>
        )}
        {error === "failed" && <p role="alert">Chưa lưu được quyết định. Hãy thử lại.</p>}
        {saved && <p role="status">Đã lưu quyết định.</p>}
        <div className="form-footer"><button className="button" disabled={busy}>Lưu quyết định</button></div>
      </form>
    </Card>
  );
}

export function ReviewHistory() {
  const [page, setPage] = useState(1);
  const { data, state } = useLoad(useCallback(() => reviewApi.history(page), [page]));
  return (
    <>
      <PageHeading title="Lịch sử rà soát" />
      {state}
      {data && (data.decisions.length ? (
        <Card>
          <DecisionList decisions={data.decisions} link />
          <Pages page={data.page} total={data.total} size={data.page_size} onChange={setPage} />
        </Card>
      ) : <EmptyState title="Chưa có quyết định nào" description="Quyết định xuất hiện ở đây sau khi bạn rà soát một thuốc."
          action={<Link className="button" to="/reviewer/queue">Rà soát thuốc</Link>} />)}
    </>
  );
}
