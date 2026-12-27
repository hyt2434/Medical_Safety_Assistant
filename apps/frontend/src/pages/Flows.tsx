import { useCareMode, LiveDoseHistory, LiveReminderEditor } from "./PersistentCare";
import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import {
  Badge,
  Card,
  CardHeading,
  EmptyState,
  Field,
  Notice,
  PageHeading,
  TextLink,
} from "../components";
import { DesignAsset, Metric } from "../design";
import { caseStatus, formatDate, today, useDemo } from "../state";
import { api } from "../api";
import { roleLabel } from "../access";
import type { RoleCode } from "../access";

function LocalNotice() {
  return (
    <Notice>
      Thao tác mô phỏng trong phiên trình duyệt; chưa gửi dữ liệu đến người khác
      hoặc dịch vụ y tế.
    </Notice>
  );
}

export function SourceReview() {
  const { state } = useDemo();
  return (
    <>
      <PageHeading
        title="Đối chiếu thông tin toa thuốc"
      />

      <div className="flow-split">
        <Card>
          <CardHeading title="Thuốc được ghi nhận" />
          {state.draft.length ? (
            state.draft.map((m, i) => (
              <div className="choice-row" key={m.id}>
                <strong>
                  {i + 1}. {m.name || "Chưa có tên thuốc"}
                </strong>
                <p>
                  {m.strength || "Thiếu hàm lượng"} ·{" "}
                  {m.instruction || "Thiếu cách dùng"}
                </p>
                <Badge tone="warning">Cần đối chiếu</Badge>
              </div>
            ))
          ) : (
            <EmptyState
              title="Chưa có dữ liệu thuốc"
              description="Nhập tay hoặc chọn bộ dữ liệu mẫu trước khi kiểm tra."
              action={
                <Link to="/intake" className="button">
                  Về nhập toa
                </Link>
              }
            />
          )}
        </Card>
        <Card>
          <CardHeading title="Nguồn và độ tin cậy" />
          <p>{state.source || "Chưa chọn nguồn"}</p>
          <p>
            Tên thuốc, hàm lượng và hoạt chất chưa rõ cần được sửa hoặc giữ
            trạng thái chưa đánh giá.
          </p>
          <TextLink to="/intake?mode=manual">Sửa thông tin thủ công</TextLink>
        </Card>
      </div>
      {state.draft.length > 0 && (
        <div className="public-actions">
          <Link className="button" to="/verify">
            Xác nhận từng thuốc →
          </Link>
        </div>
      )}
    </>
  );
}
type FlowEvent = { id: string; at: string; title: string; detail: string };
function useLocalRecords(category: string) {
  const { state } = useDemo();
  const key = `tieu-bach-flow:${state.accountId}:${category}`;
  const [records, setRecords] = useState<FlowEvent[]>(() => {
    try {
      return JSON.parse(sessionStorage.getItem(key) || "[]");
    } catch {
      return [];
    }
  });
  const [error, setError] = useState("");
  function save(next: FlowEvent[]) {
    try {
      sessionStorage.setItem(key, JSON.stringify(next));
      setRecords(next);
      setError("");
    } catch {
      setError(
        "Không lưu được dữ liệu phiên. Hãy kiểm tra quyền lưu trữ của trình duyệt.",
      );
    }
  }
  function add(title: string, detail: string) {
    save([
      { id: crypto.randomUUID(), at: new Date().toISOString(), title, detail },
      ...records,
    ]);
  }
  return {
    records,
    add,
    remove: (id: string) => save(records.filter((r) => r.id !== id)),
    error,
  };
}
export function ReviewTracking() {
  const { state } = useDemo();
  const requests = state.cases.filter(
    (c) => c.source === "Người dùng phiên hiện tại",
  );
  return (
    <>
      <PageHeading
        title="Theo dõi yêu cầu chuyên gia"
      />
      <div className="flow-split">
        <Card>
          <CardHeading
            icon={<DesignAsset name="clock" />}
            title="Trạng thái yêu cầu"
          />
          {requests.length ? (
            requests.map((c) => (
              <div className="choice-row" key={c.id}>
                <div className="inline spread">
                  <strong>{c.id}</strong>
                  <Badge
                    tone={c.status === "responded" ? "success" : "warning"}
                  >
                    {caseStatus[c.status]}
                  </Badge>
                </div>
                <p>{c.question}</p>
                <small>{formatDate(c.createdAt)}</small>
                {c.response && <Notice>{c.response}</Notice>}
                <TextLink to="/results">Xem kết quả và phản hồi</TextLink>
              </div>
            ))
          ) : (
            <EmptyState
              title="Chưa có yêu cầu"
              description="Xác nhận toa thuốc trước khi gửi câu hỏi cho chuyên gia."
              action={
                <Link className="button" to="/intake">
                  Nhập toa thuốc
                </Link>
              }
            />
          )}
        </Card>
        <Card>
          <CardHeading title="Trong lúc chờ" />
          <p>Không tự đổi thuốc hoặc liều dùng theo thông tin mô phỏng.</p>
          <TextLink to="/results">Xem kết quả trước đó</TextLink>
        </Card>
      </div>
    </>
  );
}
export function MedicineDetail() {
  const { state } = useDemo();
  const { id } = useParams();
  const med = state.medicines.find((m) => m.id === id);
  if (!med)
    return (
      <EmptyState
        title="Không tìm thấy thuốc"
        description="Thuốc có thể đã bị xóa khỏi tủ thuốc."
        action={
          <Link to="/medications" className="button">
            Về tủ thuốc
          </Link>
        }
      />
    );
  return (
    <>
      <PageHeading
        title={med.name}
        description={`${med.strength} · Chi tiết thuốc trong bản mẫu`}
      />
      <div className="flow-split">
        <Card>
          <CardHeading
            icon={<DesignAsset name="pill" />}
            title="Thông tin thuốc"
          />
          <dl className="flow-details">
            {[
              ["Tên trên toa", med.name],
              ["Hoạt chất", med.ingredient || "Chưa xác định"],
              ["Hàm lượng", med.strength],
              ["Cách dùng", med.instruction],
              ["Giờ trong lịch", med.time],
            ].map(([label, value]) => (
              <div key={label}>
                <dt>{label}</dt>
                <dd>{value || "Chưa có thông tin"}</dd>
              </div>
            ))}
          </dl>
          <Badge tone={med.verified ? "success" : "warning"}>
            {med.verified ? "Đã xác nhận mẫu" : "Cần xác nhận"}
          </Badge>
        </Card>
        <Card>
          <CardHeading title="Nguồn & lịch sử" />
          <div className="illustration-panel">
            <DesignAsset name="clinic" />
          </div>
          <p>
            Thông tin do người dùng nhập hoặc lấy từ bộ dữ liệu minh họa; chưa
            đối chiếu DAV trực tiếp.
          </p>
          <TextLink to="/medication-history">Xem lịch sử thuốc</TextLink>
        </Card>
      </div>
      <div className="flow-links">
        <Link to="/medications">Về danh sách thuốc</Link>
        <Link to="/reminders">Xem lịch nhắc</Link>
      </div>
    </>
  );
}
function DemoDoseHistory() {
  const { state } = useDemo();
  const [filter, setFilter] = useState("all");
  const rows = state.doses.filter(
    (d) => d.state !== "upcoming" && (filter === "all" || d.state === filter),
  );
  return (
    <>
      <PageHeading
        title="Lịch sử dùng thuốc"
      />
      <Field label="Trạng thái">
        <select value={filter} onChange={(e) => setFilter(e.target.value)}>
          <option value="all">Tất cả</option>
          <option value="taken">Đã uống</option>
          <option value="skipped">Đã bỏ qua</option>
        </select>
      </Field>
      <Card>
        {rows.length ? (
          rows.map((d) => (
            <div className="medicine-row" key={d.id}>
              <span className="icon-tile">
                <DesignAsset name="clock" />
              </span>
              <div className="grow">
                <strong>
                  {d.name} {d.strength}
                </strong>
                <p>
                  {d.date} · {d.time}
                </p>
              </div>
              <Badge tone={d.state === "taken" ? "success" : "warning"}>
                {d.state === "taken" ? "Đã uống" : "Đã bỏ qua"}
              </Badge>
            </div>
          ))
        ) : (
          <EmptyState
            title="Chưa có lần ghi nhận"
            description="Các thao tác đã uống hoặc bỏ qua sẽ xuất hiện tại đây."
            action={
              <Link to="/reminders" className="button">
                Mở lịch thuốc
              </Link>
            }
          />
        )}
      </Card>
      <TextLink to="/reminders">Về lịch thuốc</TextLink>
    </>
  );
}
export { MedicationHistory } from "./History";
export { HealthSummary } from "./Summary";
export { ShareSummary } from "./ShareSummary";
export function Caregivers() {
  const [contact, setContact] = useState("");
  const [days, setDays] = useState("30");
  const [remind, setRemind] = useState(false);
  const { records, add, remove, error } = useLocalRecords("caregivers");
  return (
    <>
      <PageHeading
        title="Người thân đồng hành"
      />
      <LocalNotice />
      <div className="flow-split">
        <Card>
          <CardHeading
            icon={<DesignAsset name="file" />}
            title="Mời người hỗ trợ"
          />
          <form
            className="flow-form"
            onSubmit={(e) => {
              e.preventDefault();
              if (contact.trim()) {
                add(
                  contact.trim(),
                  `Xem lịch thuốc${remind ? " · Nhận nhắc theo yêu cầu" : ""} · ${days} ngày`,
                );
                setContact("");
              }
            }}
          >
            <Field label="Email / số liên hệ">
              <input
                required
                value={contact}
                onChange={(e) => setContact(e.target.value)}
              />
            </Field>
            <Field label="Thời hạn">
              <select value={days} onChange={(e) => setDays(e.target.value)}>
                <option value="7">7 ngày</option>
                <option value="30">30 ngày</option>
                <option value="90">90 ngày</option>
              </select>
            </Field>
            <label className="settings-row">
              <span>Nhận nhắc theo yêu cầu</span>
              <input
                type="checkbox"
                checked={remind}
                onChange={(e) => setRemind(e.target.checked)}
              />
            </label>
            <button className="button">Lưu lời mời</button>
          </form>
          {error && <p role="alert">{error}</p>}
          {records.map((r) => (
            <div className="choice-row" key={r.id}>
              <strong>{r.title}</strong>
              <p>{r.detail}</p>
              <Badge>Chưa gửi</Badge>
              <button className="button danger" onClick={() => remove(r.id)}>
                Thu hồi
              </button>
            </div>
          ))}
        </Card>
        <Card>
          <CardHeading
            icon={<DesignAsset name="lock" />}
            title="Quyền của người thân"
          />
          {[
            ["Xem lịch thuốc", "Cho phép"],
            ["Nhận nhắc theo yêu cầu", "Tùy chọn"],
            ["Thay đổi toa thuốc", "Không"],
          ].map(([name, status]) => (
            <div className="medicine-row" key={name}>
              <span className="grow">{name}</span>
              <Badge>{status}</Badge>
            </div>
          ))}
        </Card>
      </div>
    </>
  );
}
function DemoReminderEditor() {
  const { state, update } = useDemo();
  const navigate = useNavigate();
  const { id } = useParams();
  const existing = state.doses.find((d) => d.id === id);
  const [medicineId, setMedicine] = useState(existing?.medicineId || "");
  const [time, setTime] = useState(existing?.time || "08:00");
  const [date, setDate] = useState(existing?.date || today());
  const [confirmed, setConfirmed] = useState(false);
  const med = state.medicines.find((m) => m.id === medicineId && m.verified);
  return (
    <>
      <PageHeading
        title={existing ? "Chỉnh sửa lời nhắc" : "Tạo lời nhắc uống thuốc"}
      />
      <div className="flow-split">
        <Card>
          <form
            className="flow-form"
            onSubmit={(e) => {
              e.preventDefault();
              if (!med || !confirmed) return;
              const dose = {
                id: existing?.id || crypto.randomUUID(),
                medicineId: med.id,
                name: med.name,
                strength: med.strength,
                time,
                date,
                instruction: med.instruction,
                enabled: true,
                state: existing?.state || ("upcoming" as const),
              };
              update({
                doses: existing
                  ? state.doses.map((d) => (d.id === existing.id ? dose : d))
                  : [...state.doses, dose],
              });
              navigate("/reminders");
            }}
          >
            <Field label="Thuốc đã xác nhận">
              <select
                required
                value={medicineId}
                onChange={(e) => setMedicine(e.target.value)}
              >
                <option value="">Chọn thuốc</option>
                {state.medicines
                  .filter((m) => m.verified)
                  .map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.name} {m.strength}
                    </option>
                  ))}
              </select>
            </Field>
            <Field label="Giờ nhắc">
              <input
                type="time"
                required
                value={time}
                onChange={(e) => setTime(e.target.value)}
              />
            </Field>
            <Field label="Ngày">
              <input
                type="date"
                required
                value={date}
                onChange={(e) => setDate(e.target.value)}
              />
            </Field>
            <label className="settings-row">
              <span>
                Tôi đã đối chiếu lịch này với toa và muốn tạo lời nhắc mẫu.
              </span>
              <input
                type="checkbox"
                checked={confirmed}
                onChange={(e) => setConfirmed(e.target.checked)}
              />
            </label>
            <button className="button" disabled={!med || !confirmed}>
              Lưu lời nhắc
            </button>
          </form>
        </Card>
        <Card>
          <CardHeading title="Kiểm tra trước khi lưu" />
          <p>
            {med?.instruction || "Chọn một thuốc đã xác nhận để xem cách dùng."}
          </p>
          <Notice>
            Lời nhắc chỉ hiển thị trong ứng dụng; chưa gửi thông báo nền.
          </Notice>
          <TextLink to="/reminders">Về lịch thuốc</TextLink>
        </Card>
      </div>
    </>
  );
}
export { ReviewerHome } from "./RoleDashboards";

export function ReviewRecord({ decision = false }: { decision?: boolean }) {
  const { state, updateDataReview } = useDemo();
  const { id } = useParams();
  const record = state.dataReviews.find((r) => r.id === id);
  const [value, setValue] = useState(record?.value || "");
  const [note, setNote] = useState(record?.note || "");
  const [status, setStatus] = useState(record?.status || "in-review");
  const [saved, setSaved] = useState(false);
  const { add, error } = useLocalRecords("review-history");
  if (!record)
    return (
      <EmptyState
        title="Không tìm thấy bản ghi"
        description="Chọn bản ghi trong hàng chờ đối soát."
        action={<Link to="/reviewer/queue">Mở hàng chờ</Link>}
      />
    );
  return (
    <>
      <PageHeading
        title={
          decision ? "Quyết định đối soát ánh xạ" : "Chi tiết bản ghi nguồn"
        }
      />
      <LocalNotice />
      <div className="flow-split">
        <Card>
          <CardHeading
            title={decision ? "Thông tin quyết định" : record.title}
          />
          <form
            className="flow-form"
            onSubmit={(e) => {
              e.preventDefault();
              if (!note.trim() || !value.trim()) return;
              updateDataReview(record.id, {
                value: value.trim(),
                note: note.trim(),
                status: status as typeof record.status,
              });
              add(record.id, `${status} · ${value} · ${note}`);
              setSaved(true);
            }}
          >
            <Field label="Mã bản ghi">
              <input readOnly value={record.id} />
            </Field>
            <Field label="Hoạt chất / giá trị đề xuất">
              <input
                value={value}
                onChange={(e) => {
                  setValue(e.target.value);
                  setSaved(false);
                }}
                required
              />
            </Field>
            <Field label="Hành động">
              <select
                value={status}
                onChange={(e) => {
                  setStatus(e.target.value as typeof status);
                  setSaved(false);
                }}
              >
                <option value="pending">Yêu cầu bổ sung</option>
                <option value="in-review">Đang đối chiếu</option>
                <option value="released">Ghi nhận quyết định mẫu</option>
              </select>
            </Field>
            <Field label="Lý do">
              <textarea
                required
                value={note}
                onChange={(e) => {
                  setNote(e.target.value);
                  setSaved(false);
                }}
              />
            </Field>
            <button
              className="button"
              disabled={!state.serverPermissions.includes("catalog.edit")}
            >
              Lưu quyết định
            </button>
            {saved && <p role="status">Đã lưu quyết định trong phiên.</p>}
            {error && <p role="alert">{error}</p>}
          </form>
        </Card>
        <Card>
          <CardHeading title="Dấu vết thay đổi" />
          <p>DAV → Ánh xạ hoạt chất → DDInter</p>
          <Badge tone="warning">Chưa kết nối nguồn trực tiếp</Badge>
          <p>
            Người thực hiện:{" "}
            {state.accounts.find((a) => a.id === state.accountId)?.fullName}
          </p>
          <TextLink to="/reviewer/history">Xem lịch sử duyệt</TextLink>
          {!decision && (
            <TextLink to={`/reviewer/mapping/${record.id}`}>
              Mở quyết định ánh xạ
            </TextLink>
          )}
        </Card>
      </div>
    </>
  );
}
export function ReviewHistory() {
  const { records } = useLocalRecords("review-history");
  return (
    <>
      <PageHeading
        title="Lịch sử duyệt dữ liệu"
      />
      <Card>
        {records.length ? (
          records.map((r) => (
            <div className="choice-row" key={r.id}>
              <strong>{r.title}</strong>
              <p>{r.detail}</p>
              <small>{formatDate(r.at)}</small>
            </div>
          ))
        ) : (
          <EmptyState
            title="Chưa có quyết định"
            description="Lưu quyết định trong màn hình đối soát để xem lịch sử tại đây."
            action={
              <Link to="/reviewer" className="button">
                Mở đối soát dữ liệu
              </Link>
            }
          />
        )}
      </Card>
    </>
  );
}
export { MyTickets, ReportIssue, SupportDashboard, TicketAssignments, TicketPage, TicketQueue } from "./Support";

export function AdminRoles() {
  const [roles, setRoles] = useState<
    { code: RoleCode; name: string; permissions: string[] }[]
  >([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [reloadKey, setReloadKey] = useState(0);
  useEffect(() => {
    setLoading(true);
    setError("");
    let cancelled = false;
    api<{ roles: typeof roles }>("/api/admin/roles")
      .then((r) => {
        if (!cancelled) setRoles(r.roles);
      })
      .catch((e) => {
        if (!cancelled) setError(e.message);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [reloadKey]);
  return (
    <>
      <PageHeading
        title="Vai trò & phạm vi truy cập"
      />
      {loading && <p role="status">Đang tải vai trò…</p>}
      {error && (
        <div className="load-error" role="alert">
          <p>{error}</p>
          <button
            className="button secondary"
            onClick={() => setReloadKey((n) => n + 1)}
          >
            Thử lại
          </button>
        </div>
      )}
      <div className="flow-split">
        <Card>
          <CardHeading title="Định nghĩa vai trò" />
          <div className="flow-stack">
            {roles.map((r) => (
              <div className="choice-row" key={r.code}>
                <strong>{roleLabel[r.code]}</strong>
                <details>
                  <summary>
                    {r.permissions.length} quyền truy cập · Xem chi tiết kỹ
                    thuật
                  </summary>
                  <p>{r.permissions.join(" · ")}</p>
                </details>
                <Badge>{r.code}</Badge>
              </div>
            ))}
          </div>
        </Card>
        <Card>
          <CardHeading title="Kiểm soát phân quyền" />
          {[
            "Quyền truy cập được lưu trong cơ sở dữ liệu",
            "Vai trò hiện tại được xác nhận khi đăng nhập",
            "Quan hệ chăm sóc được tách riêng",
            "Quyền đã thu hồi hoặc hết hạn không thể tiếp tục sử dụng",
          ].map((s) => (
            <div className="medicine-row" key={s}>
              {s}
            </div>
          ))}
          <TextLink to="/admin/accounts">Cấp hoặc thu hồi vai trò</TextLink>
        </Card>
      </div>
    </>
  );
}
export function Operations() {
  const { state } = useDemo();
  return (
    <>
      <PageHeading
        title="Trung tâm vận hành"
      />
      <div className="metrics-three">
        <Metric
          value={
            state.dataReviews.filter((r) => r.status !== "released").length
          }
          label="Bản ghi mẫu chờ đối soát"
        />
        <Metric value="00" label="Nguồn y tế kết nối" icon="database" />
      </div>
      <div className="two-grid">
        <Card>
          <CardHeading title="Quản lý truy cập" />
          <TextLink to="/admin/accounts">Tài khoản và role</TextLink>
          <TextLink to="/admin/audit">Nhật ký bảo mật</TextLink>
        </Card>
        <Card>
          <CardHeading title="Nguồn và nhân sự" />
          <TextLink to="/admin/database">Nguồn dữ liệu dược</TextLink>
          <TextLink to="/admin/staff">Danh sách nhân sự</TextLink>
          <TextLink to="/admin/tickets">Phân công hỗ trợ</TextLink>
        </Card>
      </div>
    </>
  );
}

export { HcpPatientWorkspace as HcpPatientSummary } from "./HcpPatientWorkspace";

export function DoseHistory() {
  const {authStatus} = useDemo();
  const mode = useCareMode(authStatus);
  if (mode === "loading") return <p role="status">Đang tải…</p>;
  return mode === "live" ? <LiveDoseHistory /> : <DemoDoseHistory />;
}

export function ReminderEditor() {
  const {authStatus} = useDemo();
  const mode = useCareMode(authStatus);
  if (mode === "loading") return <p role="status">Đang tải…</p>;
  return mode === "live" ? <LiveReminderEditor /> : <DemoReminderEditor />;
}
