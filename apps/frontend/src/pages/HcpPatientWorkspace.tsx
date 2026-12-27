import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ApiError, sharingApi } from "../api";
import type { SharedPatient, SharedSummary } from "../api";
import { Card, EmptyState, Notice, PageHeading } from "../components";
import { formatDate } from "../state";
import { SummarySections } from "./Summary";

const message = (error: unknown) => (error instanceof Error ? error.message : "Không thể tải hồ sơ bệnh nhân");
const day = (value: string) => value.split("-").reverse().join("/");
const until = (row: SharedPatient) => (row.expires_at ? `Hết hạn ${formatDate(row.expires_at)}` : "Không có thời hạn");

/** Read-only summaries that patients share with the signed-in clinician. */
export function HcpPatientWorkspace() {
  const { id } = useParams();
  const [patients, setPatients] = useState<SharedPatient[] | null>(null);
  const [summary, setSummary] = useState<SharedSummary | null>(null);
  const [ended, setEnded] = useState(false);
  const [query, setQuery] = useState("");
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let active = true;
    setSummary(null);
    setEnded(false);
    setError("");
    (async () => {
      try {
        const rows = await sharingApi.patients();
        if (!active) return;
        setPatients(rows);
        if (!id) return;
        if (!rows.some((row) => row.id === id)) return setEnded(true);
        const value = await sharingApi.patientSummary(id);
        if (active) setSummary(value);
      } catch (reason) {
        if (!active) return;
        // The patient may withdraw access between the two requests.
        if (reason instanceof ApiError && reason.status === 403 && id) setEnded(true);
        else setError(message(reason));
      }
    })();
    return () => { active = false; };
  }, [id, attempt]);
  const selected = patients?.find((row) => row.id === id);
  const needle = query.trim().toLocaleLowerCase("vi");
  const visible = patients?.filter((row) => (row.full_name ?? "").toLocaleLowerCase("vi").includes(needle)) ?? [];
  return (
    <>
      <PageHeading title="Hồ sơ bệnh nhân" />
      {error && (
        <Notice tone="warning">
          {error} <button className="text-button" onClick={() => setAttempt(attempt + 1)}>Thử lại</button>
        </Notice>
      )}
      {!patients && !error && <p role="status">Đang tải hồ sơ…</p>}
      {patients && !patients.length && !id && (
        <EmptyState title="Chưa có hồ sơ được chia sẻ" description="Hồ sơ xuất hiện khi bệnh nhân đồng ý chia sẻ bản tóm tắt với bạn." />
      )}
      {patients && (patients.length > 0 || id) && (
        <div className="patient-workspace">
          <aside className="patient-directory" aria-label="Danh sách bệnh nhân">
            <label htmlFor="patient-search">Tìm bệnh nhân</label>
            <input id="patient-search" type="search" placeholder="Nhập tên bệnh nhân" value={query} onChange={(e) => setQuery(e.target.value)} />
            <nav aria-label="Chọn hồ sơ bệnh nhân">
              {visible.map((row) => (
                <Link key={row.id} to={`/hcp/patients/${row.id}/summary`} aria-current={row.id === id ? "page" : undefined}>
                  <strong>{row.full_name ?? "Bệnh nhân"}</strong>
                  <small>{until(row)}</small>
                </Link>
              ))}
            </nav>
            {!visible.length && <p>Không tìm thấy bệnh nhân.</p>}
          </aside>
          <section className="patient-record" aria-label="Chi tiết hồ sơ">
            {!id && <EmptyState title="Chọn bệnh nhân để xem tóm tắt" description="" />}
            {ended && <EmptyState title="Không xem được hồ sơ này" description="Bệnh nhân đã thu hồi quyền hoặc quyền xem đã hết hạn." />}
            {id && !ended && !summary && !error && <p role="status">Đang tải bản tóm tắt…</p>}
            {selected && summary && (
              <Card>
                <h2>{selected.full_name ?? "Bệnh nhân"}</h2>
                <p>Dữ liệu đến ngày {day(summary.as_of)}, do bệnh nhân xác nhận.</p>
                <SummarySections content={summary} />
              </Card>
            )}
          </section>
        </div>
      )}
    </>
  );
}
