import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { Plus, Search } from "lucide-react";
import { remindersApi } from "../api";
import { Badge, Card, CardHeading, EmptyState, PageHeading, TextLink } from "../components";
import { LoadState } from "../LoadState";
import { myMedicines } from "../medicines";
import type { MyMedicine } from "../medicines";
import { useRecords } from "../useRecords";

function List({ title, items, stopped = false }: { title: string; items: MyMedicine[]; stopped?: boolean }) {
  return <section className="card" aria-label={title}>
    <CardHeading title={title} action={<Badge>{items.length} thuốc</Badge>} />
    <ul className="my-medicines">{items.map((item) => <li key={item.id}>
      <div><strong>{item.title}</strong>{item.form && <small>{item.form}</small>}
        {!stopped && <p>{item.usage || "Chưa ghi cách dùng"}</p>}</div>
      {item.unclear && <Badge tone="warning">Chưa rõ còn dùng</Badge>}
    </li>)}</ul>
  </section>;
}

export function Medications() {
  const records = useRecords(remindersApi.entries);
  const [search, setSearch] = useState("");
  const all = useMemo(() => myMedicines(records.data ?? []), [records.data]);
  const matches = (item: MyMedicine) => `${item.title} ${item.form}`.toLocaleLowerCase("vi").includes(search.trim().toLocaleLowerCase("vi"));
  const current = all.current.filter(matches), stopped = all.stopped.filter(matches);
  const total = all.current.length + all.stopped.length;
  return <>
    <PageHeading title="Thuốc của tôi" action={<Link className="button" to="/intake"><Plus size={18} /> Thêm thuốc</Link>} />
    <LoadState state={records} />
    {records.data && total === 0 && <Card><EmptyState title="Chưa có thuốc nào" description="Thuốc bạn đã xác nhận sẽ hiện ở đây."
      action={<Link className="button" to="/intake">Nhập toa thuốc</Link>} /></Card>}
    {total > 0 && <div className="stack">
      {total > 1 && <div className="search-input medicine-search"><Search size={19} /><input aria-label="Tìm thuốc" placeholder="Tìm tên thuốc..." value={search}
        onChange={(event) => setSearch(event.target.value)} /></div>}
      {current.length > 0 && <List title="Đang dùng" items={current} />}
      {stopped.length > 0 && <List title="Đã ngừng" items={stopped} stopped />}
      {!current.length && !stopped.length && <EmptyState title="Không tìm thấy thuốc" description="Thử gõ tên khác."
        action={<button className="button secondary" onClick={() => setSearch("")}>Xem tất cả</button>} />}
      <p className="patient-home-empty">Danh sách lấy từ những lần bạn đã xác nhận thuốc.</p>
      <TextLink to="/medication-history">Lịch sử thuốc và kết quả</TextLink>
    </div>}
  </>;
}
