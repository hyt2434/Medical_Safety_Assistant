import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { Plus } from "lucide-react";
import { Badge, Card, EmptyState, Field, Modal, Notice, PageHeading, TextLink } from "../components";
import { api, cabinetApi } from "../api";
import type { CabinetItem } from "../api";

const uses = { CURRENT: "Đang dùng", DISCONTINUED: "Không dùng nữa", UNKNOWN: "Chưa rõ" };
const expiry = {
  EXPIRED: { label: "Đã hết hạn", tone: "danger" },
  EXPIRING: { label: "Sắp hết hạn", tone: "warning" },
  VALID: { label: "Còn hạn", tone: "success" },
  UNKNOWN: { label: "Chưa có hạn dùng", tone: "neutral" },
} as const;
type Product = { id: string; brand_name: string; dosage_form: string | null; manufacturer: string | null };
const message = (error: unknown) => (error instanceof Error ? error.message : "Không thể tải tủ thuốc");
const day = (value: string) => value.split("-").reverse().join("/");

function Editor({ item, onClose, onSaved }: { item: CabinetItem | null; onClose: () => void; onSaved: (name: string) => void }) {
  const [name, setName] = useState(item?.name ?? "");
  const [expiresOn, setExpiresOn] = useState(item?.expires_on ?? "");
  const [useStatus, setUseStatus] = useState<CabinetItem["use_status"]>(item?.use_status ?? "CURRENT");
  const [product, setProduct] = useState(item?.product_id ?? "");
  const [products, setProducts] = useState<Product[]>(item?.product_id
    ? [{ id: item.product_id, brand_name: item.product_name!, dosage_form: null, manufacturer: item.manufacturer }] : []);
  const [searched, setSearched] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function search() {
    setSearched("Đang tìm…");
    try {
      const { medications } = await api<{ medications: Product[] }>("/api/reference/medications?q=" + encodeURIComponent(name.trim()));
      setProducts(medications);
      setProduct("");
      setSearched(medications.length ? `Tìm thấy ${medications.length} sản phẩm.` : "Không tìm thấy sản phẩm.");
    } catch {
      setSearched("Chưa tra được danh mục. Bạn vẫn có thể lưu thuốc.");
    }
  }
  async function save(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    const body = { name, expires_on: expiresOn || null, use_status: useStatus, product_id: product || null };
    try {
      await (item ? cabinetApi.update(item.id, body) : cabinetApi.add(body));
      onSaved(name.trim());
    } catch (reason) {
      setError(message(reason));
      setBusy(false);
    }
  }
  return (
    <Modal title={item ? "Sửa thuốc trong tủ" : "Thêm thuốc vào tủ"} onClose={onClose}>
      <form onSubmit={save}>
        <Field label="Tên thuốc">
          <input required maxLength={200} pattern=".*\S.*" value={name}
            // A different name may be a different product, so the link has to be chosen again.
            onChange={(e) => { setName(e.target.value); setProduct(""); setProducts([]); setSearched(""); }} />
        </Field>
        <div className="cabinet-product">
          {products.length > 0 && (
            <Field label="Sản phẩm trong danh mục">
              <select value={product} onChange={(e) => setProduct(e.target.value)}>
                <option value="">Không liên kết</option>
                {products.map((row) => (
                  <option key={row.id} value={row.id}>
                    {[row.brand_name, row.dosage_form, row.manufacturer].filter(Boolean).join(", ")}
                  </option>
                ))}
              </select>
            </Field>
          )}
          <button type="button" className="text-button" disabled={name.trim().length < 2} onClick={search}>
            Tìm trong danh mục
          </button>
          <small role="status">{searched}</small>
        </div>
        <Field label="Hạn dùng">
          <input type="date" min="2000-01-01" max="2100-12-31" value={expiresOn} onChange={(e) => setExpiresOn(e.target.value)} />
        </Field>
        <Field label="Tình trạng dùng">
          <select value={useStatus} onChange={(e) => setUseStatus(e.target.value as typeof useStatus)}>
            {Object.entries(uses).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
          </select>
        </Field>
        {error && <p role="alert">{error}</p>}
        <div className="form-footer">
          <button type="button" className="button secondary" onClick={onClose}>Hủy</button>
          <button className="button" disabled={busy}>Lưu</button>
        </div>
      </form>
    </Modal>
  );
}

function RemoveDialog({ item, onClose, onRemoved }: { item: CabinetItem; onClose: () => void; onRemoved: () => void }) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function remove() {
    setBusy(true);
    setError("");
    try {
      await cabinetApi.remove(item.id);
      onRemoved();
    } catch (reason) {
      setError(message(reason));
      setBusy(false);
    }
  }
  return (
    <Modal title="Gỡ khỏi tủ thuốc" onClose={onClose}>
      <p>Gỡ {item.name}? Lịch uống và kết quả kiểm tra của bạn không thay đổi.</p>
      {error && <p role="alert">{error}</p>}
      <div className="form-footer">
        <button className="button secondary" onClick={onClose}>Giữ lại</button>
        <button className="button" disabled={busy} onClick={remove}>Gỡ thuốc</button>
      </div>
    </Modal>
  );
}

export function Cabinet() {
  const [items, setItems] = useState<CabinetItem[] | null>(null);
  const [attention, setAttention] = useState(false);
  const [editing, setEditing] = useState<CabinetItem | "new" | null>(null);
  const [removing, setRemoving] = useState<CabinetItem | null>(null);
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");
  const [version, setVersion] = useState(0);
  useEffect(() => {
    let active = true;
    setError("");
    cabinetApi.list().then((value) => active && setItems(value.items), (reason) => active && setError(message(reason)));
    return () => { active = false; };
  }, [version]);
  function finish(text: string) {
    setStatus(text);
    setEditing(null);
    setRemoving(null);
    setVersion(version + 1);
  }
  const urgent = items?.filter((item) => item.expiry_status === "EXPIRED" || item.expiry_status === "EXPIRING") ?? [];
  const add = (
    <button className="button" onClick={() => { setStatus(""); setEditing("new"); }}>
      <Plus size={18} /> Thêm thuốc
    </button>
  );
  return (
    <>
      <PageHeading title="Tủ thuốc" action={items?.length ? add : undefined} />
      <Notice title="Thuốc trong tủ chưa được kiểm tra tương tác">
        Thuốc lưu ở đây không tự động được đưa vào bước kiểm tra tương tác, kể cả thuốc đang dùng.{" "}
        <TextLink to="/intake?mode=manual">Nhập thuốc để kiểm tra</TextLink>
      </Notice>
      {error && (
        <Notice tone="warning">
          {error} <button className="text-button" onClick={() => setVersion(version + 1)}>Thử lại</button>
        </Notice>
      )}
      {!items && !error && <p role="status">Đang tải tủ thuốc…</p>}
      {status && <p role="status">{status}</p>}
      {items?.length === 0 && (
        <EmptyState title="Tủ thuốc đang trống" description="Thêm thuốc bạn có ở nhà để theo dõi hạn dùng." action={add} />
      )}
      {items && items.length > 0 && (
        <Card>
          <div className="tabs" role="group" aria-label="Lọc theo hạn dùng">
            <button aria-pressed={!attention} className={attention ? "" : "active"} onClick={() => setAttention(false)}>
              Tất cả ({items.length})
            </button>
            <button aria-pressed={attention} className={attention ? "active" : ""} onClick={() => setAttention(true)}>
              Hết hạn hoặc sắp hết hạn ({urgent.length})
            </button>
          </div>
          {attention && !urgent.length && <p>Không có thuốc hết hạn hoặc hết hạn trong 30 ngày tới.</p>}
          <ul className="cabinet-list">
            {(attention ? urgent : items).map((item) => (
              <li key={item.id}>
                <div>
                  <h2>{item.name}</h2>
                  <p>{uses[item.use_status]}</p>
                  {item.product_name && <small>Danh mục: {[item.product_name, item.manufacturer].filter(Boolean).join(", ")}</small>}
                </div>
                <div>
                  <Badge tone={expiry[item.expiry_status].tone}>{expiry[item.expiry_status].label}</Badge>
                  {item.expires_on && <small>Hạn dùng {day(item.expires_on)}</small>}
                </div>
                <div className="cabinet-actions">
                  <button className="button secondary" aria-label={`Sửa ${item.name}`}
                    onClick={() => { setStatus(""); setEditing(item); }}>Sửa</button>
                  <button className="text-button" aria-label={`Gỡ ${item.name}`}
                    onClick={() => { setStatus(""); setRemoving(item); }}>Gỡ</button>
                </div>
              </li>
            ))}
          </ul>
        </Card>
      )}
      {editing && <Editor item={editing === "new" ? null : editing} onClose={() => setEditing(null)}
        onSaved={(name) => finish(`Đã lưu ${name}.`)} />}
      {removing && <RemoveDialog item={removing} onClose={() => setRemoving(null)}
        onRemoved={() => finish(`Đã gỡ ${removing.name}.`)} />}
    </>
  );
}
