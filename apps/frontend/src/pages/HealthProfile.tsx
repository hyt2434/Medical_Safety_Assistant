import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { Link } from "react-router-dom";
import { Plus, Trash2 } from "lucide-react";
import { Card, CardHeading, Field, Modal, Notice, PageHeading } from "../components";
import { ApiError, profileApi } from "../api";
import type { HealthCategory, HealthItem, HealthProfile, HealthRecord } from "../api";
import { useDemo } from "../state";

const categories: { key: HealthCategory; label: string; example: string }[] = [
  { key: "allergies", label: "Dị ứng", example: "Ví dụ: Penicillin, nổi mẩn" },
  { key: "conditions", label: "Bệnh nền", example: "Ví dụ: Tăng huyết áp" },
  { key: "medication_use", label: "Thuốc đã và đang dùng", example: "Ví dụ: Amlodipine 5 mg" },
  { key: "adverse_reactions", label: "Phản ứng có hại của thuốc", example: "Ví dụ: Đau dạ dày khi dùng ibuprofen" },
  { key: "lifestyle", label: "Gia đình và lối sống", example: "Ví dụ: Bố bị đái tháo đường" },
  { key: "measurements", label: "Chỉ số sức khỏe", example: "Ví dụ: Huyết áp 130/80, đo ngày 20/12" },
];
const sources = { SELF: "Tự khai", CLINICIAN: "Bác sĩ cho biết", DOCUMENT: "Theo giấy tờ y tế" };
const uses = { CURRENT: "Đang dùng", DISCONTINUED: "Đã ngừng", UNKNOWN: "Chưa rõ" };
const states = { NOT_PROVIDED: "Chưa khai báo", NONE_REPORTED: "Không có", UNKNOWN: "Chưa rõ" };
const day = (value: string) => new Date(value).toLocaleDateString("vi-VN", { timeZone: "Asia/Ho_Chi_Minh" });
const text = (error: unknown) => (error instanceof Error ? error.message : "Không thể tải hồ sơ");

/**
 * How complete allergies and conditions are: MISSING (not declared), UNSURE (declared as
 * unknown) or READY. Null while loading or when the profile cannot be read.
 */
export function useProfileContext(enabled: boolean, refresh?: unknown) {
  const [context, setContext] = useState<"MISSING" | "UNSURE" | "READY" | null>(null);
  useEffect(() => {
    let active = true;
    setContext(null);
    if (enabled)
      profileApi.get().then(
        (profile) => {
          const declared = [profile.allergies.state, profile.conditions.state];
          if (active) setContext(declared.includes("NOT_PROVIDED") ? "MISSING" : declared.includes("UNKNOWN") ? "UNSURE" : "READY");
        },
        () => { /* An unavailable profile is reported on its own page. */ },
      );
    return () => { active = false; };
  }, [enabled, refresh]);
  return context;
}

function describe(item: HealthItem) {
  const period = [item.start_date && `từ ${day(item.start_date)}`, item.end_date && `đến ${day(item.end_date)}`]
    .filter(Boolean).join(" ");
  return [item.use_status && uses[item.use_status], period, sources[item.source], item.uncertain && "chưa chắc chắn"]
    .filter(Boolean).join(", ");
}

const blank = (category: HealthCategory): HealthItem => ({
  text: "", source: "SELF", uncertain: false,
  ...(category === "medication_use" && { use_status: "CURRENT" as const, start_date: null, end_date: null }),
});

function Editor({ category, label, example, record, onClose, onSaved }: {
  category: HealthCategory; label: string; example: string; record: HealthRecord;
  onClose: () => void; onSaved: (record: HealthRecord) => void;
}) {
  const [state, setState] = useState(record.state === "NOT_PROVIDED" ? "KNOWN" : record.state);
  const [items, setItems] = useState(record.items.length ? record.items : [blank(category)]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const change = (index: number, patch: Partial<HealthItem>) =>
    setItems(items.map((item, i) => (i === index ? { ...item, ...patch } : item)));
  async function save(event: FormEvent) {
    event.preventDefault();
    if (state === "KNOWN" && items.some((item) => item.start_date && item.end_date && item.end_date < item.start_date))
      return setError("Ngày ngừng phải sau ngày bắt đầu.");
    setBusy(true);
    setError("");
    try {
      onSaved(await profileApi.save(category, {
        state, items: state === "KNOWN" ? items : [], version: record.version, confirm: true,
      }));
    } catch (reason) {
      setError(reason instanceof ApiError && reason.status === 409
        ? "Hồ sơ vừa được sửa ở nơi khác. Hãy đóng và mở lại trang trước khi lưu."
        : text(reason));
      setBusy(false);
    }
  }
  return (
    <Modal title={label} onClose={onClose}>
      <form onSubmit={save}>
        <Field label="Tình trạng">
          <select value={state} onChange={(e) => setState(e.target.value as typeof state)}>
            <option value="KNOWN">Có</option>
            <option value="NONE_REPORTED">Không có</option>
            <option value="UNKNOWN">Chưa rõ</option>
          </select>
        </Field>
        {state === "KNOWN" && items.map((item, index) => (
          <fieldset className="health-item" key={index}>
            <legend>Mục {index + 1}</legend>
            <Field label="Nội dung">
              <input required maxLength={300} placeholder={example} value={item.text}
                onChange={(e) => change(index, { text: e.target.value })} />
            </Field>
            {category === "medication_use" && (
              <div className="health-item-row">
                <Field label="Tình trạng dùng">
                  <select value={item.use_status} onChange={(e) => {
                    const use_status = e.target.value as keyof typeof uses;
                    change(index, { use_status, ...(use_status === "CURRENT" && { end_date: null }) });
                  }}>
                    {Object.entries(uses).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
                  </select>
                </Field>
                <Field label="Bắt đầu">
                  <input type="date" value={item.start_date ?? ""}
                    onChange={(e) => change(index, { start_date: e.target.value || null })} />
                </Field>
                {item.use_status !== "CURRENT" && (
                  <Field label="Ngừng">
                    <input type="date" value={item.end_date ?? ""}
                      onChange={(e) => change(index, { end_date: e.target.value || null })} />
                  </Field>
                )}
              </div>
            )}
            <Field label="Nguồn">
              <select value={item.source} onChange={(e) => change(index, { source: e.target.value as HealthItem["source"] })}>
                {Object.entries(sources).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
              </select>
            </Field>
            <div className="health-item-row health-item-end">
              <label className="check-label">
                <input type="checkbox" checked={item.uncertain}
                  onChange={(e) => change(index, { uncertain: e.target.checked })} />
                Tôi chưa chắc chắn
              </label>
              {items.length > 1 && (
                <button type="button" className="text-button" aria-label={`Xóa mục ${index + 1}`}
                  onClick={() => setItems(items.filter((_, i) => i !== index))}>
                  <Trash2 size={17} /> Xóa
                </button>
              )}
            </div>
          </fieldset>
        ))}
        {state === "KNOWN" && items.length < 50 && (
          <button type="button" className="text-button" onClick={() => setItems([...items, blank(category)])}>
            <Plus size={17} /> Thêm mục
          </button>
        )}
        {error && <p role="alert">{error}</p>}
        <div className="form-footer">
          <button type="button" className="button secondary" onClick={onClose}>Hủy</button>
          <button className="button" disabled={busy}>Xác nhận và lưu</button>
        </div>
      </form>
    </Modal>
  );
}

function HealthRecords() {
  const [profile, setProfile] = useState<HealthProfile | null>(null);
  const [editing, setEditing] = useState<HealthCategory | null>(null);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState("");
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let active = true;
    setError("");
    profileApi.get().then((value) => active && setProfile(value), (reason) => active && setError(text(reason)));
    return () => { active = false; };
  }, [attempt]);
  const current = categories.find((category) => category.key === editing);
  return (
    <Card>
      <CardHeading title="Thông tin sức khỏe" detail="Thông tin bạn tự khai, chưa được bác sĩ xác minh." />
      <p className="field-hint">Hệ thống chưa dùng thông tin này khi kiểm tra tương tác thuốc. Hãy nói trực tiếp với bác sĩ hoặc dược sĩ về dị ứng, bệnh nền và việc mang thai.</p>
      {error && (
        <Notice tone="warning">
          {error} <button className="text-button" onClick={() => setAttempt(attempt + 1)}>Thử lại</button>
        </Notice>
      )}
      {!profile && !error && <p role="status">Đang tải hồ sơ…</p>}
      {saved && <p role="status">{saved}</p>}
      {profile && categories.map(({ key, label }) => {
        const record = profile[key];
        return (
          <section className="health-record" key={key} aria-label={label}>
            <div>
              <h3>{label}</h3>
              {record.state === "KNOWN" ? (
                <ul>
                  {record.items.map((item, index) => (
                    <li key={index}>{item.text}<small>{describe(item)}</small></li>
                  ))}
                </ul>
              ) : <p>{states[record.state]}</p>}
              {record.updated_at && <small>Cập nhật {day(record.updated_at)}</small>}
            </div>
            <button className="button secondary" aria-label={`${record.state === "NOT_PROVIDED" ? "Khai báo" : "Sửa"} ${label}`}
              onClick={() => { setSaved(""); setEditing(key); }}>
              {record.state === "NOT_PROVIDED" ? "Khai báo" : "Sửa"}
            </button>
          </section>
        );
      })}
      {profile && current && (
        <Editor category={current.key} label={current.label} example={current.example} record={profile[current.key]}
          onClose={() => setEditing(null)}
          onSaved={(record) => {
            setProfile({ ...profile, [current.key]: record });
            setSaved(`Đã lưu ${current.label.toLocaleLowerCase("vi")}.`);
            setEditing(null);
          }} />
      )}
    </Card>
  );
}

export function Profile() {
  const { state, update } = useDemo();
  const account = state.accounts.find((item) => item.id === state.accountId);
  return (
    <>
      <PageHeading title="Hồ sơ cá nhân" />
      <div className="workflow-grid">
        <HealthRecords />
        <aside className="stack">
          <Card>
            <CardHeading title="Tài khoản" action={<Link className="text-link" to="/account">Quản lý</Link>} />
            <dl className="detail-list">
              <dt>Họ và tên</dt>
              <dd>{account?.fullName}</dd>
              <dt>Email</dt>
              <dd>{account?.email}</dd>
            </dl>
          </Card>
          <Card>
            <CardHeading title="Hiển thị" />
            <Field label="Cỡ chữ">
              <select
                value={state.profile.font}
                onChange={(e) => update({ profile: { ...state.profile, font: e.target.value as typeof state.profile.font } })}
              >
                <option value="normal">Tiêu chuẩn</option>
                <option value="large">Lớn</option>
                <option value="extra">Rất lớn</option>
              </select>
            </Field>
            <label className="settings-row">
              <strong>Tăng độ tương phản</strong>
              <input
                type="checkbox"
                checked={state.profile.contrast}
                onChange={(e) => update({ profile: { ...state.profile, contrast: e.target.checked } })}
              />
            </label>
          </Card>
        </aside>
      </div>
    </>
  );
}
