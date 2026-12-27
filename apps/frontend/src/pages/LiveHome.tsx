import { useEffect, useState } from "react";
import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { ArrowRight, Clock3, Plus } from "lucide-react";
import { hcpApi, remindersApi, type DoseOccurrence, type HcpRecord, type MedicationSchedule } from "../api";
import { caseStatuses, caseTypes, doseStatuses } from "../careLabels";
import { Badge, Card, CardHeading, EmptyState, Notice, PageHeading, TextLink } from "../components";
import { Metric } from "../design";
import { onDoseChange } from "../doseAlerts";
import { useDemo } from "../state";
import "./role-dashboards.css";

type Medicine = Awaited<ReturnType<typeof remindersApi.entries>>[number];
/** Name and strength; many product names already hold the strength ("Hatacil 500"). */
function nameOf({ name, medication_fields: { strength_raw: strength } }: Medicine) {
  if (!name) return "Thuốc chưa rõ tên";
  const amount = strength?.match(/^\s*[\d.,]+/)?.[0].trim();
  return !strength || (amount && name.split(/[^\d.,]+/).includes(amount)) ? name : `${name} ${strength}`;
}

/** Loads once, then again every minute and after a dose is recorded, so an open page keeps up with the clock. */
function useLive<T>(load: () => Promise<T>) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    const update = () => void load().then(
      (value) => { if (active) { setData(value); setError(""); } },
      (reason) => { if (active) setError(reason instanceof Error ? reason.message : "Không thể tải dữ liệu"); },
    );
    update();
    const timer = window.setInterval(update, 60_000), stop = onDoseChange(update);
    return () => { active = false; stop(); window.clearInterval(timer); };
  }, [load]);
  return { data, error };
}

function Loaded<T>({ data, error, children }: { data: T | null; error: string; children: (data: T) => ReactNode }) {
  return (
    <>
      {error && <Notice tone="warning">{error}</Notice>}
      {data ? children(data) : !error && <p role="status">Đang tải…</p>}
    </>
  );
}

function Today({ doses }: { doses: DoseOccurrence[] }) {
  const next = doses.find((dose) => dose.status === "PENDING");
  const recorded = doses.filter((dose) => dose.status !== "PENDING").length;
  if (!doses.length) return <p className="patient-home-empty">Hôm nay chưa có lịch dùng thuốc.</p>;
  return (
    <>
      {next ? (
        <Link className="patient-next-dose" to="/reminders">
          <Clock3 size={24} aria-hidden="true" />
          <div>
            <span>{next.due ? "Đã đến giờ, chưa ghi nhận" : "Lần tiếp theo"}</span>
            <strong>{next.time}, {next.name}</strong>
          </div>
          <ArrowRight size={18} aria-hidden="true" />
        </Link>
      ) : <p className="patient-home-empty">Đã ghi nhận đủ các liều hôm nay.</p>}
      <div className="patient-day-progress">
        <div><span>Đã ghi nhận hôm nay</span><strong>{recorded}/{doses.length} liều</strong></div>
        <progress value={recorded} max={doses.length} aria-label="Số liều đã ghi nhận hôm nay" />
      </div>
    </>
  );
}

const loadToday = () => remindersApi.today();
const loadMedicines = () => remindersApi.entries();
export function LivePatientDashboard() {
  const { state } = useDemo();
  const today = useLive(loadToday), medicines = useLive(loadMedicines);
  return (
    <div className="patient-home">
      <header className="patient-home-heading">
        <div><p>Tổng quan</p><h1>Chào {state.profile.name}</h1></div>
        <Link className="button" to="/intake"><Plus size={18} /> Thêm toa thuốc</Link>
      </header>
      <div className="patient-home-grid">
        <Card className="patient-today">
          <CardHeading title="Lịch hôm nay"
            detail={new Date().toLocaleDateString("vi-VN", { weekday: "long", day: "2-digit", month: "2-digit", year: "numeric" })} />
          <Loaded {...today}>{(doses) => <Today doses={doses} />}</Loaded>
          <TextLink to="/reminders">Mở lịch thuốc</TextLink>
        </Card>
        <Card className="patient-home-medicines">
          <CardHeading title="Thuốc của tôi" action={medicines.data && <Badge>{medicines.data.length} thuốc</Badge>} />
          <Loaded {...medicines}>{(rows) => rows.length ? (
            <div className="patient-home-list">
              {rows.slice(0, 3).map((row) => (
                <Link to="/medications" key={row.id}>
                  <div><strong>{nameOf(row)}</strong><span>{row.medication_fields.dose_raw || "Chưa có liều dùng"}</span></div>
                  <ArrowRight size={18} aria-hidden="true" />
                </Link>
              ))}
            </div>
          ) : <p className="patient-home-empty">Chưa có thuốc nào được xác nhận.</p>}</Loaded>
          <TextLink to="/medications">Xem danh sách thuốc</TextLink>
        </Card>
      </div>
      <Link className="patient-chat-shortcut" to="/chat"><span>Hỏi Tiểu Bạch</span><ArrowRight size={18} /></Link>
    </div>
  );
}

const loadList = async () => {
  const [medicines, schedules, doses] = await Promise.all([remindersApi.entries(), remindersApi.schedules(), remindersApi.today()]);
  return { medicines, schedules, doses };
};
function MedicineCard({ medicine, schedule, doses }: { medicine: Medicine; schedule?: MedicationSchedule; doses: DoseOccurrence[] }) {
  return (
    <Card>
      <h2>{nameOf(medicine)}</h2>
      <p>{medicine.medication_fields.dose_raw || "Chưa có liều dùng"}</p>
      {schedule ? (
        <>
          <p>Giờ dùng: {schedule.schedule_details.times.join(", ")}</p>
          {doses.map((dose) => (
            <p key={dose.scheduled_for}>{dose.time} <Badge tone={doseStatuses[dose.status].tone}>{doseStatuses[dose.status].label}</Badge></p>
          ))}
          <TextLink to="/reminders">Xem lịch nhắc</TextLink>
        </>
      ) : <TextLink to="/reminders/new">Tạo lịch nhắc</TextLink>}
    </Card>
  );
}
export function LiveMedications() {
  const list = useLive(loadList);
  return (
    <div className="stack">
      <PageHeading title="Thuốc của tôi" action={<Link className="button" to="/intake"><Plus size={18} /> Thêm thuốc</Link>} />
      <Loaded {...list}>{({ medicines, schedules, doses }) => medicines.length ? medicines.map((medicine) => {
        const schedule = schedules.find((row) => row.item_id === medicine.item_id);
        return <MedicineCard key={medicine.id} medicine={medicine} schedule={schedule}
          doses={doses.filter((dose) => dose.schedule_id === schedule?.id)} />;
      }) : (
        <EmptyState title="Chưa có thuốc" description="Thuốc bạn đã xác nhận từ toa sẽ hiện ở đây."
          action={<Link className="button" to="/intake">Thêm toa thuốc</Link>} />
      )}</Loaded>
    </div>
  );
}

const loadCases = () => hcpApi.cases();
const waiting = (row: HcpRecord) => ["OPEN", "IN_REVIEW"].includes(row.status) && !row.latest_outcome;
export function LiveHcpDashboard() {
  const cases = useLive(loadCases);
  return (
    <div className="role-overview">
      <PageHeading title="Tổng quan chuyên môn" action={<Link className="button" to="/hcp/queue">Mở hàng chờ <ArrowRight size={18} /></Link>} />
      <Loaded {...cases}>{(rows) => {
        const open = rows.filter(waiting);
        return (
          <>
            <div className="overview-metrics">
              <Metric value={open.length} label="Chờ phản hồi" icon="clock" to="/hcp/queue" />
              <Metric value={open.filter((row) => row.case_type === "SCHEDULE").length} label="Lịch dùng thuốc" to="/hcp/queue" />
              <Metric value={open.filter((row) => row.case_type === "SAFETY").length} label="Đánh giá an toàn" icon="shield" to="/hcp/queue" />
            </div>
            <Card>
              <CardHeading title="Ca cần xử lý" />
              <div className="overview-list">
                {open.slice(0, 5).map((row) => (
                  <Link className="overview-row" key={row.id} to={`/hcp/case/${row.id}`}>
                    <div><strong>{caseTypes[row.case_type]}</strong><span>Gửi lúc {new Date(row.created_at).toLocaleString("vi-VN")}</span></div>
                    <Badge tone={caseStatuses[row.status].tone}>{caseStatuses[row.status].label}</Badge>
                    <ArrowRight size={18} aria-hidden="true" />
                  </Link>
                ))}
              </div>
              {!open.length && <p>Không có ca đang chờ phản hồi.</p>}
              <TextLink to="/hcp/queue">Xem tất cả ca</TextLink>
            </Card>
          </>
        );
      }}</Loaded>
    </div>
  );
}
