import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Card, EmptyState, Field, Notice, PageHeading } from "../components";
import { ApiError, summaryApi } from "../api";
import type { Summary, SummaryContent, SummaryDraft, SummaryOverview } from "../api";
import { formatDate } from "../state";

const message = (error: unknown) => (error instanceof Error ? error.message : "Không thể tải bản tóm tắt");

export function SummarySections({ content }: { content: Pick<SummaryContent, "sections"> }) {
  return (
    <>
      {content.sections.map((section) => (
        <section className="summary-section" key={section.key} aria-label={section.title}>
          <h2>{section.title}</h2>
          <ul>{section.lines.map((line, index) => <li key={index}>{line}</li>)}</ul>
        </section>
      ))}
    </>
  );
}

export function HealthSummary() {
  const [overview, setOverview] = useState<SummaryOverview | null>(null);
  const [shown, setShown] = useState<Summary | null>(null);
  const [draft, setDraft] = useState<(SummaryDraft & { request_key: string }) | null>(null);
  const [empty, setEmpty] = useState(false);
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let active = true;
    setError("");
    summaryApi.overview().then((value) => {
      if (!active) return;
      setOverview(value);
      setShown(value.latest);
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
      if (reason instanceof ApiError && reason.code === "NO_SUMMARY_DATA") setEmpty(true);
      else if (reason instanceof ApiError && reason.status === 409)
        setError("Dữ liệu sức khỏe vừa thay đổi. Hãy tạo lại bản nháp.");
      else setError(message(reason));
    }
    setBusy(false);
  }
  const create = () => run(async () => {
    const value = await summaryApi.draft();
    // One key per draft: pressing the button again after a lost response does not save twice.
    setDraft({ ...value, request_key: crypto.randomUUID() });
  });
  const confirm = () => run(async () => {
    const { workflow_id, draft_revision, digest, request_key } = draft!;
    await summaryApi.confirm({ workflow_id, draft_revision, digest, request_key, confirm: true });
    setDraft(null);
    setStatus("Đã lưu bản tóm tắt.");
    setAttempt((value) => value + 1);
  });
  const open = (id: string) => run(async () => setShown(await summaryApi.get(id)));
  const createButton = <button className="button" disabled={busy} onClick={create}>Tạo bản tóm tắt</button>;

  if (draft)
    return (
      <>
        <PageHeading title="Kiểm tra bản nháp" />
        <Card>
          {draft.gaps.length > 0 && (
            <Notice tone="warning" title="Còn thiếu thông tin">
              {draft.gaps.join(", ")}. <Link className="text-link" to="/profile">Bổ sung hồ sơ</Link>
            </Notice>
          )}
          <SummarySections content={draft} />
          <p>Có chỗ sai? Sửa ở <Link className="text-link" to="/profile">Hồ sơ</Link> hoặc <Link className="text-link" to="/intake">Nhập toa thuốc</Link>, rồi tạo lại bản nháp.</p>
          {error && <p role="alert">{error}</p>}
          <div className="form-footer">
            <button className="button secondary" disabled={busy} onClick={() => { setDraft(null); setError(""); }}>Hủy</button>
            <button className="button secondary" disabled={busy} onClick={create}>Tạo lại bản nháp</button>
            <button className="button" disabled={busy} onClick={confirm}>Xác nhận và lưu</button>
          </div>
        </Card>
      </>
    );
  return (
    <>
      <PageHeading title="Tóm tắt sức khỏe" action={overview?.latest && !empty ? createButton : undefined} />
      {error && (
        <Notice tone="warning">
          {error} <button className="text-button" onClick={() => setAttempt(attempt + 1)}>Thử lại</button>
        </Notice>
      )}
      {!overview && !error && <p role="status">Đang tải bản tóm tắt…</p>}
      {status && <p role="status">{status}</p>}
      {empty ? (
        <EmptyState title="Chưa có dữ liệu để tóm tắt" description="Khai báo hồ sơ sức khỏe hoặc xác nhận một thuốc trước."
          action={<Link className="button" to="/profile">Mở hồ sơ</Link>} />
      ) : overview && !overview.latest && (
        <EmptyState title="Chưa có bản tóm tắt" description="Gộp hồ sơ, thuốc, cảnh báo và việc uống thuốc vào một trang."
          action={createButton} />
      )}
      {overview?.latest && shown && !empty && (
        <Card>
          {overview.outdated && shown.id === overview.latest.id && (
            <Notice tone="warning">Dữ liệu sức khỏe đã thay đổi sau bản này. Hãy tạo bản mới.</Notice>
          )}
          {overview.versions.length > 1 ? (
            <Field label="Phiên bản">
              <select value={shown.id} disabled={busy} onChange={(e) => open(e.target.value)}>
                {overview.versions.map((version) => (
                  <option key={version.id} value={version.id}>Bản {version.version}, {formatDate(version.confirmed_at)}</option>
                ))}
              </select>
            </Field>
          ) : <p>Xác nhận {formatDate(shown.confirmed_at)}</p>}
          <SummarySections content={shown} />
        </Card>
      )}
    </>
  );
}
