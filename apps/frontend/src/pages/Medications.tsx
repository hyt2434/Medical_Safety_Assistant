import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { Plus, Search } from "lucide-react";
import { remindersApi } from "../api";
import type { DoseOccurrence, MedicationSchedule } from "../api";
import { doseStatuses } from "../careLabels";
import { Badge, Card, CardHeading, EmptyState, PageHeading, TextLink } from "../components";
import { LoadState } from "../LoadState";
import { myMedicines } from "../medicines";
import type { MyMedicine } from "../medicines";
import { useRecords } from "../useRecords";

type Plan = { schedules: MedicationSchedule[]; doses: DoseOccurrence[] };
const loadPlan = async (): Promise<Plan> => {
  const [schedules, doses] = await Promise.all([remindersApi.schedules(), remindersApi.today()]);
  return { schedules, doses };
};

/** The reminder times and today's doses. Nothing is offered while the schedules are unknown or for a stopped medicine. */
function Schedule({ item, plan, stopped }: { item: MyMedicine; plan: Plan | null; stopped: boolean }) {
  if (!plan) return null;
  const own = plan.schedules.filter((row) => item.items.includes(row.item_id));
  if (!own.length) return stopped ? null : <TextLink to="/reminders/new">Tạo lịch nhắc</TextLink>;
  return <>
    {own.map((row) => <div key={row.id}>
      <p>Giờ dùng: {row.schedule_details.times.join(", ")}</p>
      {plan.doses.filter((dose) => dose.schedule_id === row.id).map((dose) => <p key={dose.scheduled_for}>
        {dose.time} <Badge tone={doseStatuses[dose.status].tone}>{doseStatuses[dose.status].label}</Badge></p>)}
    </div>)}
    <TextLink to="/reminders">Xem lịch nhắc</TextLink>
  </>;
}

function List({ title, items, plan, stopped = false }: { title: string; items: MyMedicine[]; plan: Plan | null; stopped?: boolean }) {
  return <section aria-label={title}>
    <CardHeading title={title} action={<Badge>{items.length} thuốc</Badge>} />
    <ul className="my-medicines medicine-cards">{items.map((item) => <li className="card" key={item.id}>
      <div><h3>{item.title}</h3>{item.form && <small>{item.form}</small>}
        {!stopped && <p>{item.usage || "Chưa ghi cách dùng"}</p>}
        <Schedule item={item} plan={plan} stopped={stopped} /></div>
      {item.unclear && <Badge tone="warning">Chưa rõ còn dùng</Badge>}
    </li>)}</ul>
  </section>;
}

export function Medications() {
  const records = useRecords(remindersApi.entries, true), plan = useRecords(loadPlan, true);
  const [search, setSearch] = useState("");
  const all = useMemo(() => myMedicines(records.data ?? []), [records.data]);
  const matches = (item: MyMedicine) => `${item.title} ${item.form}`.toLocaleLowerCase("vi").includes(search.trim().toLocaleLowerCase("vi"));
  const current = all.current.filter(matches), stopped = all.stopped.filter(matches);
  const retry = () => { records.retry(); plan.retry(); };
  const total = all.current.length + all.stopped.length;
  return <>
    <PageHeading title="Thuốc của tôi" action={<Link className="button" to="/intake"><Plus size={18} /> Thêm thuốc</Link>} />
    <LoadState state={{ ...records, retry }} />
    {records.data && total === 0 && <Card><EmptyState title="Chưa có thuốc" description="Thuốc bạn đã xác nhận từ toa sẽ hiện ở đây."
      action={<Link className="button" to="/intake">Nhập toa thuốc</Link>} /></Card>}
    {total > 0 && <div className="stack">
      {plan.error && <LoadState state={plan} />}
      {total > 1 && <div className="search-input medicine-search"><Search size={19} /><input aria-label="Tìm thuốc" placeholder="Tìm tên thuốc..." value={search}
        onChange={(event) => setSearch(event.target.value)} /></div>}
      {current.length > 0 && <List title="Đang dùng" items={current} plan={plan.data} />}
      {stopped.length > 0 && <List title="Đã ngừng" items={stopped} plan={plan.data} stopped />}
      {!current.length && !stopped.length && <EmptyState title="Không tìm thấy thuốc" description="Thử gõ tên khác."
        action={<button className="button secondary" onClick={() => setSearch("")}>Xem tất cả</button>} />}
      <p className="patient-home-empty">Danh sách lấy từ những lần bạn đã xác nhận thuốc.</p>
      <TextLink to="/medication-history">Lịch sử thuốc và kết quả</TextLink>
    </div>}
  </>;
}
