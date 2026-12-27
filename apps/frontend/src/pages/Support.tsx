import { useCallback, useEffect, useState } from "react";
import type { ReactNode } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import { ArrowRight, Plus } from "lucide-react";
import { Badge, Card, CardHeading, EmptyState, Field, Notice, PageHeading } from "../components";
import { Metric } from "../design";
import { supportApi } from "../api";
import type { SupportAssignments, SupportTicket, SupportTicketDetail, TicketStatus } from "../api";
import { formatDate } from "../state";
import "./role-dashboards.css";

const message = (error: unknown) => (error instanceof Error ? error.message : "Không thể tải yêu cầu hỗ trợ");
const labels: Record<TicketStatus, string> = {
  OPEN: "Mới", IN_PROGRESS: "Đang xử lý", AWAITING_USER: "Chờ người gửi trả lời", RESOLVED: "Đã xử lý", CLOSED: "Đã đóng",
};
const tones = { OPEN: "info", IN_PROGRESS: "info", AWAITING_USER: "warning", RESOLVED: "success", CLOSED: "neutral" } as const;
const statusOf = (status: TicketStatus, mine = false) =>
  <Badge tone={tones[status]}>{mine && status === "AWAITING_USER" ? "Chờ bạn trả lời" : labels[status]}</Badge>;
const isDone = (ticket: SupportTicket) => ticket.status === "RESOLVED" || ticket.status === "CLOSED";

function useLoad<T>(load: () => Promise<T>) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let active = true;
    setError("");
    load().then((value) => active && setData(value), (reason) => active && setError(message(reason)));
    return () => { active = false; };
  }, [load, attempt]);
  const state = error ? (
    <Notice tone="warning">
      {error} <button className="text-button" onClick={() => setAttempt(attempt + 1)}>Thử lại</button>
    </Notice>
  ) : !data && <p role="status">Đang tải…</p>;
  return { data, setData, state };
}

function TicketRow({ ticket, to, detail, mine }: { ticket: SupportTicket; to: string; detail: string; mine?: boolean }) {
  return (
    <Link className="overview-row" to={to}>
      <div><strong>{ticket.subject}</strong><span>{detail}</span></div>
      {statusOf(ticket.status, mine)}
      <ArrowRight size={18} aria-hidden="true" />
    </Link>
  );
}
const updated = (ticket: SupportTicket) => `${ticket.code}, cập nhật ${formatDate(ticket.updated_at)}`;

export function MyTickets() {
  const { data, state } = useLoad(supportApi.mine);
  const report = <Link className="button" to="/support/new" state={useLocation().state}><Plus size={18} /> Báo sự cố</Link>;
  return (
    <>
      <PageHeading title="Hỗ trợ kỹ thuật" action={data?.length ? report : undefined} />
      {state}
      {data && !data.length && (
        <EmptyState title="Bạn chưa gửi yêu cầu nào" description="Báo lỗi khi ứng dụng không hoạt động đúng." action={report} />
      )}
      {data && data.length > 0 && (
        <Card>
          <div className="overview-list">
            {data.map((ticket) => <TicketRow key={ticket.id} ticket={ticket} to={`/support/${ticket.id}`} detail={updated(ticket)} mine />)}
          </div>
        </Card>
      )}
    </>
  );
}

/** Record ids in an address could point to a patient, so they never leave the page. */
const pageName = (path: string) => path.replace(/[0-9a-f]{8}-[0-9a-f-]{27}/gi, "…");

export function ReportIssue() {
  const navigate = useNavigate();
  const from = (useLocation().state as { from?: string } | null)?.from;
  const [subject, setSubject] = useState("");
  const [text, setText] = useState("");
  const [technical, setTechnical] = useState(true);
  const [reviewing, setReviewing] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const details = [from && `Trang: ${pageName(from)}`, `Trình duyệt: ${navigator.userAgent}`].filter(Boolean).join("\n");
  const description = text.trim() + (technical ? `\n\n${details}` : "");
  async function send() {
    setBusy(true);
    setError("");
    try {
      const ticket = await supportApi.report({ subject: subject.trim(), description });
      navigate(`/support/${ticket.id}`, { replace: true, state: { created: true } });
    } catch (reason) {
      setError(message(reason));
      setBusy(false);
    }
  }
  return (
    <>
      <PageHeading title={reviewing ? "Kiểm tra trước khi gửi" : "Báo sự cố"} />
      <Card>
        {reviewing ? (
          <div className="support-form">
            <h2>{subject.trim()}</h2>
            <p className="support-text">{description}</p>
            {error && <p role="alert">{error}</p>}
            <div className="form-footer">
              <button className="button secondary" disabled={busy} onClick={() => setReviewing(false)}>Sửa lại</button>
              <button className="button" disabled={busy} onClick={send}>Gửi yêu cầu</button>
            </div>
          </div>
        ) : (
          <form className="flow-form support-form" onSubmit={(e) => { e.preventDefault(); setReviewing(true); }}>
            <Field label="Vấn đề">
              <input required maxLength={150} pattern=".*\S.*" value={subject} onChange={(e) => setSubject(e.target.value)} />
            </Field>
            <Field label="Bạn đã làm gì và thấy gì?" hint="Không ghi mật khẩu, tên thuốc hay thông tin bệnh.">
              <textarea required maxLength={3000} rows={5} value={text}
                onChange={(e) => { e.target.setCustomValidity(e.target.value.trim() ? "" : "Hãy mô tả vấn đề"); setText(e.target.value); }} />
            </Field>
            <label className="check-label">
              <input type="checkbox" checked={technical} onChange={(e) => setTechnical(e.target.checked)} />
              Gửi kèm thông tin trình duyệt
            </label>
            <div className="form-footer">
              <Link className="button secondary" to="/support">Hủy</Link>
              <button className="button">Xem lại</button>
            </div>
          </form>
        )}
      </Card>
    </>
  );
}

export function TicketPage() {
  const { id = "" } = useParams();
  const created = (useLocation().state as { created?: boolean } | null)?.created;
  const { data: ticket, setData, state } = useLoad<SupportTicketDetail>(useCallback(() => supportApi.detail(id), [id]));
  const [text, setText] = useState("");
  const [status, setStatus] = useState<TicketStatus>("IN_PROGRESS");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const staff = ticket?.role === "STAFF";
  async function run(action: () => Promise<SupportTicketDetail>) {
    setBusy(true);
    setError("");
    try {
      setData(await action());
      setText("");
    } catch (reason) {
      setError(message(reason));
    }
    setBusy(false);
  }
  if (!ticket) return <><PageHeading title="Yêu cầu hỗ trợ" />{state}</>;
  return (
    <>
      <PageHeading title={ticket.subject} />
      {created && ticket.status === "OPEN" && <p role="status">Đã gửi yêu cầu {ticket.code}.</p>}
      <Card>
        <dl className="flow-details">
          <div><dt>Mã</dt><dd>{ticket.code}</dd></div>
          <div><dt>Trạng thái</dt><dd>{statusOf(ticket.status, !staff)}</dd></div>
          {staff ? <div><dt>Người gửi</dt><dd>{ticket.requester ?? "Chưa rõ"}</dd></div>
            : <div><dt>Người xử lý</dt><dd>{ticket.assignee ?? "Chưa phân công"}</dd></div>}
        </dl>
        <ol className="support-messages" aria-label="Trao đổi">
          {ticket.messages.map((row) => (
            <li key={row.id}>
              <strong>{row.mine ? "Bạn" : row.author ?? "Người dùng"}</strong> <small>{formatDate(row.created_at)}</small>
              <p className="support-text">{row.content}</p>
            </li>
          ))}
        </ol>
        {ticket.status === "CLOSED" ? <p>Yêu cầu đã đóng.</p> : (
          <form className="flow-form support-form" onSubmit={(e) => {
            e.preventDefault();
            run(() => supportApi.reply(ticket.id, { text: text.trim(), ...(staff && { status }) }));
          }}>
            <Field label="Trả lời" hint={staff ? "Chỉ hỏi thông tin kỹ thuật, không hỏi mật khẩu hay thông tin bệnh." : undefined}>
              <textarea required maxLength={4000} rows={4} value={text}
                onChange={(e) => { e.target.setCustomValidity(e.target.value.trim() ? "" : "Hãy nhập nội dung"); setText(e.target.value); }} />
            </Field>
            {staff && (
              <Field label="Trạng thái sau khi trả lời">
                <select value={status} onChange={(e) => setStatus(e.target.value as TicketStatus)}>
                  {(["IN_PROGRESS", "AWAITING_USER", "RESOLVED"] as const).map((key) => <option key={key} value={key}>{labels[key]}</option>)}
                </select>
              </Field>
            )}
            {error && <p role="alert">{error}</p>}
            <div className="form-footer">
              {!staff && (
                <button type="button" className="button secondary" disabled={busy} onClick={() => run(() => supportApi.close(ticket.id))}>
                  Đóng yêu cầu
                </button>
              )}
              <button className="button" disabled={busy}>Gửi trả lời</button>
            </div>
          </form>
        )}
      </Card>
    </>
  );
}

export function TicketQueue() {
  const { data, state } = useLoad(supportApi.queue);
  const [filter, setFilter] = useState<TicketStatus | "ACTIVE" | "ALL">("ACTIVE");
  const [query, setQuery] = useState("");
  const needle = query.trim().toLocaleLowerCase("vi");
  const visible = data?.filter((ticket) => (filter === "ALL" || (filter === "ACTIVE" ? !isDone(ticket) : ticket.status === filter))
    && `${ticket.code} ${ticket.subject}`.toLocaleLowerCase("vi").includes(needle));
  return (
    <>
      <PageHeading title="Yêu cầu được giao" />
      {state}
      {visible && (
        <>
          <div className="two-grid">
            <Field label="Tìm yêu cầu"><input type="search" value={query} onChange={(e) => setQuery(e.target.value)} /></Field>
            <Field label="Trạng thái">
              <select value={filter} onChange={(e) => setFilter(e.target.value as typeof filter)}>
                <option value="ACTIVE">Chưa xong</option>
                <option value="ALL">Tất cả</option>
                {Object.entries(labels).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
              </select>
            </Field>
          </div>
          {visible.length ? (
            <Card>
              <div className="overview-list">
                {visible.map((ticket) => <TicketRow key={ticket.id} ticket={ticket} to={`/staff/tickets/${ticket.id}`} detail={updated(ticket)} />)}
              </div>
            </Card>
          ) : <EmptyState title="Không có yêu cầu nào" description="Yêu cầu xuất hiện ở đây khi quản trị viên giao cho bạn." />}
        </>
      )}
    </>
  );
}

export function SupportDashboard() {
  const { data, state } = useLoad(supportApi.queue);
  const count = (...statuses: TicketStatus[]) => data!.filter((ticket) => statuses.includes(ticket.status)).length;
  const pending = data?.filter((ticket) => !isDone(ticket)) ?? [];
  let body: ReactNode = state;
  if (data) body = (
    <>
      <div className="overview-metrics">
        <Metric value={count("OPEN")} label="Yêu cầu mới" icon="clock" />
        <Metric value={count("IN_PROGRESS")} label="Đang xử lý" />
        <Metric value={count("AWAITING_USER")} label="Chờ người gửi trả lời" icon="clock" />
      </div>
      <Card>
        <CardHeading title="Cần xử lý" />
        {pending.length ? (
          <div className="overview-list">
            {pending.slice(0, 5).map((ticket) => <TicketRow key={ticket.id} ticket={ticket} to={`/staff/tickets/${ticket.id}`} detail={updated(ticket)} />)}
          </div>
        ) : <p>Không có yêu cầu đang chờ xử lý.</p>}
      </Card>
    </>
  );
  return (
    <div className="role-overview">
      <PageHeading title="Tổng quan hỗ trợ" action={<Link className="button" to="/staff/tickets">Xem yêu cầu được giao</Link>} />
      {body}
    </div>
  );
}

function AssignRow({ ticket, staff, onSaved }: { ticket: SupportTicket; staff: SupportAssignments["staff"]; onSaved: (ticket: SupportTicket) => void }) {
  const [person, setPerson] = useState(ticket.assignee_id ?? "");
  const [note, setNote] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const missing = ticket.assignee_id && !staff.some((row) => row.id === ticket.assignee_id);
  return (
    <form className="assign-row" onSubmit={async (e) => {
      e.preventDefault();
      setBusy(true);
      setError("");
      setNote("");
      try {
        const saved = await supportApi.assign(ticket.id, person);
        onSaved(saved);
        setNote(`Đã giao cho ${saved.assignee}.`);
      } catch (reason) {
        setError(message(reason));
      }
      setBusy(false);
    }}>
      <div>
        <strong>{ticket.subject}</strong>
        <small>{ticket.code}, {ticket.requester ?? "người dùng"} gửi {formatDate(ticket.created_at)}</small>
        {statusOf(ticket.status)}
      </div>
      {ticket.status === "CLOSED" ? <span>{ticket.assignee ?? "Chưa phân công"}</span> : (
        <div className="assign-controls">
          <select required aria-label={`Người xử lý ${ticket.code}`} value={person} onChange={(e) => setPerson(e.target.value)}>
            <option value="">Chọn người xử lý</option>
            {missing && <option value={ticket.assignee_id!} disabled>{ticket.assignee ?? "Tài khoản cũ"} (không còn hoạt động)</option>}
            {staff.map((row) => <option key={row.id} value={row.id}>{row.full_name}</option>)}
          </select>
          <button className="button secondary" disabled={busy || !person || person === ticket.assignee_id} aria-label={`Giao ${ticket.code}`}>Giao</button>
        </div>
      )}
      {note && <p role="status">{note}</p>}
      {error && <p role="alert">{error}</p>}
    </form>
  );
}

export function TicketAssignments() {
  const { data, setData, state } = useLoad(supportApi.assignments);
  const [filter, setFilter] = useState("WAITING");
  const visible = data?.tickets.filter((ticket) => filter === "ALL" || (filter === "WAITING" ? !ticket.assignee_id && ticket.status !== "CLOSED" : !isDone(ticket)));
  return (
    <>
      <PageHeading title="Phân công hỗ trợ" />
      {state}
      {data && visible && (
        <>
          <div className="support-filter">
            <Field label="Hiển thị">
              <select value={filter} onChange={(e) => setFilter(e.target.value)}>
                <option value="WAITING">Chưa phân công</option>
                <option value="ACTIVE">Chưa xong</option>
                <option value="ALL">Tất cả</option>
              </select>
            </Field>
          </div>
          {!data.staff.length && <Notice tone="warning">Chưa có nhân viên hỗ trợ nào đang hoạt động.</Notice>}
          {visible.length ? (
            <Card>
              {visible.map((ticket) => (
                <AssignRow key={ticket.id} ticket={ticket} staff={data.staff} onSaved={(saved) =>
                  setData({ ...data, tickets: data.tickets.map((row) => (row.id === saved.id ? saved : row)) })} />
              ))}
            </Card>
          ) : <EmptyState title="Không có yêu cầu nào" description="" />}
        </>
      )}
    </>
  );
}
