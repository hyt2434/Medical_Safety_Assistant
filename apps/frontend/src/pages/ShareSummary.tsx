import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Card, CardHeading, EmptyState, Field, Modal, Notice, PageHeading } from "../components";
import { hcpApi, sharingApi, summaryApi } from "../api";
import type { HcpProvider, Summary, SummaryOverview, SummaryShare } from "../api";
import { formatDate } from "../state";

const message = (error: unknown) => (error instanceof Error ? error.message : "Không thể tải dữ liệu chia sẻ");
const periods = [["7", "7 ngày"], ["30", "30 ngày"], ["90", "90 ngày"], ["", "Đến khi tôi thu hồi"]];

export function ShareSummary() {
  const [overview, setOverview] = useState<SummaryOverview | null>(null);
  const [summary, setSummary] = useState<Summary | null>(null);
  const [providers, setProviders] = useState<HcpProvider[]>([]);
  const [shares, setShares] = useState<SummaryShare[]>([]);
  const [hcp, setHcp] = useState("");
  const [sections, setSections] = useState<string[]>([]);
  const [days, setDays] = useState("30");
  const [reviewing, setReviewing] = useState(false);
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let active = true;
    setError("");
    Promise.all([summaryApi.overview(), hcpApi.providers(), sharingApi.list()]).then(([saved, people, rows]) => {
      if (!active) return;
      setOverview(saved);
      setSummary((current) => current ?? saved.latest);
      setProviders(people);
      setShares(rows);
    }, (reason) => active && setError(message(reason)));
    return () => { active = false; };
  }, [attempt]);

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    setStatus("");
    try {
      await action();
    } catch (reason) {
      setError(message(reason));
    }
    setBusy(false);
  }
  const share = () => run(async () => {
    await sharingApi.share({ summary_id: summary!.id, hcp_id: hcp, sections, expires_in_days: days ? Number(days) : null, consent: true });
    setReviewing(false);
    setSections([]);
    setHcp("");
    setStatus("Đã chia sẻ bản tóm tắt.");
    setAttempt((value) => value + 1);
  });
  const revoke = (row: SummaryShare) => run(async () => {
    await sharingApi.revoke(row.id);
    setStatus(`Đã thu hồi quyền xem của ${row.hcp_name ?? "chuyên gia"}.`);
    setAttempt((value) => value + 1);
  });
  const name = providers.find((row) => row.id === hcp)?.full_name;
  const current = shares.filter((row) => row.status === "ACTIVE");
  const ended = shares.filter((row) => row.status !== "ACTIVE");
  const line = (row: SummaryShare) => `Bản ${row.version}: ${row.sections.join(", ")}`;

  return (
    <>
      <PageHeading title="Chia sẻ tóm tắt" />
      {error && !reviewing && (
        <Notice tone="warning">
          {error} <button className="text-button" onClick={() => setAttempt(attempt + 1)}>Tải lại</button>
        </Notice>
      )}
      {!overview && !error && <p role="status">Đang tải…</p>}
      {status && <p role="status">{status}</p>}
      {overview && !summary && (
        <EmptyState title="Chưa có bản tóm tắt để chia sẻ" description="Tạo và xác nhận bản tóm tắt sức khỏe trước."
          action={<Link className="button" to="/health-summary">Mở tóm tắt sức khỏe</Link>} />
      )}
      {overview && summary && (
        <Card>
          <CardHeading title="Chia sẻ mới" />
          <form className="flow-form share-form" onSubmit={(e) => { e.preventDefault(); setError(""); setReviewing(true); }}>
            {overview.versions.length > 1 && (
              <Field label="Bản tóm tắt">
                <select value={summary.id} disabled={busy} onChange={(e) => {
                  const id = e.target.value;
                  run(async () => { setSummary(await summaryApi.get(id)); setSections([]); });
                }}>
                  {overview.versions.map((row) => (
                    <option key={row.id} value={row.id}>Bản {row.version}, {formatDate(row.confirmed_at)}</option>
                  ))}
                </select>
              </Field>
            )}
            {overview.outdated && summary.id === overview.latest?.id && (
              <Notice tone="warning">
                Dữ liệu sức khỏe đã thay đổi sau bản này. <Link className="text-link" to="/health-summary">Tạo bản mới</Link>
              </Notice>
            )}
            {providers.length ? (
              <Field label="Người nhận">
                <select required value={hcp} onChange={(e) => setHcp(e.target.value)}>
                  <option value="">Chọn chuyên gia</option>
                  {providers.map((row) => <option key={row.id} value={row.id}>{row.full_name}</option>)}
                </select>
              </Field>
            ) : <p>Chưa có chuyên gia để chia sẻ.</p>}
            <fieldset className="share-sections">
              <legend>Nội dung được xem</legend>
              {summary.sections.map((section) => (
                <label key={section.key}>
                  <input type="checkbox" checked={sections.includes(section.key)}
                    onChange={(e) => setSections(e.target.checked ? [...sections, section.key] : sections.filter((key) => key !== section.key))} />
                  {section.title}
                </label>
              ))}
            </fieldset>
            <Field label="Thời hạn">
              <select value={days} onChange={(e) => setDays(e.target.value)}>
                {periods.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </select>
            </Field>
            <button className="button" disabled={busy || !hcp || !sections.length}>Xem lại và chia sẻ</button>
          </form>
        </Card>
      )}
      {overview && shares.length > 0 && (
        <Card className="share-list">
          <CardHeading title="Đang chia sẻ" />
          {!current.length && <p>Không có ai đang xem được bản tóm tắt của bạn.</p>}
          {current.map((row) => (
            <div className="share-row" key={row.id}>
              <div>
                <strong>{row.hcp_name ?? "Chuyên gia"}</strong>
                <p>{line(row)}</p>
                <small>{row.expires_at ? `Hết hạn ${formatDate(row.expires_at)}` : "Không có thời hạn"}</small>
              </div>
              <button className="button secondary" disabled={busy} onClick={() => revoke(row)}
                aria-label={`Thu hồi quyền xem của ${row.hcp_name ?? "chuyên gia"}`}>Thu hồi</button>
            </div>
          ))}
          {ended.length > 0 && (
            <details>
              <summary>Đã kết thúc ({ended.length})</summary>
              {ended.map((row) => (
                <div className="share-row" key={row.id}>
                  <div>
                    <strong>{row.hcp_name ?? "Chuyên gia"}</strong>
                    <p>{line(row)}</p>
                    <small>{row.revoked_at ? `Thu hồi ${formatDate(row.revoked_at)}` : `Hết hạn ${formatDate(row.expires_at!)}`}</small>
                  </div>
                </div>
              ))}
            </details>
          )}
        </Card>
      )}
      {reviewing && summary && (
        <Modal title="Xác nhận chia sẻ" onClose={() => setReviewing(false)}>
          <dl className="flow-details">
            <div><dt>Người nhận</dt><dd>{name}</dd></div>
            <div><dt>Nội dung</dt><dd>{summary.sections.filter((s) => sections.includes(s.key)).map((s) => s.title).join(", ")}</dd></div>
            <div><dt>Thời hạn</dt><dd>{periods.find(([value]) => value === days)![1]}</dd></div>
          </dl>
          {current.some((row) => row.hcp_id === hcp) && <p>Quyền đang chia sẻ cho người này sẽ được thay bằng lựa chọn mới.</p>}
          {error && <p role="alert">{error}</p>}
          <div className="form-footer">
            <button className="button secondary" onClick={() => setReviewing(false)}>Hủy</button>
            <button className="button" disabled={busy} onClick={share}>Đồng ý chia sẻ</button>
          </div>
        </Modal>
      )}
    </>
  );
}
