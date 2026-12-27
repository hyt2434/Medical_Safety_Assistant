import { useCareMode, LiveReminders } from "./PersistentCare";
import { useState } from "react";
import { Link } from "react-router-dom";
import { IntakeWorkspace } from "../IntakeWorkspace";
import {
  Bell,
  CalendarDays,
  Check,
  Clock3,
  HeartHandshake,
  Plus,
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
} from "../components";
import { formatDate, today, useDemo } from "../state";

export { PatientDashboard as Dashboard } from "./PatientDashboard";
export { Medications } from "./Medications";
export { Profile } from "./HealthProfile";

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
              hint="Bạn tự chọn mức hỗ trợ; bản mẫu chưa có hệ thống phân loại triệu chứng y khoa."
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
