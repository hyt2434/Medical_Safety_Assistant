import { useCallback, useEffect } from "react";
import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { ArrowRight, Clock3, Plus } from "lucide-react";
import { historyApi, remindersApi } from "../api";
import { Badge, CardHeading, TextLink } from "../components";
import { onDoseChange } from "../doseAlerts";
import { LoadState } from "../LoadState";
import { myMedicines } from "../medicines";
import { ProfileReminder } from "../ProfileReminder";
import { formatDate, useDemo } from "../state";
import { useRecords } from "../useRecords";
import type { Loaded } from "../useRecords";
import { historySummary, listedNames } from "./History";

/** Each card loads on its own: one failure never hides the others. */
function Panel<T>({ title, state, className = "", action, children }: {
  title: string; state: Loaded<T>; className?: string; action?: (data: T) => ReactNode; children: (data: T) => ReactNode;
}) {
  return <section className={`card ${className}`} aria-label={title}>
    <CardHeading title={title} action={state.data !== null && action?.(state.data)} />
    <LoadState state={state} />
    {state.data !== null && children(state.data)}
  </section>;
}

export function PatientDashboard() {
  const { state } = useDemo();
  const account = state.accounts.find((item) => item.id === state.accountId);
  const checks = useRecords(useCallback(() => historyApi.list({ kind: "ASSESSMENT", page_size: "1" }).then((page) => page.items), []));
  const doses = useRecords(remindersApi.today), refreshDoses = doses.retry;
  useEffect(() => onDoseChange(refreshDoses), [refreshDoses]); // Answered in the dose alert or in another tab.
  const medicines = useRecords(useCallback(() => remindersApi.entries().then((entries) => myMedicines(entries).current), []));
  return <div className="patient-home">
    <header className="patient-home-heading">
      <h1>Chào {account?.fullName || "bạn"}</h1>
      <Link className="button" to="/intake"><Plus size={18} /> Thêm toa thuốc</Link>
    </header>
    <ProfileReminder />
    <Panel title="Lần kiểm tra gần nhất" state={checks} className="patient-last-check"
      action={([last]) => last && <Badge tone={historySummary(last).tone}>{historySummary(last).label}</Badge>}>
      {([last]) => last ? <>
        <p><strong>{listedNames(last.names)}</strong><br /><small>{formatDate(last.at)}</small></p>
        {last.outdated && <p>Danh sách thuốc đã thay đổi. Bạn nên kiểm tra lại.</p>}
        {!last.severity && <p>Chưa thấy cảnh báo không có nghĩa là an toàn.</p>}
        <TextLink to={last.assessment_id ? `/medication-history?assessment=${last.assessment_id}` : "/medication-history"}>Xem kết quả</TextLink>
      </> : <><p className="patient-home-empty">Bạn chưa kiểm tra tương tác thuốc lần nào.</p>
        <TextLink to="/intake">Nhập toa để kiểm tra</TextLink></>}
    </Panel>
    <div className="patient-home-grid">
      <Panel title="Lịch uống hôm nay" state={doses}>
        {(rows) => {
          const taken = rows.filter((row) => row.status === "TAKEN").length;
          const waiting = rows.filter((row) => row.status === "PENDING" && row.due).length;
          const next = rows.filter((row) => row.status === "PENDING" && !row.due).sort((a, b) => a.scheduled_for.localeCompare(b.scheduled_for))[0];
          return rows.length ? <>
            {next && <Link className="patient-next-dose" to="/reminders"><Clock3 size={24} aria-hidden="true" />
              <div><span>Lần tiếp theo</span><strong>{next.time} · {next.name}</strong></div><ArrowRight size={18} aria-hidden="true" /></Link>}
            <div className="patient-day-progress"><div><span>Đã ghi nhận uống</span><strong>{taken}/{rows.length} lần</strong></div>
              <progress value={taken} max={rows.length} aria-label="Số lần uống đã ghi nhận" /></div>
            {waiting > 0 && <p>{waiting} lần đã đến giờ, chưa ghi nhận.</p>}
            <TextLink to="/reminders">Mở lịch thuốc</TextLink>
          </> : <><p className="patient-home-empty">Hôm nay chưa có lịch uống.</p><TextLink to="/reminders">Mở lịch thuốc</TextLink></>;
        }}
      </Panel>
      <Panel title="Thuốc đang dùng" state={medicines} action={(items) => items.length > 0 && <Badge>{items.length} thuốc</Badge>}>
        {(items) => items.length ? <>
          <ul className="my-medicines">{items.slice(0, 3).map((item) => <li key={item.id}>
            <div><strong>{item.title}</strong>{item.usage && <p>{item.usage}</p>}</div>
            {item.unclear && <Badge tone="warning">Chưa rõ còn dùng</Badge>}</li>)}</ul>
          <TextLink to="/medications">Xem tất cả thuốc</TextLink>
        </> : <><p className="patient-home-empty">Chưa có thuốc nào được lưu.</p><TextLink to="/intake">Nhập toa thuốc</TextLink></>}
      </Panel>
    </div>
    <Link className="patient-chat-shortcut" to="/chat"><span>Hỏi Tiểu Bạch</span><ArrowRight size={18} /></Link>
  </div>;
}
