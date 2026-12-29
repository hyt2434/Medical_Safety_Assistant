import { useEffect, useState } from "react";
import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { ArrowRight } from "lucide-react";
import { hcpApi, type HcpRecord } from "../api";
import { caseStatuses, caseTypes } from "../careLabels";
import { Badge, Card, CardHeading, Notice, PageHeading, TextLink } from "../components";
import { Metric } from "../design";
import { onDoseChange } from "../doseAlerts";
import "./role-dashboards.css";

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
