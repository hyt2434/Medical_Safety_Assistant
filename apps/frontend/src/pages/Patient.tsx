import { useCareMode, LiveReminders } from "./PersistentCare";
import { useState } from "react";
import { Link } from "react-router-dom";
import { IntakeWorkspace } from "../IntakeWorkspace";
import {
  ArrowRight,
  Bell,
  CalendarDays,
  Check,
  Clock3,
  HeartHandshake,
  Pill,
  Plus,
  Search,
  ShieldCheck,
} from "lucide-react";
import {
  Badge,
  Card,
  CardHeading,
  EmptyState,
  Field,
  Modal,
  Notice,
  PageHeading,
  TextLink,
} from "../components";
import { formatDate, today, useDemo } from "../state";
import { DesignAsset } from "../design";
import type { Medicine } from "../state";

import { PatientDashboard } from "./PatientDashboard";
import { LiveMedications, LivePatientDashboard } from "./LiveHome";

export function Dashboard() {
  const { authStatus } = useDemo();
  const mode = useCareMode(authStatus);
  if (mode === "loading") return <p role="status">Đang tải…</p>;
  return mode === "live" ? <LivePatientDashboard /> : <PatientDashboard />;
}
export function Medications() {
  const { authStatus } = useDemo();
  const mode = useCareMode(authStatus);
  if (mode === "loading") return <p role="status">Đang tải…</p>;
  return mode === "live" ? <LiveMedications /> : <DemoMedications />;
}
export { Profile } from "./HealthProfile";

function DemoMedications() {
  const { state, update } = useDemo();
  const [search, setSearch] = useState("");
  const [filter, setFilter] = useState("all");
  const [detail, setDetail] = useState<Medicine | null>(null);
  const [adding, setAdding] = useState(false);
  const filtered = state.medicines.filter(
    (m) =>
      `${m.name} ${m.ingredient}`
        .toLocaleLowerCase("vi")
        .includes(search.toLocaleLowerCase("vi")) &&
      (filter === "all" || (filter === "verified" ? m.verified : !m.verified)),
  );
  return (
    <>
      <PageHeading
        title="Thuốc của tôi"
        action={
          <button className="button" onClick={() => setAdding(true)}>
            <Plus size={18} /> Thêm thuốc
          </button>
        }
      />
      <Notice>
        Danh sách dưới đây là dữ liệu mô phỏng. Thuốc nhập mới được lưu ở trạng
        thái chưa xác nhận và không tự tạo lịch nhắc.
      </Notice>
      <div className="toolbar">
        <div className="search-input">
          <Search size={19} />
          <input
            aria-label="Tìm thuốc hoặc hoạt chất"
            placeholder="Tìm tên thuốc hoặc hoạt chất..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </div>
        <div className="tabs" aria-label="Lọc thuốc">
          {[
            ["all", "Tất cả"],
            ["verified", "Đã xác nhận"],
            ["unverified", "Cần xác nhận"],
          ].map(([id, label]) => (
            <button
              aria-pressed={filter === id}
              className={filter === id ? "active" : ""}
              key={id}
              onClick={() => setFilter(id)}
            >
              {label}
            </button>
          ))}
        </div>
      </div>
      <div className="flow-split">
        <Card>
          <CardHeading
            icon={<DesignAsset name="pill" />}
            title="Danh sách thuốc"
          />
          <div className="medicine-cards">
            {filtered.map((m) => (
              <Card key={m.id}>
                <CardHeading
                  icon={<Pill />}
                  title={m.name}
                  detail={`${m.strength}, Hoạt chất: ${m.ingredient || "Chưa xác định"}`}
                  action={
                    <Badge tone={m.verified ? "success" : "warning"}>
                      {m.verified ? "Đã xác nhận mẫu" : "Cần xác nhận"}
                    </Badge>
                  }
                />
                <div className="med-detail-line">
                  <Clock3 size={18} />
                  <span>
                    {m.time}, {m.instruction}
                  </span>
                </div>
                <div className="med-detail-line">
                  <ShieldCheck size={18} />
                  <span>Chưa có đánh giá tương tác thực tế</span>
                </div>
                <div className="card-bottom">
                  <button className="text-button" onClick={() => setDetail(m)}>
                    Xem chi tiết <ArrowRight size={16} />
                  </button>
                  <TextLink to="/chat">Hỏi Tiểu Bạch</TextLink>
                </div>
              </Card>
            ))}
          </div>
        </Card>
        <Card>
          <CardHeading
            icon={<DesignAsset name="pill" />}
            title="Hiểu từng thuốc"
          />
          <p>Chọn thuốc để xem chi tiết.</p>
          <div className="illustration-panel">
            <DesignAsset name="clinic" />
          </div>
          <Badge>Trước khi sử dụng thuốc</Badge>
          <TextLink to="/medication-history">Lịch sử thuốc và kết quả</TextLink>
        </Card>
      </div>
      {!filtered.length && (
        <EmptyState
          title="Không tìm thấy thuốc"
          description="Thử tìm theo tên khác hoặc thay bộ lọc."
          action={
            <button
              className="button secondary"
              onClick={() => {
                setSearch("");
                setFilter("all");
              }}
            >
              Xóa bộ lọc
            </button>
          }
        />
      )}
      {detail && (
        <Modal
          title={`${detail.name} ${detail.strength}`}
          onClose={() => setDetail(null)}
        >
          <dl className="detail-list">
            <dt>Hoạt chất</dt>
            <dd>{detail.ingredient || "Chưa xác định"}</dd>
            <dt>Cách dùng đã ghi</dt>
            <dd>{detail.instruction}</dd>
            <dt>Giờ uống</dt>
            <dd>{detail.time}</dd>
            <dt>Trạng thái</dt>
            <dd>
              {detail.verified
                ? "Đã xác nhận"
                : "Cần đối chiếu với toa gốc"}
            </dd>
          </dl>
          <Notice>
            Thông tin này không phải chỉ định. Nếu có điểm chưa rõ, hãy hỏi bác
            sĩ hoặc dược sĩ.
          </Notice>
        </Modal>
      )}
      {adding && (
        <Modal
          title="Thêm thuốc vào danh sách"
          onClose={() => setAdding(false)}
        >
          <form
            onSubmit={(e) => {
              e.preventDefault();
              const data = new FormData(e.currentTarget);
              update({
                medicines: [
                  ...state.medicines,
                  {
                    id: crypto.randomUUID(),
                    name: String(data.get("name")).trim(),
                    strength: String(data.get("strength")).trim(),
                    ingredient: String(data.get("ingredient")).trim(),
                    instruction: String(data.get("instruction")).trim(),
                    time: "08:00",
                    verified: false,
                  },
                ],
              });
              setAdding(false);
            }}
          >
            <Field label="Tên thuốc *">
              <input name="name" required maxLength={100} />
            </Field>
            <Field label="Hàm lượng *">
              <input name="strength" required placeholder="Ví dụ: 5 mg" />
            </Field>
            <Field label="Hoạt chất (nếu biết)">
              <input name="ingredient" />
            </Field>
            <Field label="Cách dùng trên toa *">
              <input name="instruction" required />
            </Field>
            <Notice>
              Thuốc mới chưa được xác nhận. Hãy dùng luồng nhập toa để kiểm tra
              và xác nhận trước khi đánh giá.
            </Notice>
            <button className="button full-width" type="submit">
              Lưu thuốc chưa xác nhận
            </button>
          </form>
        </Modal>
      )}
    </>
  );
}

function DemoReminders() {
  const { state, update } = useDemo();
  const [selected, setSelected] = useState(today());
  const [symptom, setSymptom] = useState(false);
  const [status, setStatus] = useState("");
  const dates = Array.from({ length: 7 }, (_, i) => {
    const date = new Date(`${today()}T12:00:00+07:00`);
    date.setDate(date.getDate() + i - 2);
    return {
      key: new Intl.DateTimeFormat("en-CA", {
        year: "numeric",
        month: "2-digit",
        day: "2-digit",
        timeZone: "Asia/Bangkok",
      }).format(date),
      day: new Intl.DateTimeFormat("vi-VN", {
        weekday: "short",
        timeZone: "Asia/Bangkok",
      }).format(date),
      date: date.getDate(),
    };
  });
  const doses = state.doses.filter((d) => d.date === selected);
  const completed = doses.filter((d) => d.state === "taken").length;
  return (
    <>
      <PageHeading
        title="Lịch thuốc của bạn"
        action={
          <Link className="button" to="/reminders/new">
            <Plus size={18} /> Thiết lập lịch mới
          </Link>
        }
      />
      <div className="date-strip">
        {dates.map((d) => (
          <button
            key={d.key}
            className={d.key === selected ? "active" : ""}
            aria-pressed={d.key === selected}
            onClick={() => setSelected(d.key)}
          >
            <small>{d.key === today() ? "Hôm nay" : d.day}</small>
            <strong>{d.date}</strong>
          </button>
        ))}
      </div>
      <div className="workflow-grid">
        <Card>
          <CardHeading
            icon={<CalendarDays />}
            title={
              selected === today()
                ? "Lịch hôm nay"
                : `Ngày ${selected.split("-").reverse().join("/")}`
            }
            detail={`${completed}/${doses.length} cữ được ghi nhận đã uống`}
          />
          {doses.length ? (
            <div className="dose-timeline">
              {doses.map((d) => (
                <div className={`dose-item ${d.state}`} key={d.id}>
                  <div className="dose-time">
                    <strong>{d.time}</strong>
                    <Clock3 size={16} />
                  </div>
                  <div className="dose-content">
                    <div className="inline spread">
                      <h3>
                        {d.name} <span>{d.strength}</span>
                      </h3>
                      <Badge
                        tone={
                          d.state === "taken"
                            ? "success"
                            : d.state === "skipped"
                              ? "warning"
                              : "neutral"
                        }
                      >
                        {d.state === "taken"
                          ? "Đã uống"
                          : d.state === "skipped"
                            ? "Đã bỏ qua"
                            : "Chưa ghi nhận"}
                      </Badge>
                    </div>
                    <p>{d.instruction}</p>
                    <div className="actions">
                      <Link
                        className="text-link"
                        to={`/reminders/edit/${d.id}`}
                      >
                        Sửa lời nhắc
                      </Link>
                      {d.state === "upcoming" ? (
                        <>
                          <button
                            className="button small"
                            disabled={selected !== today()}
                            onClick={() =>
                              update({
                                doses: state.doses.map((x) =>
                                  x.id === d.id ? { ...x, state: "taken" } : x,
                                ),
                              })
                            }
                          >
                            <Check size={17} /> Đã uống
                          </button>
                          <button
                            className="button secondary small"
                            disabled={selected !== today()}
                            onClick={() =>
                              update({
                                doses: state.doses.map((x) =>
                                  x.id === d.id
                                    ? { ...x, state: "skipped" }
                                    : x,
                                ),
                              })
                            }
                          >
                            Bỏ qua
                          </button>
                        </>
                      ) : (
                        <button
                          className="text-button"
                          disabled={selected !== today()}
                          onClick={() =>
                            update({
                              doses: state.doses.map((x) =>
                                x.id === d.id ? { ...x, state: "upcoming" } : x,
                              ),
                            })
                          }
                        >
                          Hoàn tác ghi nhận
                        </button>
                      )}
                      <label className="switch-label">
                        <input
                          type="checkbox"
                          checked={d.enabled}
                          onChange={(e) =>
                            update({
                              doses: state.doses.map((x) =>
                                x.id === d.id
                                  ? { ...x, enabled: e.target.checked }
                                  : x,
                              ),
                            })
                          }
                        />
                        {d.enabled ? "Lịch đang bật" : "Lịch đã tắt"}
                      </label>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <EmptyState
              title="Chưa có lịch cho ngày này"
              description="Bản mẫu chỉ lưu các cữ thuốc đã thiết lập, không tự suy ra lịch cho ngày khác."
            />
          )}
        </Card>
        <aside className="stack">
          <Card>
            <CardHeading icon={<Bell />} title="Cách nhận lời nhắc" />
            <p>
              Lịch hiện tại chỉ hiển thị trong ứng dụng. Trình duyệt chưa gửi
              chuông báo khi bạn đóng trang.
            </p>
            <Notice>
              Thay đổi giờ dùng thuốc đã kê cần được chuyên gia xác nhận. Bản
              mẫu không tự đổi lịch điều trị.
            </Notice>
          </Card>
          <Card>
            <CardHeading
              icon={<HeartHandshake />}
              title="Bạn thấy không khỏe?"
            />
            <p>
              Ghi lại triệu chứng để chuẩn bị trao đổi với bác sĩ hoặc dược sĩ.
            </p>
            <button
              className="button secondary full-width"
              onClick={() => setSymptom(true)}
            >
              Ghi nhận triệu chứng
            </button>
          </Card>
          {state.symptoms.map((s) => (
            <Card key={s.id}>
              <Badge
                tone={
                  s.route === "emergency"
                    ? "danger"
                    : s.route === "review"
                      ? "warning"
                      : "neutral"
                }
              >
                {s.route === "emergency"
                  ? "Cần trợ giúp khẩn cấp"
                  : s.route === "review"
                    ? "Cần hỏi chuyên gia"
                    : "Ghi nhận để theo dõi"}
              </Badge>
              <p>{s.text}</p>
              <small>{formatDate(s.createdAt)}</small>
            </Card>
          ))}
        </aside>
      </div>
      <p role="status">{status}</p>
      {symptom && (
        <Modal title="Ghi nhận triệu chứng" onClose={() => setSymptom(false)}>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              const data = new FormData(e.currentTarget);
              const route = String(data.get("route")) as
                "monitor" | "review" | "emergency";
              update({
                symptoms: [
                  ...state.symptoms,
                  {
                    id: crypto.randomUUID(),
                    text: String(data.get("text")).trim(),
                    route,
                    createdAt: new Date().toISOString(),
                  },
                ],
              });
              setStatus(
                route === "emergency"
                  ? "Nếu đang có dấu hiệu nguy hiểm, hãy đến cơ sở cấp cứu ngay hoặc nhờ người gần bạn hỗ trợ. Không chờ phản hồi trong ứng dụng."
                  : "Đã lưu ghi nhận mẫu. Chưa gửi đến chuyên gia.",
              );
              setSymptom(false);
            }}
          >
            <Notice tone="danger">
              Nếu khó thở, đau ngực, ngất hoặc có dấu hiệu nguy hiểm: tìm trợ
              giúp cấp cứu thực tế ngay, không chờ phản hồi trong ứng dụng.
            </Notice>
            <Field label="Triệu chứng bạn muốn ghi lại *">
              <textarea name="text" required maxLength={1000} />
            </Field>
            <Field
              label="Mức hỗ trợ bạn đang cần"
              hint="Bạn tự chọn mức hỗ trợ. Ứng dụng không phân loại triệu chứng."
            >
              <select name="route">
                <option value="monitor">
                  Ghi lại triệu chứng nhẹ để theo dõi
                </option>
                <option value="review">Cần trao đổi với chuyên gia</option>
                <option value="emergency">
                  Đang có dấu hiệu nguy hiểm / cần cấp cứu
                </option>
              </select>
            </Field>
            <button type="submit" className="button full-width">
              Lưu ghi nhận
            </button>
          </form>
        </Modal>
      )}
    </>
  );
}

export function Chat() {
  return <IntakeWorkspace initialMode="chat" />;
}

export function Reminders() {
  const {authStatus} = useDemo();
  const mode = useCareMode(authStatus);
  if (mode === "loading") return <p role="status">Đang tải…</p>;
  return mode === "live" ? <LiveReminders /> : <DemoReminders />;
}
